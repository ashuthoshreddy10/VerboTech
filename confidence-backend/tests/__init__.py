"""Test package.

Importing ``main`` loads the developer's ``.env``, which holds a real LLM key.
Blanking it first (dotenv never overrides an existing variable) stops the unit
tests from calling, and paying for, the live service.
"""
import os

for _name in ("NVIDIA_LLM_API_KEY", "LLM_API_KEY", "SENTRY_DSN"):
    os.environ[_name] = ""
