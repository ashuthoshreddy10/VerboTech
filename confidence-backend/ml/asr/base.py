from abc import ABC, abstractmethod
from typing import Optional, List
from pydantic import BaseModel, Field

class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float
    confidence: Optional[float] = None

class SegmentTimestamp(BaseModel):
    text: str
    start: float
    end: float
    words: Optional[List[WordTimestamp]] = None

class NormalizedTranscript(BaseModel):
    text: str = ""
    language: Optional[str] = "en"
    segments: Optional[List[SegmentTimestamp]] = None
    words: Optional[List[WordTimestamp]] = None
    provider: str = "nvidia_nim"
    model: str = "parakeet-1.1b-ctc"
    duration: float = 0.0
    status: str = "success"
    error: Optional[str] = None

class ASRProvider(ABC):
    @abstractmethod
    async def transcribe(self, audio_bytes: bytes, sample_rate: int = 16000) -> NormalizedTranscript:
        """
        Transcribe raw PCM or WAV audio bytes into a NormalizedTranscript object.
        """
        pass
