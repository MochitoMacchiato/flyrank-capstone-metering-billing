import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Plan, Subscription, Tenant

TENANT_FREE = uuid.UUID("00000000-0000-0000-0000-000000000001")
TENANT_PRO = uuid.UUID("00000000-0000-0000-0000-000000000002")
TENANT_TINY = uuid.UUID("00000000-0000-0000-0000-000000000003")
TENANT_PAST_DUE = uuid.UUID("00000000-0000-0000-0000-000000000004")

PLANS = [
    {"name": "free", "api_calls_limit": 1_000, "ai_tokens_limit": 100_000},
    {"name": "pro", "api_calls_limit": 50_000, "ai_tokens_limit": 5_000_000},
    # demo/test only: tiny limits make the quota boundary quick to show
    {"name": "tiny", "api_calls_limit": 5, "ai_tokens_limit": 100},
]


def get_or_create_plan(db, data):
    plan = db.scalar(select(Plan).where(Plan.name == data["name"]))
    if plan is None:
        plan = Plan(**data)
        db.add(plan)
        db.flush()
    return plan


def get_or_create_tenant(db, tenant_id, name, plan, status="active"):
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        tenant = Tenant(id=tenant_id, name=name)
        db.add(tenant)
        db.flush()
        db.add(Subscription(tenant_id=tenant.id, plan_id=plan.id, status=status))
    return tenant


def main():
    with SessionLocal() as db:
        plans = {p["name"]: get_or_create_plan(db, p) for p in PLANS}
        get_or_create_tenant(db, TENANT_FREE, "Demo Free Tenant", plans["free"])
        get_or_create_tenant(db, TENANT_PRO, "Demo Pro Tenant", plans["pro"])
        get_or_create_tenant(db, TENANT_TINY, "Demo Tiny Tenant", plans["tiny"])
        get_or_create_tenant(
            db, TENANT_PAST_DUE, "Demo Past-Due Tenant", plans["free"], status="past_due"
        )
        db.commit()
    print("Seed complete.")
    print(f"  free tenant:     {TENANT_FREE}")
    print(f"  pro tenant:      {TENANT_PRO}")
    print(f"  tiny tenant:     {TENANT_TINY}")
    print(f"  past-due tenant: {TENANT_PAST_DUE}")


if __name__ == "__main__":
    main()