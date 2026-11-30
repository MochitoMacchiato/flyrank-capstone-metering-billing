import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.schemas import GenerateRequest, GenerateResponse
from app.services import meter_service

router = APIRouter()


def _parse_tenant_id(value: str | None) -> uuid.UUID:
    if not value:
        raise AppError(400, "missing_tenant", "The X-Tenant-Id header is required.")
    try:
        return uuid.UUID(value)
    except ValueError:
        raise AppError(400, "invalid_tenant", "X-Tenant-Id must be a valid UUID.")


def _validate_key(value: str | None) -> str:
    if not value or not value.strip():
        raise AppError(400, "missing_idempotency_key", "The Idempotency-Key header is required.")
    if len(value) > 255:
        raise AppError(400, "invalid_idempotency_key", "Idempotency-Key must be at most 255 characters.")
    return value.strip()


@router.post("/generate", response_model=GenerateResponse)
def generate(
    payload: GenerateRequest,
    response: Response,
    db: Session = Depends(get_db),
    x_tenant_id: Annotated[str | None, Header()] = None,
    idempotency_key: Annotated[str | None, Header()] = None,
):
    tenant_id = _parse_tenant_id(x_tenant_id)
    key = _validate_key(idempotency_key)

    result, replayed = meter_service.record_generate(db, tenant_id, key, payload)
    if replayed:
        response.headers["Idempotent-Replay"] = "true"
    return result