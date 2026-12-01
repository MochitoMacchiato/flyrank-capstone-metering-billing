from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.api.deps import parse_tenant_id
from app.db import get_db
from app.schemas import UsageResponse
from app.services import usage_service

router = APIRouter()


@router.get("/usage", response_model=UsageResponse)
def usage(
    db: Session = Depends(get_db),
    x_tenant_id: Annotated[str | None, Header()] = None,
):
    tenant_id = parse_tenant_id(x_tenant_id)
    return usage_service.get_usage(db, tenant_id)