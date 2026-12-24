"""Test package.

Importing ``main`` loads the developer's ``.env``, which holds a real LLM key.
Blanking it first (dotenv never overrides an existing variable) stops the unit
tests from calling, and paying for, the live service.
"""
import os

for _name in ("NVIDIA_LLM_API_KEY", "LLM_API_KEY", "SENTRY_DSN", "ALERT_URL"):
    os.environ[_name] = ""
os.environ["AUTO_BACKUP"] = "false"
# The invitation gate has its own tests, which switch it on.
os.environ["INVITE_ONLY"] = "false"
os.environ["ADMIN_EMAILS"] = ""

# notifications.py reads its keys once, when first imported, so they must be set
# before any test module loads. A throwaway keypair, published here on purpose:
# it makes signatures real and keeps the developer's own keys out of the tests.
os.environ["VAPID_PUBLIC_KEY"] = (
    "BCgTqUUoQ5yBHMoAZc90UYoTXcKyFmpU3YTYwZZMjNgol28M2Zrzb_hzOi_2m78ElEO214HMFsY4GEWFV5QCyK4"
)
os.environ["VAPID_PRIVATE_KEY"] = "6UO9I7z9JWGXIZiyUf1Lyi2S-y16-RyNAd-_XIYi-TI"
