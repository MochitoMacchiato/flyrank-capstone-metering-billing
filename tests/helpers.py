from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import ProcessedEvent, UsageEvent
from scripts.seed import TENANT_FREE, TENANT_PAST_DUE, TENANT_PRO, TENANT_TINY  # noqa: F401


def generate(client, tenant, key, **overrides):
    body = {"prompt": "hi", "simulated_output_tokens": 20}
    body.update(overrides)
    return client.post(
        "/generate",
        json=body,
        headers={"X-Tenant-Id": str(tenant), "Idempotency-Key": key},
    )


def get_usage(client, tenant):
    return client.get("/usage", headers={"X-Tenant-Id": str(tenant)})


def event_counts(tenant) -> dict[str, tuple[int, int]]:
    """{usage_type: (row_count, sum_of_quantity)} straight from the database."""
    stmt = (
        select(UsageEvent.usage_type, func.count(), func.sum(UsageEvent.quantity))
        .where(UsageEvent.tenant_id == tenant)
        .group_by(UsageEvent.usage_type)
    )
    with SessionLocal() as db:
        return {row[0]: (int(row[1]), int(row[2])) for row in db.execute(stmt)}


def processed_event_count() -> int:
    with SessionLocal() as db:
        return int(db.scalar(select(func.count()).select_from(ProcessedEvent)))