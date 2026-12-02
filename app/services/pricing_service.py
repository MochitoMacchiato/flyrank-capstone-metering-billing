from dataclasses import dataclass

from app.config import PRICING, Pricing


@dataclass(frozen=True)
class TokenTotals:
    input_tokens: int          # includes cached tokens
    cached_input_tokens: int   # subset of input_tokens
    output_tokens: int
    reasoning_tokens: int      # billed as output


def api_call_cost(calls: int, pricing: Pricing = PRICING) -> int:
    return calls * pricing.api_call


def token_cost_micro_usd(totals: TokenTotals, pricing: Pricing = PRICING) -> int:
    fresh = totals.input_tokens - totals.cached_input_tokens
    if min(fresh, totals.cached_input_tokens, totals.output_tokens, totals.reasoning_tokens) < 0:
        raise ValueError("token counts must be non-negative and cached must not exceed input")

    numerator = (
        fresh * pricing.fresh_input_per_m
        + totals.cached_input_tokens * pricing.cached_input_per_m
        + (totals.output_tokens + totals.reasoning_tokens) * pricing.output_per_m
    )
    # One integer division, rounding half up, once. No floats anywhere.
    return (numerator + pricing.tokens_per_unit // 2) // pricing.tokens_per_unit