import os
import json
import asyncio
import logging
import time
import urllib.request
import urllib.error
from typing import Optional, List, Dict, Any
from ml.llm.base import LLMProvider

logger = logging.getLogger("nvidia_llm_provider")

DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
# Hosted models get retired. When the previous default was, every session was
# quietly scored without a relevance check, so there is now a second choice.
DEFAULT_FALLBACK = "nvidia/nemotron-3.5-lightning-30b-a3b"

# When each model was last found to be gone. Remembered for a while so every
# request does not rediscover it, but not forever: a 404 can be temporary.
_retired: Dict[str, float] = {}
RETIRED_RECHECK_SEC = 3600.0


def _extra_body(model: str) -> Dict[str, Any]:
    """Provider-specific request fields.

    Nemotron models reason by default and spend the whole token budget doing
    it, returning an empty reply. ``LLM_EXTRA_BODY`` (JSON) overrides this.
    """
    configured = os.getenv("LLM_EXTRA_BODY", "").strip()
    if configured:
        try:
            value = json.loads(configured)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        logger.error("LLM_EXTRA_BODY is not a JSON object; ignoring it")
    if "nemotron" in model:
        return {"chat_template_kwargs": {"enable_thinking": False}}
    return {}

class NvidiaLLMProvider(LLMProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 15.0
    ):
        self.api_key = api_key or os.getenv("NVIDIA_LLM_API_KEY", "")
        self.base_url = (base_url or os.getenv("NVIDIA_LLM_BASE_URL", "https://integrate.api.nvidia.com/v1")).rstrip("/")
        self.model = model or os.getenv("NVIDIA_LLM_MODEL", DEFAULT_MODEL)
        fallbacks = os.getenv("NVIDIA_LLM_FALLBACK_MODELS", DEFAULT_FALLBACK if model is None else "")
        self.models = [self.model] + [
            m.strip() for m in fallbacks.split(",") if m.strip() and m.strip() != self.model
        ]
        self.timeout = timeout

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any
    ) -> str:
        """
        Executes an OpenAI-compatible chat completion request against NVIDIA NIM API.
        """
        if not self.api_key:
            logger.warning("[NVIDIA LLM] NVIDIA_LLM_API_KEY is missing. Skipping API call.")
            return ""

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }

        base_payload = {
            "model": "",  # filled in per attempt
            "messages": messages,
            "temperature": temperature if temperature is not None else 0.6,
            "top_p": kwargs.get("top_p", 0.95),
            "max_tokens": max_tokens if max_tokens is not None else 300
        }

        # Include additional optional NVIDIA parameters if passed
        for k, v in kwargs.items():
            if k not in base_payload and k != "top_p":
                base_payload[k] = v

        def _make_http_request(model: str) -> Optional[str]:
            """The reply, "" on a failure worth retrying, None if the model is gone."""
            payload = {**base_payload, **_extra_body(model), "model": model}
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(url, data=req_data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    resp_bytes = resp.read()
                    resp_json = json.loads(resp_bytes.decode("utf-8"))
                    choices = resp_json.get("choices", [])
                    if choices and len(choices) > 0:
                        content = choices[0].get("message", {}).get("content", "")
                        return content or ""
                    return ""
            except urllib.error.HTTPError as e:
                error_body = e.read().decode("utf-8", errors="ignore")
                if e.code in (404, 410):
                    # NVIDIA retires hosted models on a published schedule. The
                    # symptom is an empty critique card, which looks like a bug
                    # in this app, so name the real cause and the fix.
                    logger.error(
                        "[NVIDIA LLM] Model %r is unavailable (HTTP %d). It has most "
                        "likely reached end of life - set NVIDIA_LLM_MODEL to a current "
                        "model (GET %s/models lists them). Response: %s",
                        model,
                        e.code,
                        self.base_url,
                        error_body[:300],
                    )
                    _retired[model] = time.monotonic()
                    return None
                elif e.code in (401, 403):
                    logger.error(
                        "[NVIDIA LLM] Authentication rejected (HTTP %d). Check "
                        "NVIDIA_LLM_API_KEY. Response: %s",
                        e.code,
                        error_body[:300],
                    )
                else:
                    logger.error(
                        "[NVIDIA LLM] HTTP %d %s - %s", e.code, e.reason, error_body[:300]
                    )
                return ""
            except Exception as e:
                logger.error(f"[NVIDIA LLM] Connection Error: {e}")
                return ""

        try:
            for model in self.models:
                gone_at = _retired.get(model)
                if gone_at is not None and time.monotonic() - gone_at < RETIRED_RECHECK_SEC:
                    continue
                reply = await asyncio.to_thread(_make_http_request, model)
                if reply is not None:
                    return reply
            logger.error("[NVIDIA LLM] No configured model is available: %s", self.models)
            return ""
        except Exception as err:
            logger.error(f"[NVIDIA LLM] Async Execution Error: {err}")
            return ""
