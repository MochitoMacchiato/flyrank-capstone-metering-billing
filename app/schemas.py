from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=10_000)
    simulated_output_tokens: int = Field(ge=1, le=1_000_000)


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