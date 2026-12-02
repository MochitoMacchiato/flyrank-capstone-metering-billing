import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.constants import AI_TOKENS, API_CALLS
from app.errors import AppError
from app.repositories import billing_repo, usage_repo
from app.services import pricing_service, quota_service


def get_usage(db: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> dict:
    """Current-month usage, token breakdown and cost against the plan limits. Read-only."""
    now = now or datetime.now(timezone.utc)

    if billing_repo.get_tenant(db, tenant_id) is None:
        raise AppError(404, "tenant_not_found", "No tenant with that X-Tenant-Id.")

    row = usage_repo.get_subscription_and_plan(db, tenant_id)
    if row is None:
        raise AppError(404, "no_subscription", "This tenant has no subscription.")
    subscription, plan = row

    since = quota_service.month_start(now)
    calls_used = usage_repo.sum_usage(db, tenant_id, API_CALLS, since)
    tokens_used = usage_repo.sum_usage(db, tenant_id, AI_TOKENS, since)
    breakdown = usage_repo.sum_token_breakdown(db, tenant_id, since)

    api_cost = pricing_service.api_call_cost(calls_used)
    token_cost = pricing_service.token_cost_micro_usd(pricing_service.TokenTotals(**breakdown))

    return {
        "tenant_id": str(tenant_id),
        "plan": plan.name,
        "status": subscription.status,
        "period_start": since,
        "period_end": quota_service.next_month_start(now),
        "usage": {
            API_CALLS: {"used": calls_used, "limit": plan.api_calls_limit},
            AI_TOKENS: {"used": tokens_used, "limit": plan.ai_tokens_limit},
        },
        "token_breakdown": breakdown,
        "cost": {
            "api_calls_micro_usd": api_cost,
            "ai_tokens_micro_usd": token_cost,
            "total_micro_usd": api_cost + token_cost,
        },
    }