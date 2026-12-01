"""Re-send a real Stripe event to the local webhook, signed with the webhook secret.

Usage: python -m scripts.replay_event evt_123 --times 2
"""
import argparse
import hashlib
import hmac
import time

import httpx

from app.config import settings

DEFAULT_URL = "http://localhost:8000/webhooks/stripe"


def sign(payload: bytes) -> str:
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.".encode() + payload
    digest = hmac.new(
        settings.stripe_webhook_secret.encode(), signed_payload, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event_id")
    parser.add_argument("--times", type=int, default=2)
    parser.add_argument("--url", default=DEFAULT_URL)
    args = parser.parse_args()

    if not (settings.stripe_api_key and settings.stripe_webhook_secret):
        raise SystemExit("Set STRIPE_API_KEY and STRIPE_WEBHOOK_SECRET in .env first.")

    fetched = httpx.get(
        f"https://api.stripe.com/v1/events/{args.event_id}",
        auth=(settings.stripe_api_key, ""),
        timeout=15,
    )
    fetched.raise_for_status()
    payload = fetched.content  # the event JSON exactly as Stripe returned it

    for attempt in range(1, args.times + 1):
        response = httpx.post(
            args.url,
            content=payload,
            headers={"Content-Type": "application/json", "Stripe-Signature": sign(payload)},
            timeout=15,
        )
        print(f"send {attempt}: HTTP {response.status_code} {response.text}")


if __name__ == "__main__":
    main()