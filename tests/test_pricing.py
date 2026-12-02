import pytest

from app.services.pricing_service import TokenTotals, api_call_cost, token_cost_micro_usd as cost


def test_worked_example_from_design_doc():
    # fresh 6,000, cached 4,000, output+reasoning 3,000
    assert cost(TokenTotals(10_000, 4_000, 2_000, 1_000)) == 19_000


def test_month_totals_price_to_19009():
    assert cost(TokenTotals(10_002, 4_002, 2_002, 1_000)) == 19_009


def test_summing_first_differs_from_pricing_each_event():
    per_event = (
        cost(TokenTotals(10_000, 4_000, 2_000, 1_000))
        + cost(TokenTotals(1, 1, 1, 0))
        + cost(TokenTotals(1, 1, 1, 0))
    )
    assert per_event == 19_008          # each small event rounds down on its own
    assert cost(TokenTotals(10_002, 4_002, 2_002, 1_000)) == 19_009


def test_reasoning_is_billed_as_output():
    assert cost(TokenTotals(0, 0, 0, 1_000)) == cost(TokenTotals(0, 0, 1_000, 0)) == 4_000


def test_cached_input_is_cheaper_than_fresh():
    assert cost(TokenTotals(1_000_000, 0, 0, 0)) == 1_000_000
    assert cost(TokenTotals(1_000_000, 1_000_000, 0, 0)) == 250_000


def test_cached_is_not_added_on_top_of_input():
    # all 1,000 input tokens are cached: cost is 1,000 cached tokens, not 2,000 tokens
    assert cost(TokenTotals(1_000, 1_000, 0, 0)) == 250


def test_rounds_half_up_once():
    assert cost(TokenTotals(2, 2, 0, 0)) == 1   # 0.5 micro-USD rounds up
    assert cost(TokenTotals(1, 1, 0, 0)) == 0   # 0.25 rounds down


def test_zero_usage_costs_nothing():
    assert cost(TokenTotals(0, 0, 0, 0)) == 0


def test_cached_greater_than_input_is_rejected():
    with pytest.raises(ValueError):
        cost(TokenTotals(5, 8, 0, 0))


def test_api_call_cost():
    assert api_call_cost(3) == 6_000