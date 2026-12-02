import hashlib
import hmac
import json
import time

import pytest

from app.config import settings
from tests.helpers import (
    TENANT_FREE, generate, get_usage, processed_event_count,
)

SECRET = "unit-test-signing-secret"   # a made-up test value, not a Stripe secret


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "stripe_webhook_secret", SECRET)


def sign(payload: bytes) -> str:
    ts = int(time.time())
    digest = hmac.new(SECRET.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def post_event(client, event: dict, signature: str | None = None):
    payload = json.dumps(event).encode()
    return client.post(
        "/webhooks/stripe",
        content=payload,
        headers={"Content-Type": "application/json", "Stripe-Signature": signature or sign(payload)},
    )


def checkout_event(event_id, tenant_id, sub_id="sub_test_1"):
    return {
        "id": event_id,
        "object": "event",
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_1",
            "mode": "subscription",
            "payment_status": "paid",
            "client_reference_id": str(tenant_id),
            "customer": "cus_test_1",
            "subscription": sub_id,
            "metadata": {"tenant_id": str(tenant_id)},
        }},
    }


def sub_event(event_id, event_type, sub_id="sub_test_1", status=None):
    return {
        "id": event_id,
        "object": "event",
        "type": event_type,
        "data": {"object": {"id": sub_id, "status": status}},
    }


def plan_and_status(client, tenant):
    body = get_usage(client, tenant).json()
    return body["plan"], body["status"]


def test_forged_signature_is_400_and_changes_nothing(client):
    r = post_event(client, checkout_event("evt_forged", TENANT_FREE), signature="t=1,v1=forged")
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_signature"
    assert processed_event_count() == 0
    assert plan_and_status(client, TENANT_FREE) == ("free", "active")


def test_missing_signature_is_400(client):
    payload = json.dumps(checkout_event("evt_nosig", TENANT_FREE)).encode()
    r = client.post("/webhooks/stripe", content=payload, headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"] == "missing_signature"
    assert processed_event_count() == 0


def test_checkout_completed_upgrades_free_to_pro(client):
    r = post_event(client, checkout_event("evt_1", TENANT_FREE))
    assert r.status_code == 200 and r.json() == {"status": "processed"}
    assert plan_and_status(client, TENANT_FREE) == ("pro", "active")
    assert get_usage(client, TENANT_FREE).json()["usage"]["api_calls"]["limit"] == 50_000


def test_same_event_twice_is_processed_once(client):
    event = checkout_event("evt_dup", TENANT_FREE)
    first = post_event(client, event)
    second = post_event(client, event)
    assert first.json() == {"status": "processed"}
    assert second.status_code == 200 and second.json() == {"status": "duplicate"}
    assert processed_event_count() == 1
    assert plan_and_status(client, TENANT_FREE) == ("pro", "active")


def test_subscription_deleted_returns_tenant_to_free(client):
    post_event(client, checkout_event("evt_a", TENANT_FREE))
    r = post_event(client, sub_event("evt_b", "customer.subscription.deleted"))
    assert r.json() == {"status": "processed"}
    assert plan_and_status(client, TENANT_FREE) == ("free", "active")


def test_late_updated_event_cannot_resurrect_pro(client):
    post_event(client, checkout_event("evt_a", TENANT_FREE))
    post_event(client, sub_event("evt_b", "customer.subscription.deleted"))
    r = post_event(client, sub_event("evt_c", "customer.subscription.updated", status="active"))
    assert r.json() == {"status": "ignored"}
    assert plan_and_status(client, TENANT_FREE) == ("free", "active")


def test_subscription_past_due_blocks_generate_with_402(client):
    post_event(client, checkout_event("evt_a", TENANT_FREE))
    post_event(client, sub_event("evt_b", "customer.subscription.updated", status="past_due"))
    assert plan_and_status(client, TENANT_FREE) == ("pro", "past_due")
    assert generate(client, TENANT_FREE, "after-past-due").status_code == 402


def test_unhandled_event_type_is_ignored_and_not_claimed(client):
    r = post_event(client, {"id": "evt_inv", "type": "invoice.paid", "data": {"object": {}}})
    assert r.status_code == 200 and r.json() == {"status": "ignored"}
    assert processed_event_count() == 0