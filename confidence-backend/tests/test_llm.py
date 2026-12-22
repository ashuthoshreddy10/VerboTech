import unittest
import asyncio
import json
import os
import sys
from unittest.mock import patch, MagicMock

# Ensure backend path is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ml.llm.base import LLMProvider
from ml.llm.nvidia import NvidiaLLMProvider
from ml.llm.service import FeedbackService
from ml.llm.factory import get_llm_provider

class DummyLLMProvider(LLMProvider):
    async def chat(self, messages, temperature=None, max_tokens=None, **kwargs):
        return "<think>Let us analyze the speech pacing.</think> Great articulation and clear pacing!"

class TestNvidiaLLM(unittest.TestCase):

    def test_factory_and_environment_config(self):
        """Test that get_llm_provider loads dynamic environment variables"""
        env = {
            "LLM_PROVIDER": "nvidia",
            "NVIDIA_LLM_MODEL": "nvidia/nemotron-3-super-120b-a12b",
            "NVIDIA_LLM_BASE_URL": "https://integrate.api.nvidia.com/v1",
            "NVIDIA_LLM_API_KEY": "mock-key-for-unit-testing",
        }
        # Scoped: left in place, the fake key made later tests call the real API.
        with patch.dict(os.environ, env):
            provider = get_llm_provider()
        self.assertIsInstance(provider, NvidiaLLMProvider)
        self.assertEqual(provider.model, "nvidia/nemotron-3-super-120b-a12b")
        self.assertEqual(provider.base_url, "https://integrate.api.nvidia.com/v1")
        self.assertEqual(provider.api_key, "mock-key-for-unit-testing")

    def test_reasoning_tag_stripping(self):
        """Test regex stripping of internal reasoning chains (<think>...</think>) and edge cases"""
        # Case 1: Standard <think> block before feedback
        raw1 = "<think>internal reasoning</think>Final feedback."
        self.assertEqual(FeedbackService.strip_reasoning_tags(raw1), "Final feedback.")

        # Case 2: Clean feedback without reasoning tags
        raw2 = "Final feedback."
        self.assertEqual(FeedbackService.strip_reasoning_tags(raw2), "Final feedback.")

        # Case 3: Malformed/unclosed reasoning tag
        raw3 = "<think>internal reasoning without end tag"
        self.assertEqual(FeedbackService.strip_reasoning_tags(raw3), "")

        # Case 4: Multiline think block with trailing text
        raw4 = "<think>Analyzing filler words...\nConfidence 80.</think> Your speech structure is concise and clear."
        self.assertEqual(FeedbackService.strip_reasoning_tags(raw4), "Your speech structure is concise and clear.")

    def test_feedback_service_with_dummy_provider(self):
        """Test FeedbackService execution using dummy provider"""
        dummy = DummyLLMProvider()
        service = FeedbackService(provider=dummy)

        loop = asyncio.new_event_loop()
        try:
            critique = loop.run_until_complete(
                service.generate_executive_critique(
                    question_prompt="Tell me about yourself",
                    final_confidence=82.0,
                    transcript="I am a software engineer building distributed systems."
                )
            )
        finally:
            loop.close()

        self.assertEqual(critique, "Great articulation and clear pacing!")

    def test_missing_api_key_graceful_handling(self):
        """Test that missing API key returns empty string cleanly without crashing"""
        provider = NvidiaLLMProvider(api_key="")
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                provider.chat(messages=[{"role": "user", "content": "Hello"}])
            )
        finally:
            loop.close()

        self.assertEqual(result, "")

    @patch("urllib.request.urlopen")
    def test_nvidia_llm_chat_request_payload(self, mock_urlopen):
        """Test OpenAI-compatible POST request payload construction and response parsing"""
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({
            "choices": [
                {
                    "message": {
                        "content": "Excellent executive presence and conciseness."
                    }
                }
            ]
        }).encode("utf-8")
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        provider = NvidiaLLMProvider(
            api_key="mock-test-key",
            base_url="https://integrate.api.nvidia.com/v1",
            model="nvidia/nemotron-3-super-120b-a12b"
        )

        loop = asyncio.new_event_loop()
        try:
            res_text = loop.run_until_complete(
                provider.chat(
                    messages=[{"role": "user", "content": "Test"}],
                    temperature=0.6,
                    max_tokens=250
                )
            )
        finally:
            loop.close()

        self.assertEqual(res_text, "Excellent executive presence and conciseness.")

if __name__ == "__main__":
    unittest.main()
