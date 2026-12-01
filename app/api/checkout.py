from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.api.deps import parse_tenant_id
from app.db import get_db
from app.schemas import CheckoutResponse
from app.services import billing_service

router = APIRouter()


@router.post("/checkout", response_model=CheckoutResponse)
def checkout(
    db: Session = Depends(get_db),
    x_tenant_id: Annotated[str | None, Header()] = None,
):
    tenant_id = parse_tenant_id(x_tenant_id)
    return billing_service.create_checkout_session(db, tenant_id)