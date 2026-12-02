import logging
import time
from dataclasses import dataclass, field
from typing import Callable

import stripe
from sqlalchemy.orm import Session

from app.config import settings
from app.repositories import billing_repo
from app.services.webhook_service import _map_status  # same mapping the webhook uses

logger = logging.getLogger(__name__)

# Worth retrying: network trouble, rate limits, Stripe-side 5xx.
RETRYABLE = (stripe.APIConnectionError, stripe.RateLimitError, stripe.APIError)


@dataclass
class Mismatch:
    tenant_id: str
    stripe_subscription_id: str
    db_status: str
    stripe_status: str


@dataclass
class Report:
    checked: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)  # (subscription id, error type)


def stripe_status(subscription_id: str) -> str:
    """Ask Stripe for one subscription's status. 'missing' if Stripe has no such id."""
    try:
        return stripe.Subscription.retrieve(subscription_id, api_key=settings.stripe_api_key).status
    except stripe.InvalidRequestError as exc:
        if exc.code == "resource_missing":
            return "missing"
        raise


def fetch_with_retry(
    fetch: Callable[[str], str],
    subscription_id: str,
    attempts: int = 3,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Call fetch, retrying only transient errors with exponential backoff (1s, 2s, ...)."""
    for attempt in range(1, attempts + 1):
        try:
            return fetch(subscription_id)
        except RETRYABLE as exc:
            if attempt == attempts:
                raise
            delay = base_delay * 2 ** (attempt - 1)
            logger.warning(
                "Stripe lookup for %s failed (%s), attempt %d/%d, retrying in %.0fs",
                subscription_id, type(exc).__name__, attempt, attempts, delay,
            )
            sleep(delay)


def reconcile(
    db: Session,
    fetch: Callable[[str], str] = stripe_status,
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Report:
    """Compare our linked subscriptions with Stripe's view. Read-only: reports, never fixes."""
    report = Report()
    for sub in billing_repo.list_linked_subscriptions(db):
        report.checked += 1
        try:
            raw = fetch_with_retry(fetch, sub.stripe_subscription_id, attempts, base_delay, sleep)
        except stripe.StripeError as exc:
            logger.error(
                "Could not check %s after retries: %s", sub.stripe_subscription_id, type(exc).__name__
            )
            report.errors.append((sub.stripe_subscription_id, type(exc).__name__))
            continue
        if _map_status(raw) != sub.status:
            report.mismatches.append(
                Mismatch(str(sub.tenant_id), sub.stripe_subscription_id, sub.status, raw)
            )
    return report