import uuid

from sqlalchemy.orm import Session

from app.models import Tenant


def get_tenant(db: Session, tenant_id: uuid.UUID) -> Tenant | None:
    return db.get(Tenant, tenant_id)