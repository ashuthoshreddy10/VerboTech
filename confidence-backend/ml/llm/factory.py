import os
import logging
from ml.llm.base import LLMProvider
from ml.llm.nvidia import NvidiaLLMProvider

logger = logging.getLogger("llm_factory")

def get_llm_provider() -> LLMProvider:
    """
    Factory function returning the configured LLMProvider instance.
    Reads LLM_PROVIDER environment variable (default: 'nvidia';
    'openai_compatible' reads LLM_BASE_URL, LLM_MODEL and LLM_API_KEY).
    """
    provider_type = os.getenv("LLM_PROVIDER", "nvidia").lower().strip()
    
    if provider_type == "nvidia":
        return NvidiaLLMProvider()
    if provider_type == "openai_compatible":
        # Any service that speaks the chat-completions protocol. NVIDIA's
        # hosted catalogue is licensed for evaluation only, so a commercial
        # deployment needs a way off it that is configuration, not code.
        base_url = os.getenv("LLM_BASE_URL", "").strip()
        model = os.getenv("LLM_MODEL", "").strip()
        if not base_url or not model:
            raise RuntimeError(
                "LLM_PROVIDER=openai_compatible needs LLM_BASE_URL and LLM_MODEL"
            )
        return NvidiaLLMProvider(
            api_key=os.getenv("LLM_API_KEY", "").strip() or "missing",
            base_url=base_url,
            model=model,
        )
    else:
        logger.info(f"Unknown LLM_PROVIDER '{provider_type}', defaulting to NvidiaLLMProvider")
        return NvidiaLLMProvider()
