"""Compare our subscriptions with Stripe's view (read-only).

Usage: python -m scripts.reconcile
Exit codes: 0 = everything matches, 1 = mismatches found, 2 = Stripe unreachable or not configured.
Schedule it (Windows Task Scheduler or cron) and alert on a non-zero exit code.
"""
import logging
import sys

from app.config import settings
from app.db import SessionLocal
from app.services import reconcile_service

logger = logging.getLogger("reconcile")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if not settings.stripe_api_key:
        logger.error("STRIPE_API_KEY is not set")
        return 2

    with SessionLocal() as db:
        report = reconcile_service.reconcile(db)

    print(f"checked {report.checked} subscription(s)")
    for m in report.mismatches:
        print(
            f"MISMATCH tenant={m.tenant_id} sub={m.stripe_subscription_id} "
            f"db_status={m.db_status} stripe_status={m.stripe_status}"
        )
    for sub_id, err in report.errors:
        print(f"ERROR could not check sub={sub_id}: {err}")

    if report.errors:
        logger.error("FAILED: %d subscription(s) could not be checked", len(report.errors))
        return 2
    if report.mismatches:
        logger.error("MISMATCH: %d subscription(s) differ from Stripe", len(report.mismatches))
        return 1
    print("OK: all subscriptions match Stripe")
    return 0


if __name__ == "__main__":
    sys.exit(main())