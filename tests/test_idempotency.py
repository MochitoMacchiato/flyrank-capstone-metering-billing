from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import TENANT_FREE, TENANT_PRO, event_counts, generate


def test_same_key_twice_records_one_event(client):
    first = generate(client, TENANT_FREE, "probe1-001", simulated_output_tokens=2500)
    second = generate(client, TENANT_FREE, "probe1-001", simulated_output_tokens=2500)

    assert first.status_code == 200 and second.status_code == 200
    assert "idempotent-replay" not in first.headers
    assert second.headers["idempotent-replay"] == "true"
    assert second.json() == first.json()
    assert event_counts(TENANT_FREE) == {"api_calls": (1, 1), "ai_tokens": (1, 2500)}


def test_different_keys_are_separate_events(client):
    generate(client, TENANT_FREE, "a")
    generate(client, TENANT_FREE, "b")
    assert event_counts(TENANT_FREE) == {"api_calls": (2, 2), "ai_tokens": (2, 40)}


def test_same_key_on_two_tenants_is_not_shared(client):
    a = generate(client, TENANT_FREE, "shared-key")
    b = generate(client, TENANT_PRO, "shared-key")
    assert "idempotent-replay" not in a.headers
    assert "idempotent-replay" not in b.headers
    assert event_counts(TENANT_FREE)["api_calls"] == (1, 1)
    assert event_counts(TENANT_PRO)["api_calls"] == (1, 1)


def test_key_reused_with_different_body_is_422(client):
    generate(client, TENANT_FREE, "k1", simulated_output_tokens=20)
    r = generate(client, TENANT_FREE, "k1", simulated_output_tokens=999)
    assert r.status_code == 422
    assert r.json()["error"] == "idempotency_key_reused"
    assert event_counts(TENANT_FREE) == {"api_calls": (1, 1), "ai_tokens": (1, 20)}


def test_concurrent_requests_with_one_key_create_one_event(clean_db):
    def send(_):
        return generate(TestClient(app), TENANT_FREE, "race-1")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(send, range(6)))

    assert all(r.status_code == 200 for r in results)
    replays = [r for r in results if r.headers.get("idempotent-replay") == "true"]
    assert len(replays) == 5                      # exactly one request did the work
    assert event_counts(TENANT_FREE) == {"api_calls": (1, 1), "ai_tokens": (1, 20)}