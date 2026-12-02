from tests.helpers import (
    TENANT_FREE, TENANT_PAST_DUE, TENANT_TINY, event_counts, generate,
)


def test_api_call_boundary_5_ok_6th_rejected(client):
    for i in range(1, 6):
        assert generate(client, TENANT_TINY, f"t{i}").status_code == 200

    r = generate(client, TENANT_TINY, "t6")
    assert r.status_code == 429
    body = r.json()
    assert body["error"] == "quota_exceeded"
    assert body["usage_type"] == "api_calls"
    assert (body["limit"], body["used"], body["requested"]) == (5, 5, 1)
    assert int(r.headers["retry-after"]) > 0
    # the rejected request stored nothing
    assert event_counts(TENANT_TINY) == {"api_calls": (5, 5), "ai_tokens": (5, 100)}


def test_token_boundary_exactly_at_limit_is_allowed(client):
    assert generate(client, TENANT_TINY, "full", simulated_output_tokens=100).status_code == 200

    r = generate(client, TENANT_TINY, "over", simulated_output_tokens=1)
    assert r.status_code == 429
    body = r.json()
    assert body["usage_type"] == "ai_tokens"
    assert (body["limit"], body["used"], body["requested"]) == (100, 100, 1)


def test_one_over_the_limit_is_all_or_nothing(client):
    r = generate(client, TENANT_TINY, "big", simulated_output_tokens=101)
    assert r.status_code == 429
    assert event_counts(TENANT_TINY) == {}


def test_input_and_reasoning_tokens_count_toward_quota(client):
    r = generate(client, TENANT_TINY, "in", input_tokens=80, simulated_output_tokens=30)
    assert r.status_code == 429 and r.json()["requested"] == 110

    r = generate(client, TENANT_TINY, "re", simulated_output_tokens=50, reasoning_tokens=51)
    assert r.status_code == 429 and r.json()["requested"] == 101


def test_cached_tokens_are_not_double_counted_in_quota(client):
    # input 60 (all cached) + output 40 = 100 total, exactly the limit
    r = generate(
        client, TENANT_TINY, "c", input_tokens=60, cached_input_tokens=60, simulated_output_tokens=40
    )
    assert r.status_code == 200
    assert r.json()["usage"]["ai_tokens"] == 100


def test_retry_of_accepted_request_is_replayed_when_quota_is_full(client):
    for i in range(1, 6):
        generate(client, TENANT_TINY, f"t{i}")
    assert generate(client, TENANT_TINY, "t6").status_code == 429

    replay = generate(client, TENANT_TINY, "t1")
    assert replay.status_code == 200
    assert replay.headers["idempotent-replay"] == "true"


def test_full_tenant_does_not_affect_another_tenant(client):
    for i in range(1, 6):
        generate(client, TENANT_TINY, f"t{i}")
    assert generate(client, TENANT_TINY, "t6").status_code == 429
    assert generate(client, TENANT_FREE, "other").status_code == 200


def test_past_due_subscription_is_402_and_stores_nothing(client):
    r = generate(client, TENANT_PAST_DUE, "pd")
    assert r.status_code == 402
    assert r.json()["error"] == "subscription_inactive"
    assert r.json()["status"] == "past_due"
    assert event_counts(TENANT_PAST_DUE) == {}