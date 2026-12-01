from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import webhook_service

router = APIRouter()


@router.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    db: Session = Depends(get_db),
    stripe_signature: Annotated[str | None, Header()] = None,
):
    payload = await request.body()  # exact bytes Stripe signed
    return await run_in_threadpool(
        webhook_service.handle_webhook, db, payload, stripe_signature
    )