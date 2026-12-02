from tests.helpers import TENANT_PRO, generate, get_usage


def test_fresh_tenant_costs_nothing(client):
    body = get_usage(client, TENANT_PRO).json()
    assert body["cost"] == {"api_calls_micro_usd": 0, "ai_tokens_micro_usd": 0, "total_micro_usd": 0}


def test_probe5_totals_match_hand_calculation(client):
    generate(client, TENANT_PRO, "cost-a", input_tokens=10_000, cached_input_tokens=4_000,
             simulated_output_tokens=2_000, reasoning_tokens=1_000)
    generate(client, TENANT_PRO, "cost-b", input_tokens=1, cached_input_tokens=1, simulated_output_tokens=1)
    generate(client, TENANT_PRO, "cost-c", input_tokens=1, cached_input_tokens=1, simulated_output_tokens=1)

    body = get_usage(client, TENANT_PRO).json()
    assert body["usage"]["api_calls"]["used"] == 3
    assert body["usage"]["ai_tokens"]["used"] == 13_004
    assert body["token_breakdown"] == {
        "input_tokens": 10_002, "cached_input_tokens": 4_002,
        "output_tokens": 2_002, "reasoning_tokens": 1_000,
    }
    assert body["cost"] == {
        "api_calls_micro_usd": 6_000, "ai_tokens_micro_usd": 19_009, "total_micro_usd": 25_009,
    }


def test_replay_does_not_change_cost(client):
    kwargs = dict(input_tokens=10_000, cached_input_tokens=4_000,
                  simulated_output_tokens=2_000, reasoning_tokens=1_000)
    generate(client, TENANT_PRO, "cost-a", **kwargs)
    before = get_usage(client, TENANT_PRO).json()["cost"]
    generate(client, TENANT_PRO, "cost-a", **kwargs)
    assert get_usage(client, TENANT_PRO).json()["cost"] == before