from tests.helpers import TENANT_FREE, event_counts, generate


def test_missing_idempotency_key_is_400(client):
    r = client.post(
        "/generate",
        json={"prompt": "hi", "simulated_output_tokens": 1},
        headers={"X-Tenant-Id": str(TENANT_FREE)},
    )
    assert r.status_code == 400
    assert r.json()["error"] == "missing_idempotency_key"


def test_missing_tenant_header_is_400(client):
    r = client.post(
        "/generate",
        json={"prompt": "hi", "simulated_output_tokens": 1},
        headers={"Idempotency-Key": "k"},
    )
    assert r.status_code == 400
    assert r.json()["error"] == "missing_tenant"


def test_malformed_tenant_id_is_400_not_500(client):
    r = client.get("/usage", headers={"X-Tenant-Id": "hello"})
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_tenant"


def test_unknown_tenant_is_404(client):
    r = generate(client, "99999999-9999-9999-9999-999999999999", "k")
    assert r.status_code == 404
    assert r.json()["error"] == "tenant_not_found"


def test_cached_greater_than_input_is_422_and_stores_nothing(client):
    r = generate(client, TENANT_FREE, "bad", input_tokens=3, cached_input_tokens=5)
    assert r.status_code == 422
    assert event_counts(TENANT_FREE) == {}


def test_zero_output_tokens_is_422(client):
    assert generate(client, TENANT_FREE, "zero", simulated_output_tokens=0).status_code == 422