from workers.celery_app import celery_app
import torch
import json
import os
import tempfile
import asyncio
import librosa
import numpy as np
from ml.asr.factory import get_asr_provider
from ml.vad.service import get_speech_detector
from main import SessionLocal, UserBaseline

@celery_app.task(name="process_multimodal_session")
def process_multimodal_session(audio_hex: str, tensors_json: str, user_id: str = "anonymous", is_onboarding: bool = False):
    """
    Background worker task executing VAD speech validity gating, ASR, 
    and evidence-based modality-renormalized Communication Scoring.
    """
    print(f"[Worker] Starting Multimodal Session Analysis Task")
    # 1. Deserialize payloads
    try:
        audio_bytes = bytes.fromhex(audio_hex)
    except Exception as e:
        print(f"[Worker] Hex decode error: {e}")
        audio_bytes = b""

    try:
        tensors_list = json.loads(tensors_json)
    except Exception:
        tensors_list = []
        
    try:
        sr = 16000
        y = np.frombuffer(audio_bytes, dtype=np.float32)
        
        if len(y) < 1600: # Less than 100ms of audio
            print(f"[Worker] Tiny signal: {len(y)} samples. Insufficient audio.")
            return {
                "valid": False,
                "status": "insufficient_audio",
                "speech_present": False,
                "communication_score": None,
                "confidence_score": None,
                "delta_score": 0.0,
                "modalities": {
                    "speech": "unavailable",
                    "acoustic": "unavailable",
                    "vision": "unavailable",
                    "semantic": "unavailable"
                },
                "evidence": {
                    "speech_duration_sec": 0.0,
                    "speech_frames": 0,
                    "visual_frames": len(tensors_list),
                    "transcript_words": 0,
                    "metrics_reliable": False
                },
                "metrics": {},
                "transcript": {"text": "", "status": "insufficient_audio"}
            }

        # 2. Run VAD Speech Presence Gate
        speech_detector = get_speech_detector()
        vad_res = speech_detector.detect_session_speech(y)

        speech_present = vad_res["speech_present"]
        speech_duration_sec = vad_res["speech_duration_sec"]
        speech_mask = vad_res["valid_speech_mask"]

        # 3. Execute NVIDIA NIM ASR Transcription
        transcript_data = {}
        full_text = ""
        word_count = 0
        try:
            asr_provider = get_asr_provider()
            loop = asyncio.new_event_loop()
            try:
                norm_transcript = loop.run_until_complete(
                    asr_provider.transcribe(audio_bytes, sample_rate=sr)
                )
                transcript_data = norm_transcript.model_dump() if hasattr(norm_transcript, 'model_dump') else norm_transcript.dict()
                full_text = transcript_data.get("text", "")
                word_count = len(full_text.strip().split()) if full_text and full_text.strip() else 0
            finally:
                loop.close()
        except Exception as asr_err:
            print(f"[Worker] ASR Transcription Warning: {asr_err}")
            transcript_data = {"text": "", "status": "error", "error": str(asr_err)}

        # 4. Check Evidence Sufficiency
        min_speech_sec = float(os.getenv("MIN_EVIDENCE_SPEECH_SEC", "2.0"))
        min_words = int(os.getenv("MIN_EVIDENCE_WORDS", "3"))

        # Speech is reliable if VAD detected sufficient speech OR ASR produced transcript evidence
        metrics_reliable = speech_present and (speech_duration_sec >= min_speech_sec or word_count >= min_words)

        vision_available = len(tensors_list) > 2

        modalities = {
            "speech": "available" if speech_present else "unavailable",
            "acoustic": "available" if metrics_reliable else "unavailable",
            "vision": "available" if vision_available else "unavailable",
            "semantic": "available" if word_count > 0 else "unavailable"
        }

        evidence = {
            "speech_duration_sec": speech_duration_sec,
            "speech_frames": int(speech_duration_sec * 50),
            "visual_frames": len(tensors_list),
            "transcript_words": word_count,
            "metrics_reliable": metrics_reliable
        }

        # HARD VALIDITY BOUNDARY: Return null score when speech evidence is missing/insufficient
        if not metrics_reliable:
            print(f"[Worker] Session lacks sufficient speech evidence. Score set to null.")
            return {
                "valid": False,
                "status": "insufficient_speech",
                "speech_present": False,
                "communication_score": None,
                "confidence_score": None,
                "delta_score": 0.0,
                "modalities": modalities,
                "evidence": evidence,
                "metrics": {},
                "transcript": transcript_data
            }

        # 5. Extract Feature Scores Strictly Over Valid Speech Frames
        y_speech = y[speech_mask] if np.sum(speech_mask) > 3200 else y

        # A. Acoustic Delivery Score
        rms = librosa.feature.rms(y=y_speech)[0]
        avg_volume = np.mean(rms)

        pitches, magnitudes = librosa.piptrack(y=y_speech, sr=sr)
        pitch_indices = magnitudes.argmax(axis=0)
        valid_pitches = pitches[pitch_indices, range(pitches.shape[1])]
        valid_pitches = valid_pitches[valid_pitches > 0]
        pitch_var = np.std(valid_pitches) if len(valid_pitches) > 1 else 0.0

        base_energy_score = float(np.clip((avg_volume / 0.04) * 75.0, 35.0, 90.0))
        pitch_bonus = 15.0 if pitch_var > 30.0 else (5.0 if pitch_var > 10.0 else 0.0)
        s_acoustic = float(np.clip(base_energy_score + pitch_bonus, 0.0, 100.0))

        # B. Speech Fluency Score
        base_fluency = 100.0 - (vad_res["pause_count"] * 4.0) - max(0.0, (1.0 - vad_res["speech_ratio"]) * 35.0)
        s_fluency = float(np.clip(base_fluency, 20.0, 100.0))

        # C. Visual Engagement Score
        s_visual = 70.0
        v_std = 0.0
        if vision_available:
            try:
                v_arr = np.array(tensors_list) # (Seq, 52)
                v_std = float(np.std(v_arr, axis=0).mean())
                # Moderate landmark movement indicates active posture + expressions
                if 0.01 <= v_std <= 0.08:
                    s_visual = 85.0
                elif v_std < 0.01: # Frozen/rigid
                    s_visual = 65.0
                else: # Excessive jitter
                    s_visual = 60.0
            except Exception:
                s_visual = 70.0

        # D. Semantic Quality Score
        s_semantic = float(np.clip(50.0 + (word_count * 2.5), 50.0, 95.0))

        # 6. Modality Weight Renormalization
        w_ac = float(os.getenv("WEIGHT_ACOUSTIC", "35"))
        w_vis = float(os.getenv("WEIGHT_VISUAL", "25"))
        w_flu = float(os.getenv("WEIGHT_FLUENCY", "20"))
        w_sem = float(os.getenv("WEIGHT_SEMANTIC", "20"))

        avail_weights = {}
        avail_scores = {}

        if modalities["acoustic"] == "available":
            avail_weights["acoustic"] = w_ac
            avail_scores["acoustic"] = s_acoustic

        if modalities["speech"] == "available":
            avail_weights["fluency"] = w_flu
            avail_scores["fluency"] = s_fluency

        if modalities["semantic"] == "available":
            avail_weights["semantic"] = w_sem
            avail_scores["semantic"] = s_semantic

        if modalities["vision"] == "available":
            avail_weights["vision"] = w_vis
            avail_scores["vision"] = s_visual

        total_avail_weight = sum(avail_weights.values())
        if total_avail_weight <= 0:
            final_comm_score = 70.0
        else:
            final_comm_score = sum((w / total_avail_weight) * avail_scores[k] for k, w in avail_weights.items())

        final_comm_score = float(np.clip(final_comm_score, 0.0, 100.0))

        # 7. Personalization & Delta Baseline Engine
        delta_score = 0.0
        db = SessionLocal()
        try:
            target_user = user_id if user_id and user_id != "anonymous" else "guest"
            baseline = db.query(UserBaseline).filter(UserBaseline.user_id == target_user).first()
            if is_onboarding or not baseline:
                if not baseline:
                    baseline = UserBaseline(user_id=target_user)
                baseline.baseline_score = final_comm_score
                db.add(baseline)
                db.commit()
            else:
                delta_score = final_comm_score - (baseline.baseline_score or 70.0)
        finally:
            db.close()

        print(f"[Worker] Analysis Complete - Communication Score: {final_comm_score:.1f} (Delta: {delta_score:.1f})")

        metrics_obj = {
            "speech": {
                "speech_ratio": vad_res["speech_ratio"],
                "speech_duration_sec": vad_res["speech_duration_sec"],
                "silence_duration_sec": vad_res["silence_duration_sec"],
                "pause_count": vad_res["pause_count"],
                "avg_pause_sec": vad_res["avg_pause_sec"]
            },
            "acoustic": {
                "vocal_energy_rms": round(float(avg_volume), 4),
                "pitch_variance_hz": round(float(pitch_var), 1),
                "delivery_score": round(s_acoustic, 1)
            },
            "visual": {
                "visual_stability": round(v_std, 4),
                "engagement_score": round(s_visual, 1) if vision_available else None
            },
            "semantic": {
                "word_count": word_count,
                "semantic_score": round(s_semantic, 1)
            }
        }

        return {
            "valid": True,
            "status": "valid",
            "speech_present": True,
            "communication_score": round(final_comm_score, 1),
            "confidence_score": round(final_comm_score, 1), # legacy alias for UI compatibility
            "delta_score": round(delta_score, 1),
            "modalities": modalities,
            "evidence": evidence,
            "metrics": metrics_obj,
            "transcript": transcript_data
        }

    except Exception as e:
        print(f"[Worker] Analysis Task Error: {e}")
        import traceback
        traceback.print_exc()
        return {
            "valid": False,
            "status": "error",
            "speech_present": False,
            "communication_score": None,
            "confidence_score": None,
            "delta_score": 0.0,
            "message": str(e)
        }
