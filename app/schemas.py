from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=10_000)
    simulated_output_tokens: int = Field(ge=1, le=1_000_000)
    input_tokens: int = Field(default=0, ge=0, le=1_000_000)
    cached_input_tokens: int = Field(default=0, ge=0, le=1_000_000)
    reasoning_tokens: int = Field(default=0, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def cached_is_subset_of_input(self):
        if self.cached_input_tokens > self.input_tokens:
            raise ValueError("cached_input_tokens cannot exceed input_tokens")
        return self


class UsageSummary(BaseModel):
    api_calls: int
    ai_tokens: int


class GenerateResponse(BaseModel):
    tenant_id: str
    idempotency_key: str
    output: str
    usage: UsageSummary


class CheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str


class UsageItem(BaseModel):
    used: int
    limit: int


class UsageDetail(BaseModel):
    api_calls: UsageItem
    ai_tokens: UsageItem


class TokenBreakdown(BaseModel):
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_tokens: int


class CostSummary(BaseModel):
    api_calls_micro_usd: int
    ai_tokens_micro_usd: int
    total_micro_usd: int


class UsageResponse(BaseModel):
    tenant_id: str
    plan: str
    status: str
    period_start: datetime
    period_end: datetime
    usage: UsageDetail
    token_breakdown: TokenBreakdown
    cost: CostSummary