import json
import logging
import uuid

import stripe
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import FREE_PLAN, PRO_PLAN
from app.errors import AppError
from app.repositories import billing_repo

logger = logging.getLogger(__name__)

PAID_STATES = {"paid", "no_payment_required"}
_STATUS_MAP = {"trialing": "active"}  # everything else is stored as Stripe sends it


def _verify(payload: bytes, signature: str | None) -> dict:
    """Check the signature over the exact bytes received, then return the event as a plain dict."""
    if not settings.stripe_webhook_secret:
        raise AppError(503, "stripe_not_configured", "Webhook secret is not configured on this server.")
    if not signature:
        raise AppError(400, "missing_signature", "The Stripe-Signature header is required.")
    try:
        stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except ValueError as exc:
        raise AppError(400, "invalid_payload", "Webhook body is not valid JSON.") from exc
    except stripe.SignatureVerificationError as exc:
        logger.warning("Rejected webhook: signature verification failed")
        raise AppError(400, "invalid_signature", "Webhook signature verification failed.") from exc
    return json.loads(payload)


def _parse_uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


def _map_status(stripe_status: str | None) -> str:
    return _STATUS_MAP.get(stripe_status, stripe_status or "unknown")[:20]


def _handle_checkout_completed(db: Session, session: dict) -> str:
    if session.get("mode") != "subscription" or session.get("payment_status") not in PAID_STATES:
        return "ignored"

    raw_tenant = session.get("client_reference_id") or (session.get("metadata") or {}).get("tenant_id")
    tenant_id = _parse_uuid(raw_tenant)
    if tenant_id is None or billing_repo.get_tenant(db, tenant_id) is None:
        logger.warning("checkout.session.completed has no known tenant (session %s)", session.get("id"))
        return "ignored"

    pro = billing_repo.get_plan_by_name(db, PRO_PLAN)
    if pro is None:
        raise RuntimeError("Pro plan is missing. Run the seed script.")

    fields = {
        "plan_id": pro.id,
        "status": "active",
        "stripe_customer_id": session.get("customer"),
        "stripe_subscription_id": session.get("subscription"),
    }
    subscription = billing_repo.get_subscription_by_tenant(db, tenant_id)
    if subscription is None:
        billing_repo.create_subscription(db, tenant_id, **fields)
    else:
        billing_repo.update_subscription(db, subscription, **fields)
    return "processed"


def _handle_subscription_updated(db: Session, stripe_sub: dict) -> str:
    subscription = billing_repo.get_subscription_by_stripe_id(db, stripe_sub.get("id"))
    if subscription is None:
        return "ignored"  # not linked yet, or already deleted: completed is the only linker
    billing_repo.update_subscription(db, subscription, status=_map_status(stripe_sub.get("status")))
    return "processed"


def _handle_subscription_deleted(db: Session, stripe_sub: dict) -> str:
    subscription = billing_repo.get_subscription_by_stripe_id(db, stripe_sub.get("id"))
    if subscription is None:
        return "ignored"
    free = billing_repo.get_plan_by_name(db, FREE_PLAN)
    if free is None:
        raise RuntimeError("Free plan is missing. Run the seed script.")
    billing_repo.update_subscription(
        db, subscription, plan_id=free.id, status="active", stripe_subscription_id=None
    )
    return "processed"


_HANDLERS = {
    "checkout.session.completed": _handle_checkout_completed,
    "customer.subscription.updated": _handle_subscription_updated,
    "customer.subscription.deleted": _handle_subscription_deleted,
}


def handle_webhook(db: Session, payload: bytes, signature: str | None) -> dict:
    event = _verify(payload, signature)
    event_id, event_type = event["id"], event["type"]

    handler = _HANDLERS.get(event_type)
    if handler is None:
        logger.info("Ignoring unhandled event type %s (%s)", event_type, event_id)
        return {"status": "ignored"}

    if not billing_repo.claim_event(db, event_id, event_type):
        db.rollback()
        logger.info("Duplicate event %s ignored", event_id)
        return {"status": "duplicate"}

    try:
        outcome = handler(db, event["data"]["object"])
        db.commit()
    except Exception:
        db.rollback()  # un-claims the event so Stripe's retry can process it
        raise
    logger.info("Event %s (%s): %s", event_id, event_type, outcome)
    return {"status": outcome}