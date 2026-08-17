import os
import logging
from ml.asr.base import ASRProvider
from ml.asr.nvidia_nim import NvidiaNimASRProvider

logger = logging.getLogger("asr_factory")

def get_asr_provider() -> ASRProvider:
    """
    Factory function returning the configured ASRProvider instance.
    Reads ASR_PROVIDER environment variable (default: 'nvidia').
    """
    provider_type = os.getenv("ASR_PROVIDER", "nvidia").lower().strip()
    
    if provider_type == "nvidia" or provider_type == "nvidia_nim":
        return NvidiaNimASRProvider()
    else:
        logger.info(f"Unknown ASR_PROVIDER '{provider_type}', defaulting to NvidiaNimASRProvider")
        return NvidiaNimASRProvider()
