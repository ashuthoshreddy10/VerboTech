import os
import logging
from ml.llm.base import LLMProvider
from ml.llm.nvidia import NvidiaLLMProvider

logger = logging.getLogger("llm_factory")

def get_llm_provider() -> LLMProvider:
    """
    Factory function returning the configured LLMProvider instance.
    Reads LLM_PROVIDER environment variable (default: 'nvidia').
    """
    provider_type = os.getenv("LLM_PROVIDER", "nvidia").lower().strip()
    
    if provider_type == "nvidia":
        return NvidiaLLMProvider()
    else:
        logger.info(f"Unknown LLM_PROVIDER '{provider_type}', defaulting to NvidiaLLMProvider")
        return NvidiaLLMProvider()
