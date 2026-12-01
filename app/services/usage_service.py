import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.constants import AI_TOKENS, API_CALLS
from app.errors import AppError
from app.repositories import billing_repo, usage_repo
from app.services import quota_service


def get_usage(db: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> dict:
    """Current-month usage against the tenant's plan limits. Read-only."""
    now = now or datetime.now(timezone.utc)

    if billing_repo.get_tenant(db, tenant_id) is None:
        raise AppError(404, "tenant_not_found", "No tenant with that X-Tenant-Id.")

    row = usage_repo.get_subscription_and_plan(db, tenant_id)
    if row is None:
        raise AppError(404, "no_subscription", "This tenant has no subscription.")
    subscription, plan = row

    since = quota_service.month_start(now)
    return {
        "tenant_id": str(tenant_id),
        "plan": plan.name,
        "status": subscription.status,
        "period_start": since,
        "period_end": quota_service.next_month_start(now),
        "usage": {
            API_CALLS: {
                "used": usage_repo.sum_usage(db, tenant_id, API_CALLS, since),
                "limit": plan.api_calls_limit,
            },
            AI_TOKENS: {
                "used": usage_repo.sum_usage(db, tenant_id, AI_TOKENS, since),
                "limit": plan.ai_tokens_limit,
            },
        },
    }