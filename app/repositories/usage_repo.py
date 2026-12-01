import uuid

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import Plan, Subscription, Tenant, UsageEvent


def get_tenant_for_update(db: Session, tenant_id: uuid.UUID) -> Tenant | None:
    stmt = select(Tenant).where(Tenant.id == tenant_id).with_for_update()
    return db.scalar(stmt)


def get_event(db: Session, tenant_id: uuid.UUID, key: str, usage_type: str) -> UsageEvent | None:
    stmt = select(UsageEvent).where(
        UsageEvent.tenant_id == tenant_id,
        UsageEvent.idempotency_key == key,
        UsageEvent.usage_type == usage_type,
    )
    return db.scalar(stmt)


def insert_event(
    db: Session,
    tenant_id: uuid.UUID,
    usage_type: str,
    quantity: int,
    key: str,
    snapshot: dict | None = None,
) -> int | None:
    """Insert one usage event. Returns its id, or None if this key already exists."""
    stmt = (
        pg_insert(UsageEvent)
        .values(
            tenant_id=tenant_id,
            usage_type=usage_type,
            quantity=quantity,
            idempotency_key=key,
            response_snapshot=snapshot,
        )
        .on_conflict_do_nothing(constraint="uq_usage_idempotency")
        .returning(UsageEvent.id)
    )
    return db.scalar(stmt)


def get_subscription_and_plan(db: Session, tenant_id: uuid.UUID):
    stmt = (
        select(Subscription, Plan)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.tenant_id == tenant_id)
    )
    return db.execute(stmt).first()   # (Subscription, Plan) or None


def sum_usage(db: Session, tenant_id: uuid.UUID, usage_type: str, since: datetime) -> int:
    stmt = select(func.coalesce(func.sum(UsageEvent.quantity), 0)).where(
        UsageEvent.tenant_id == tenant_id,
        UsageEvent.usage_type == usage_type,
        UsageEvent.created_at >= since,
    )
    return int(db.scalar(stmt))