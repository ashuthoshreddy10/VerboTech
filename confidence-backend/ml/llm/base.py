from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any

class LLMProvider(ABC):
    @abstractmethod
    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any
    ) -> str:
        """
        Generic provider-independent chat completion interface.
        """
        pass
