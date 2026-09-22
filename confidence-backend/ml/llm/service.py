import re
import logging
from typing import Optional
from ml.llm.base import LLMProvider
from ml.llm.factory import get_llm_provider

logger = logging.getLogger("feedback_service")

class FeedbackService:
    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()

    @staticmethod
    def strip_reasoning_tags(text: str) -> str:
        """
        Strips internal reasoning chains (<think>...</think>, <thought>...</thought>, <reasoning>...</reasoning>)
        emitted by reasoning models like Nemotron Super.
        """
        if not text:
            return ""
        # Strip complete reasoning blocks
        cleaned = re.sub(r"<(think|thought|reasoning)>.*?</\1>", "", text, flags=re.DOTALL | re.IGNORECASE)
        cleaned = re.sub(r"\[reasoning\].*?\[/reasoning\]", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
        # Strip unclosed opening reasoning tags if truncated
        cleaned = re.sub(r"<(think|thought|reasoning)>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
        cleaned = re.sub(r"\[reasoning\].*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
        return cleaned.strip()

    async def generate_executive_critique(
        self,
        question_prompt: str,
        final_confidence: float,
        transcript: str,
        mode: str = "video"
    ) -> Optional[str]:
        """
        Generates structured executive communications feedback based on acoustic confidence score, transcript, and mode.
        """
        actual_spoken_content = transcript.strip() if transcript and transcript.strip() else "(No audible speech detected)"
        
        if mode == "voice":
            system_prompt = (
                "You are an elite executive communications coach. Analyze the given transcript based on vocal clarity, filler words, "
                "pacing, and narrative structure for a Voice-Only practice session (no video evaluated). If the transcript is empty, "
                "suggest checking microphone levels. If present, give precise, actionable feedback on verbal delivery. Maximum 2 sentences."
            )
        else:
            system_prompt = (
                "You are an elite executive communications coach. Analyze the given transcript based on clarity, filler words, "
                "and narrative structure. If the transcript is empty but telemetry was flagged, suggest the user check their "
                "microphone levels. If the transcript is present, be actionable and precise. Maximum 2 sentences."
            )
        
        user_prompt = (
            f'Prompt: "{question_prompt}"\n'
            f'Mode: {mode.title()}\n'
            f'Acoustic/Communication Score: {final_confidence}/100\n'
            f'Transcript: "{actual_spoken_content}"\n'
            'Provide actionable critique.'
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        try:
            raw_response = await self.provider.chat(
                messages=messages,
                temperature=0.6,
                max_tokens=300
            )
            
            if not raw_response:
                return None

            clean_response = self.strip_reasoning_tags(raw_response)
            return clean_response if clean_response else None

        except Exception as e:
            logger.error(f"[FeedbackService] Error generating critique: {e}")
            return None
