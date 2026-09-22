"""Generate a VAPID keypair for Web Push.

Run once per deployment and put the output in the environment:

    python -m jobs.generate_vapid_keys

The public key is handed to every browser that subscribes (it is the
``applicationServerKey``), so it is not a secret. The private key signs those
subscriptions and must be treated like any other credential - if it leaks,
rotate it, which invalidates every existing subscription and forces users to
re-grant permission.
"""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def _b64url(data: bytes) -> str:
    """Unpadded base64url, which is what the Web Push spec expects."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate() -> tuple[str, str]:
    """Return (public_key, private_key) as base64url strings."""
    key = ec.generate_private_key(ec.SECP256R1())

    public = _b64url(
        key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
    )
    private = _b64url(key.private_numbers().private_value.to_bytes(32, "big"))
    return public, private


def main() -> int:
    public, private = generate()
    print("# Add these to confidence-backend/.env")
    print(f"VAPID_PUBLIC_KEY={public}")
    print(f"VAPID_PRIVATE_KEY={private}")
    print("VAPID_SUBJECT=mailto:you@example.com")
    print()
    print("Keep VAPID_PRIVATE_KEY secret. Rotating it invalidates every")
    print("existing subscription and forces users to re-grant permission.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
