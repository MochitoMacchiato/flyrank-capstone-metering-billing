import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import Plan, ProcessedEvent, Subscription, Tenant

_UPDATABLE = {"plan_id", "status", "stripe_customer_id", "stripe_subscription_id"}


def _check_fields(fields: dict) -> None:
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"Not updatable: {sorted(unknown)}")


def get_tenant(db: Session, tenant_id: uuid.UUID) -> Tenant | None:
    return db.get(Tenant, tenant_id)


def get_plan_by_name(db: Session, name: str) -> Plan | None:
    return db.scalar(select(Plan).where(Plan.name == name))


def get_subscription_by_tenant(db: Session, tenant_id: uuid.UUID) -> Subscription | None:
    stmt = select(Subscription).where(Subscription.tenant_id == tenant_id).with_for_update()
    return db.scalar(stmt)


def get_subscription_by_stripe_id(db: Session, stripe_subscription_id: str) -> Subscription | None:
    stmt = (
        select(Subscription)
        .where(Subscription.stripe_subscription_id == stripe_subscription_id)
        .with_for_update()
    )
    return db.scalar(stmt)


def list_linked_subscriptions(db: Session) -> list[Subscription]:
    """Every subscription we believe is live at Stripe (has a stripe_subscription_id)."""
    stmt = (
        select(Subscription)
        .where(Subscription.stripe_subscription_id.is_not(None))
        .order_by(Subscription.id)
    )
    return list(db.scalars(stmt))


def create_subscription(db: Session, tenant_id: uuid.UUID, **fields) -> Subscription:
    _check_fields(fields)
    subscription = Subscription(tenant_id=tenant_id, **fields)
    db.add(subscription)
    db.flush()
    return subscription


def update_subscription(db: Session, subscription: Subscription, **fields) -> None:
    _check_fields(fields)
    for name, value in fields.items():
        setattr(subscription, name, value)
    db.flush()


def claim_event(db: Session, event_id: str, event_type: str) -> bool:
    """Record this Stripe event id. True if we claimed it, False if it was already there."""
    stmt = (
        pg_insert(ProcessedEvent)
        .values(id=event_id, event_type=event_type)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(ProcessedEvent.id)
    )
    return db.scalar(stmt) is not None