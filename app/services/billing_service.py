import logging
import uuid

import stripe
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import PRO_PLAN
from app.errors import AppError
from app.repositories import billing_repo, usage_repo

logger = logging.getLogger(__name__)


def create_checkout_session(db: Session, tenant_id: uuid.UUID) -> dict:
    """Ask Stripe for a subscription Checkout page for this tenant. Writes nothing."""
    if not (settings.stripe_api_key and settings.stripe_pro_price_id):
        raise AppError(503, "stripe_not_configured", "Stripe is not configured on this server.")

    if billing_repo.get_tenant(db, tenant_id) is None:
        raise AppError(404, "tenant_not_found", "No tenant with that X-Tenant-Id.")

    row = usage_repo.get_subscription_and_plan(db, tenant_id)
    if row is not None:
        subscription, plan = row
        if plan.name == PRO_PLAN and subscription.status == "active":
            raise AppError(409, "already_subscribed", "This tenant is already on the Pro plan.")

    tenant_ref = str(tenant_id)
    try:
        session = stripe.checkout.Session.create(
            api_key=settings.stripe_api_key,
            mode="subscription",
            line_items=[{"price": settings.stripe_pro_price_id, "quantity": 1}],
            client_reference_id=tenant_ref,
            metadata={"tenant_id": tenant_ref},
            subscription_data={"metadata": {"tenant_id": tenant_ref}},
            success_url=settings.checkout_success_url,
            cancel_url=settings.checkout_cancel_url,
        )
    except stripe.StripeError as exc:
        logger.warning("Stripe Checkout failed: %s (request %s)", type(exc).__name__, exc.request_id)
        raise AppError(502, "stripe_error", "Could not create a Checkout session with Stripe.") from exc

    return {"checkout_url": session.url, "session_id": session.id}