"""Offline multimodal scoring.

Runs on a Celery worker when one is available, and in a FastAPI threadpool
otherwise. It must therefore avoid importing the web application: all database
access goes through ``db``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, List, Optional

import numpy as np

from db import UserBaseline, session_scope
from ml.scoring.readiness import SCORE_VERSION, score_answer, score_range
from ml.asr.factory import get_asr_provider
from ml.vad.service import get_speech_detector
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MIN_ANALYSABLE_SAMPLES = 1600  # 100 ms

# Frame rate the UI uses to render the speech timeline.
TIMELINE_FPS = 50


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _empty_result(
    status: str, mode: str, evidence: Dict[str, Any], transcript: Dict[str, Any]
) -> Dict[str, Any]:
    """Response shape used whenever no score may legitimately be produced."""
    return {
        "valid": False,
        "status": status,
        "mode": mode,
        "speech_present": False,
        "communication_score": None,
        "confidence_score": None,
        "delta_score": 0.0,
        "modalities": {
            "speech": "unavailable",
            "acoustic": "unavailable",
            "vision": "unavailable",
            "semantic": "unavailable",
            "lexical": "unavailable",
        },
        "evidence": evidence,
        "metrics": {},
        "transcript": transcript,
    }


def _run_async(coro):
    """Execute a coroutine from sync code without clobbering a running loop.

    Celery workers have no event loop, but the FastAPI fallback path calls this
    from a worker thread, where ``asyncio.run`` is still safe because that
    thread has no loop of its own.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # A loop is already running in this thread: give the coroutine its own.
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _transcribe(audio_bytes: bytes) -> Dict[str, Any]:
    """Transcribe, degrading to a structured error rather than raising.

    ASR is an optional signal: when the provider is down the session is still
    scored from its acoustic and visual evidence.
    """
    try:
        provider = get_asr_provider()
        transcript = _run_async(provider.transcribe(audio_bytes, sample_rate=SAMPLE_RATE))
        if hasattr(transcript, "model_dump"):
            return transcript.model_dump()
        if hasattr(transcript, "dict"):
            return transcript.dict()
        return dict(transcript) if transcript else {"text": "", "status": "error"}
    except Exception as err:
        logger.warning("ASR transcription unavailable: %s", err)
        return {"text": "", "status": "error", "error": str(err)}


def _acoustic_scores(
    y: np.ndarray,
    speech_mask: np.ndarray,
    words: Optional[List[Any]],
    word_count: int,
    speech_duration_sec: float,
) -> Dict[str, Any]:
    """Prosodic delivery: pitch movement, pace and dynamics.

    Previously this was mean RMS volume on a curve plus a three-tier bonus
    for pitch variance in Hz. That scored the microphone as much as the
    speaker - absolute level depends on gain and distance - and measuring
    pitch in Hz made the same expressive range look larger for a high voice
    than a low one.

    Returns a ``score`` of ``None`` when the audio cannot be measured, which
    the caller treats as an unavailable modality rather than a bad result.
    """
    from ml.audio.prosody import acoustic_score, analyse_prosody

    try:
        signals = analyse_prosody(
            y,
            SAMPLE_RATE,
            speech_mask=speech_mask,
            words=words,
            word_count=word_count,
            speech_duration_sec=speech_duration_sec,
        )
        return acoustic_score(signals)
    except Exception:
        logger.exception("Prosody analysis failed; scoring without the acoustic modality")
        return {"score": None, "signals": None}


def _visual_score(tensors_list: List[Any]) -> Dict[str, Any]:
    """Facial behaviour signals over the blendshape frame sequence.

    Previously this was the mean standard deviation of truncated landmark
    coordinates, bucketed into three constants. Those coordinates moved with
    the head and the camera rather than with the expression, so the statistic
    was a jitter proxy that could not tell an engaged speaker from a
    fidgeting one.

    Returns a ``score`` of ``None`` when nothing measurable arrived, which the
    caller treats as an unavailable modality rather than as a bad result.
    """
    from ml.vision.blendshapes import analyse_frames, visual_score

    try:
        return visual_score(analyse_frames(tensors_list))
    except Exception:
        logger.exception("Facial analysis failed; scoring without the vision modality")
        return {"score": None, "signals": None}


def _lexical_score(
    transcript: str, question_prompt: str, speech_duration_sec: float
) -> Dict[str, Any]:
    """What the words show: fillers, hedging, concrete detail, structure.

    Free, because the transcript is already produced for relevance judging.

    Returns a ``score`` of ``None`` when there is too little text to measure,
    which the caller treats as an unavailable modality.
    """
    from ml.text.lexical import analyse_lexical, lexical_score

    try:
        return lexical_score(
            analyse_lexical(
                transcript,
                question_prompt=question_prompt,
                speech_duration_sec=speech_duration_sec,
            )
        )
    except Exception:
        logger.exception("Lexical analysis failed; scoring without the modality")
        return {"score": None, "signals": None}


def _assess_answer(
    question_prompt: str, transcript: str, mode: str, delivery: Dict[str, Any]
):
    """Relevance score and coaching critique from a single LLM call.

    One request rather than two: the relevance judge and the critique take the
    same inputs and differ only in what they return, so asking separately
    doubled the per-session cost for nothing.

    Returns ``None`` when no judgement can be made. None is not zero - the
    caller drops the modality and renormalises, so an unreachable LLM never
    costs the user marks for something we failed to measure.
    """
    if not question_prompt or not transcript:
        return None

    try:
        from ml.llm.assessment import ASSESSMENT_TIMEOUT_SEC, assess_answer

        return _run_async(
            asyncio.wait_for(
                assess_answer(question_prompt, transcript, mode=mode, delivery=delivery),
                timeout=ASSESSMENT_TIMEOUT_SEC,
            )
        )
    except asyncio.TimeoutError:
        logger.warning("Answer assessment timed out; scoring without it")
        return None
    except Exception:
        logger.exception("Answer assessment unavailable; scoring without it")
        return None


def relevance_ceiling(relevance: float) -> float:
    """The best total score an answer this relevant can get.

    A slope rather than steps: with fixed bands, one point of noise in the
    judge's number moved the total by twenty, and an answer about something
    else entirely still scored 55.
    """
    floor = _env_float("RELEVANCE_MIN_CAP", 20)
    full_at = max(1.0, _env_float("RELEVANCE_FULL_AT", 85))
    return min(100.0, floor + (100.0 - floor) * max(0.0, relevance) / full_at)


# Asked again about the same off-topic answer, the judge mostly repeats itself
# and now and then lands 30 points away. Half of that, either side.
RELEVANCE_NOISE = 15.0


def answer_range(score: float, spread: float, relevance: Optional[float], capped: bool) -> List[int]:
    """The range shown beside the score. Wider when relevance alone set the
    score, because then the judge's noise passes straight into the total."""
    low, high = score_range(score, spread)
    if capped and relevance is not None:
        low = min(low, int(relevance_ceiling(relevance - RELEVANCE_NOISE)))
        high = max(high, int(relevance_ceiling(relevance + RELEVANCE_NOISE)))
    return [low, high]


def skill_scores(
    metrics: Dict[str, Any], rubric: Dict[str, float], fluency: float
) -> Dict[str, float]:
    """One flat 0-100 score per skill, omitting whatever was not measured."""
    skills: Dict[str, Optional[float]] = {
        "relevance": (metrics.get("relevance") or {}).get("relevance_score"),
        **rubric,
        "delivery": (metrics.get("acoustic") or {}).get("delivery_score"),
        "fluency": fluency,
        "presence": (metrics.get("visual") or {}).get("engagement_score"),
        "language": (metrics.get("lexical") or {}).get("lexical_score"),
    }
    return {name: round(float(v), 1) for name, v in skills.items() if v is not None}


def _update_baseline(user_id: str, score: float, is_onboarding: bool) -> float:
    """Store or compare against the user's personal baseline score.

    A baseline belongs to one scoring version: comparing across versions would
    show a change that came from us and not from the speaker.
    """
    target_user = user_id if user_id and user_id != "anonymous" else "guest"
    try:
        with session_scope() as db:
            baseline = (
                db.query(UserBaseline).filter(UserBaseline.user_id == target_user).first()
            )
            if is_onboarding or baseline is None or (baseline.score_version or 1) != SCORE_VERSION:
                if baseline is None:
                    baseline = UserBaseline(user_id=target_user)
                    db.add(baseline)
                baseline.baseline_score = score
                baseline.score_version = SCORE_VERSION
                return 0.0
            return score - (baseline.baseline_score or 70.0)
    except Exception:
        logger.exception("Baseline lookup failed for user %s", target_user)
        return 0.0


@celery_app.task(name="transcribe_other_language")
def transcribe_other_language(audio_hex: str, language: str) -> Dict[str, Any]:
    """Words only, for the first half of the bilingual exercise.

    Nothing is scored: every measure in this module was built for English, and
    applying it to Telugu would produce confident nonsense.
    """
    from ml.asr.local_whisper import multilingual_provider

    audio = bytes.fromhex(audio_hex)
    samples = np.frombuffer(audio[: len(audio) - len(audio) % 4], dtype="<f4")
    if samples.size < MIN_ANALYSABLE_SAMPLES or not get_speech_detector().detect_session_speech(samples)["speech_present"]:
        return {"valid": False, "status": "insufficient_speech", "transcript": {"text": ""}}
    transcript = _run_async(multilingual_provider(language).transcribe(audio, sample_rate=SAMPLE_RATE))
    text = transcript.text.strip()
    return {
        "valid": False,  # there is no score, so nothing may treat it as one
        "status": "transcribed" if text else "transcription_failed",
        "transcript": {"text": text, "language": language},
    }


@celery_app.task(name="process_multimodal_session")
def process_multimodal_session(
    audio_hex: str,
    tensors_json: str,
    user_id: str = "anonymous",
    is_onboarding: bool = False,
    mode: str = "video",
    question_prompt: str = "",
) -> Dict[str, Any]:
    """Gate on speech evidence, then score the session across all modalities."""
    logger.info("Scoring session (mode=%s, user=%s)", mode, user_id)

    try:
        audio_bytes = bytes.fromhex(audio_hex) if audio_hex else b""
    except ValueError:
        logger.error("Malformed audio hex payload; treating session as empty")
        audio_bytes = b""

    try:
        tensors_list = json.loads(tensors_json) if tensors_json else []
        if not isinstance(tensors_list, list):
            tensors_list = []
    except (json.JSONDecodeError, TypeError):
        logger.warning("Malformed vision tensor payload; ignoring visual modality")
        tensors_list = []

    try:
        usable = len(audio_bytes) - (len(audio_bytes) % 4)
        y = np.frombuffer(audio_bytes[:usable], dtype="<f4").astype(np.float32)
        np.nan_to_num(y, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)

        if y.size < MIN_ANALYSABLE_SAMPLES:
            logger.info("Insufficient audio: %d samples", y.size)
            return _empty_result(
                "insufficient_audio",
                mode,
                {
                    "speech_duration_sec": 0.0,
                    "speech_frames": 0,
                    "visual_frames": len(tensors_list),
                    "transcript_words": 0,
                    "metrics_reliable": False,
                },
                {"text": "", "status": "insufficient_audio"},
            )

        # 1. Speech presence gate -------------------------------------------------
        detector = get_speech_detector()
        vad_res = detector.detect_session_speech(y)
        speech_present = vad_res["speech_present"]
        speech_duration_sec = vad_res["speech_duration_sec"]
        speech_mask = vad_res["valid_speech_mask"]

        # 2. Transcription --------------------------------------------------------
        transcript_data = _transcribe(audio_bytes)
        full_text = (transcript_data.get("text") or "").strip()
        word_count = len(full_text.split()) if full_text else 0
        asr_status = transcript_data.get("status", "unknown")

        # 3. Evidence sufficiency -------------------------------------------------
        min_speech_sec = _env_float("MIN_EVIDENCE_SPEECH_SEC", 1.5)
        min_words = _env_int("MIN_EVIDENCE_WORDS", 3)

        has_speech_evidence = speech_present and speech_duration_sec >= min_speech_sec
        has_transcript_evidence = asr_status == "success" and word_count >= min_words

        # A transcript alone never validates a session: ASR models hallucinate on
        # silence, so some measured speech duration is always required.
        metrics_reliable = has_speech_evidence or (
            has_transcript_evidence and speech_duration_sec >= 0.5
        )

        vision_available = mode != "voice" and len(tensors_list) > 2

        modalities = {
            "speech": "available" if speech_present else "unavailable",
            "acoustic": "available" if metrics_reliable else "unavailable",
            "vision": "available" if vision_available else "unavailable",
            "semantic": "available" if word_count > 0 else "unavailable",
            # Set below, once there is a transcript to measure.
            "lexical": "unavailable",
        }
        evidence = {
            "speech_duration_sec": speech_duration_sec,
            "speech_frames": int(speech_duration_sec * TIMELINE_FPS),
            "visual_frames": len(tensors_list) if vision_available else 0,
            "transcript_words": word_count,
            "question_asked": bool(question_prompt),
            "peak_speech_probability": vad_res.get("peak_probability", 0.0),
            "metrics_reliable": metrics_reliable,
        }

        if not metrics_reliable:
            logger.info(
                "No sufficient speech evidence (%.2fs, %d words); score withheld",
                speech_duration_sec,
                word_count,
            )
            result = _empty_result("insufficient_speech", mode, evidence, transcript_data)
            result["modalities"] = modalities
            return result

        # 4. Per-modality scores --------------------------------------------------
        # The whole signal plus the mask, rather than the speech spliced
        # together: concatenating first would join moments seconds apart and
        # invent a pitch jump at every seam.
        usable_mask = (
            speech_mask
            if int(np.count_nonzero(speech_mask)) > 3200
            else np.ones_like(speech_mask, dtype=bool)
        )

        acoustic = _acoustic_scores(
            y,
            usable_mask,
            transcript_data.get("words"),
            word_count,
            speech_duration_sec,
        )
        s_acoustic = acoustic["score"]
        if s_acoustic is None:
            # Too quiet, too short, or pitch tracking failed. The weight is
            # redistributed rather than scored low, because an unmeasurable
            # recording is not a badly delivered one.
            modalities["acoustic"] = "unavailable"
            s_acoustic = 0.0

        s_fluency = float(
            np.clip(
                100.0
                - (vad_res["pause_count"] * 4.0)
                - max(0.0, (1.0 - vad_res["speech_ratio"]) * 35.0),
                20.0,
                100.0,
            )
        )

        visual = _visual_score(tensors_list) if vision_available else {"score": None, "signals": None}
        s_visual = visual["score"]
        if s_visual is None:
            # Frames arrived but nothing measurable came out of them - too
            # short, or a client still sending the old landmark format. The
            # weight is redistributed rather than scored as a neutral 70,
            # which used to quietly invent a result for an unmeasured face.
            modalities["vision"] = "unavailable"
            s_visual = 0.0

        # Elaboration only - this measures whether enough was said, nothing
        # about what was said. Capped well below full marks precisely because
        # talking at length is not by itself a good answer.
        s_semantic = float(np.clip(40.0 + (word_count * 2.0), 40.0, 80.0))

        lexical = _lexical_score(full_text, question_prompt, speech_duration_sec)
        s_lexical = lexical["score"]
        if s_lexical is None:
            s_lexical = 0.0
        else:
            modalities["lexical"] = "available"

        # Does the answer actually address the question, and what should the
        # user do about it? Both come back from one request.
        assessment = _assess_answer(
            question_prompt,
            full_text,
            mode,
            {"word_count": word_count, "pause_count": vad_res["pause_count"]},
        )
        relevance_score = assessment.relevance if assessment else None
        critique = assessment.critique if assessment else None
        if relevance_score is not None:
            modalities["relevance"] = "available"
        else:
            modalities["relevance"] = "unavailable"
            if question_prompt and word_count:
                logger.info(
                    "Scoring without a relevance signal - the result reflects "
                    "delivery only, not whether the question was answered."
                )

        rubric = dict(assessment.rubric) if assessment else {}

        # 5. Version 1 of the score, kept for comparison with older sessions -------
        weights = {
            "acoustic": (_env_float("WEIGHT_ACOUSTIC", 35), s_acoustic, modalities["acoustic"]),
            "fluency": (_env_float("WEIGHT_FLUENCY", 20), s_fluency, modalities["speech"]),
            "semantic": (_env_float("WEIGHT_SEMANTIC", 12), s_semantic, modalities["semantic"]),
            # Weighted heavily: an answer to a different question is not a good
            # answer, however well delivered.
            "relevance": (
                _env_float("WEIGHT_RELEVANCE", 30),
                relevance_score if relevance_score is not None else 0.0,
                modalities["relevance"],
            ),
            "vision": (_env_float("WEIGHT_VISUAL", 25), s_visual, modalities["vision"]),
            # How it was said, as distinct from whether it answered the
            # question. Free to compute, so it carries real weight.
            "lexical": (
                _env_float("WEIGHT_LEXICAL", 15),
                s_lexical,
                modalities["lexical"],
            ),
        }
        available = {
            name: (weight, score)
            for name, (weight, score, status) in weights.items()
            if status == "available" and weight > 0
        }

        total_weight = sum(weight for weight, _ in available.values())
        if total_weight <= 0:
            legacy_score = 70.0
        else:
            legacy_score = sum(
                (weight / total_weight) * score for weight, score in available.values()
            )
        legacy_score = float(np.clip(legacy_score, 0.0, 100.0))
        if relevance_score is not None:
            legacy_score = min(legacy_score, relevance_ceiling(relevance_score))

        # 6. Version 2: content first, delivery separate, uncertainty shown --------
        readiness = score_answer(
            {
                "acoustic": acoustic if modalities["acoustic"] == "available" else {},
                "lexical": lexical if modalities["lexical"] == "available" else {},
            },
            rubric,
            relevance_score,
            s_fluency,
        )
        final_score = readiness.pop("overall")
        if final_score is None:
            final_score = legacy_score

        # Map the raw score onto the scale users actually perceive. This is an
        # identity until there is enough feedback to fit anything, so it
        # changes nothing today - see ml/calibration.py.
        from ml.calibration import calibrate

        final_score = calibrate(final_score)

        # Relevance gates the rest rather than just averaging with it. A
        # weighted mean lets excellent delivery carry an answer to a completely
        # different question into the 60s, which is not a useful verdict - the
        # honest answer to "how well did you answer this?" is "you didn't".
        score_cap_reason = None
        capped = False
        if relevance_score is not None:
            cap = relevance_ceiling(relevance_score)
            if final_score > cap:
                final_score = cap
                capped = True
                if relevance_score < 40:
                    score_cap_reason = "off_topic"
                elif relevance_score < 70:
                    score_cap_reason = "partially_off_topic"

        if score_cap_reason:
            logger.info(
                "Score capped at %.1f (%s): relevance %.0f/100",
                final_score,
                score_cap_reason,
                relevance_score,
            )

        # 7. Personal baseline ----------------------------------------------------
        delta_score = _update_baseline(user_id, final_score, is_onboarding)

        from intelligence.grounding import locate
        from intelligence.twin import hesitations

        metrics_payload = {
            "speech": {
                # Where the long pauses were, and the words before each.
                "hesitations": hesitations(transcript_data.get("words")),
                "speech_ratio": vad_res["speech_ratio"],
                "speech_duration_sec": vad_res["speech_duration_sec"],
                "silence_duration_sec": vad_res["silence_duration_sec"],
                "pause_count": vad_res["pause_count"],
                "avg_pause_sec": vad_res["avg_pause_sec"],
            },
            "acoustic": {
                "delivery_score": (
                    round(s_acoustic, 1)
                    if modalities["acoustic"] == "available"
                    else None
                ),
                "components": acoustic.get("components"),
                # Pitch in semitones relative to this speaker's own
                # median, plus pace and monotone stretches.
                "signals": acoustic.get("signals"),
            },
            "visual": {
                "engagement_score": (
                    round(s_visual, 1) if modalities["vision"] == "available" else None
                ),
                "components": visual.get("components"),
                # Named behavioural signals - gaze proportion, brow rate,
                # blink rate, smile co-activation - rather than a single
                # opaque stability number.
                "signals": visual.get("signals"),
            },
            "semantic": {
                "word_count": word_count,
                "semantic_score": round(s_semantic, 1),
            },
            "lexical": {
                "lexical_score": (
                    round(s_lexical, 1)
                    if modalities["lexical"] == "available"
                    else None
                ),
                "adjustments": lexical.get("adjustments"),
                "signals": lexical.get("signals"),
            },
            "relevance": {
                "relevance_score": (
                    round(relevance_score, 1) if relevance_score is not None else None
                ),
                "judged": relevance_score is not None,
                "capped_score": score_cap_reason is not None,
            },
        }

        from ml.profile import build_profile

        profile = build_profile(
            metrics_payload,
            modalities,
            session_id=user_id,
            score_capped_by=score_cap_reason,
            content_judged=relevance_score is not None,
        )

        logger.info(
            "Session scored: %.1f (delta %.1f, speech %.1fs, %d words)",
            final_score,
            delta_score,
            speech_duration_sec,
            word_count,
        )

        return {
            "valid": True,
            "status": "valid",
            "mode": mode,
            "speech_present": True,
            "communication_score": round(final_score, 1),
            "confidence_score": round(final_score, 1),  # legacy alias for the UI
            "delta_score": round(delta_score, 1),
            "score_version": SCORE_VERSION,
            "score_range": answer_range(final_score, readiness["spread"], relevance_score, capped),
            "legacy_score": round(legacy_score, 1),
            "readiness": readiness,
            # Only passages that are really in the transcript.
            "answer_evidence": {
                name: found
                for name, quote in (assessment.quotes if assessment else {}).items()
                if (found := locate(quote, full_text))
            },
            "modalities": modalities,
            "score_capped_by": score_cap_reason,
            # Produced by the same call as the relevance score; the Feedback
            # screen uses this instead of paying for a second request.
            "critique": critique,
            "evidence": evidence,
            "metrics": metrics_payload,
            # "delivery_only" means nobody checked whether the question was
            # answered. The client must say so: a fluent off-topic answer
            # scores in the 80s on delivery alone.
            "score_kind": "full" if relevance_score is not None else "delivery_only",
            "skills": skill_scores(metrics_payload, rubric, s_fluency),
            "transcript": transcript_data,
            # Versioned, consumer-facing summary of the above.
            "expression_profile": profile,
        }

    except Exception:
        logger.exception("Multimodal scoring failed")
        return {
            "valid": False,
            "status": "error",
            "mode": mode,
            "speech_present": False,
            "communication_score": None,
            "confidence_score": None,
            "delta_score": 0.0,
            # The exception text can carry paths or connection details; it is
            # in the log above, not in the browser.
            "message": "Analysis failed. Please try again.",
        }


@celery_app.task(name="send_streak_reminders")
def send_streak_reminders() -> Dict[str, Any]:
    """Celery entry point for the reminder job.

    Same work as ``python -m jobs.send_reminders``; register it in Celery
    Beat's ``beat_schedule`` on an hourly crontab if you would rather not run
    a separate cron entry.
    """
    from notifications import run_streak_reminders

    return run_streak_reminders().as_dict()
