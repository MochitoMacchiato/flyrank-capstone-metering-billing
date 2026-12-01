import uuid

from app.errors import AppError


def parse_tenant_id(value: str | None) -> uuid.UUID:
    if not value:
        raise AppError(400, "missing_tenant", "The X-Tenant-Id header is required.")
    try:
        return uuid.UUID(value)
    except ValueError:
        raise AppError(400, "invalid_tenant", "X-Tenant-Id must be a valid UUID.")