import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.constants import AI_TOKENS, API_CALLS
from app.errors import AppError
from app.repositories import usage_repo

_LIMIT_FIELD = {API_CALLS: "api_calls_limit", AI_TOKENS: "ai_tokens_limit"}


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(now: datetime) -> datetime:
    start = month_start(now)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def seconds_until_reset(now: datetime) -> int:
    return max(1, int((next_month_start(now) - now).total_seconds()))


def check_quota(
    db: Session,
    tenant_id: uuid.UUID,
    requested: dict[str, int],
    now: datetime | None = None,
) -> None:
    """Raise AppError (402 or 429) if this request is not allowed. Never writes."""
    now = now or datetime.now(timezone.utc)

    row = usage_repo.get_subscription_and_plan(db, tenant_id)
    if row is None:
        raise AppError(402, "no_subscription", "This tenant has no subscription.")
    subscription, plan = row

    if subscription.status != "active":
        raise AppError(
            402,
            "subscription_inactive",
            f"Subscription is {subscription.status}. Update payment or upgrade to continue.",
            status=subscription.status,
        )

    since = month_start(now)
    for usage_type, quantity in requested.items():
        limit = getattr(plan, _LIMIT_FIELD[usage_type])
        used = usage_repo.sum_usage(db, tenant_id, usage_type, since)
        if used + quantity > limit:
            retry_after = seconds_until_reset(now)
            raise AppError(
                429,
                "quota_exceeded",
                f"Monthly {usage_type} quota exceeded: limit {limit}, used {used}, requested {quantity}.",
                headers={"Retry-After": str(retry_after)},
                usage_type=usage_type,
                limit=limit,
                used=used,
                requested=quantity,
                retry_after_seconds=retry_after,
            )