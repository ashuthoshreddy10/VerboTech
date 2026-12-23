"""Turn on phone alerts, or test the ones already set.

    python -m jobs.setup_alerts

Creates a private ntfy.sh topic, saves it as ALERT_URL in .env and sends a test.
Anyone who knows the topic address can read the alerts, so keep it to yourself.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv, set_key

from monitoring import post_alert

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def main() -> None:
    load_dotenv(ENV_FILE)
    url = os.getenv("ALERT_URL", "").strip()
    if not url:
        url = f"https://ntfy.sh/{secrets.token_urlsafe(18)}"
        set_key(ENV_FILE, "ALERT_URL", url, quote_mode="never")
        print(f"Saved a new alert address in {ENV_FILE}")
    print(f"\n1. Open {url}\n   or add that topic in the free ntfy phone app.")
    print("2. Press Subscribe.")
    input("3. Press Enter here to send a test. ")
    post_alert(url, "Test alert. Server alerts are working.")
    print("Sent. Restart the server so it starts using this address.")


if __name__ == "__main__":
    main()
