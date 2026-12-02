import stripe
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Subscription
from app.services.reconcile_service import fetch_with_retry, reconcile
from tests.helpers import TENANT_FREE, TENANT_PRO


def link(tenant, sub_id, status="active"):
    with SessionLocal() as db:
        sub = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant))
        sub.stripe_subscription_id = sub_id
        sub.status = status
        db.commit()


def db_row(tenant):
    with SessionLocal() as db:
        sub = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant))
        return sub.plan_id, sub.status, sub.stripe_subscription_id


def run_reconcile(**kwargs):
    with SessionLocal() as db:      # always close the session, or TRUNCATE in the next test hangs
        return reconcile(db, **kwargs)


# --- retry behaviour (no database) ---

def test_retry_recovers_after_transient_failures():
    calls, sleeps = [], []

    def flaky(sub_id):
        calls.append(sub_id)
        if len(calls) < 3:
            raise stripe.APIConnectionError("network down")
        return "active"

    assert fetch_with_retry(flaky, "sub_1", attempts=3, base_delay=1.0, sleep=sleeps.append) == "active"
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]          # exponential backoff


def test_retry_gives_up_after_the_last_attempt():
    calls = []

    def always_down(sub_id):
        calls.append(sub_id)
        raise stripe.APIConnectionError("network down")

    try:
        fetch_with_retry(always_down, "sub_1", attempts=3, sleep=lambda s: None)
        raise AssertionError("expected an error")
    except stripe.APIConnectionError:
        pass
    assert len(calls) == 3


def test_non_retryable_error_is_not_retried():
    calls = []

    def bad_key(sub_id):
        calls.append(sub_id)
        raise stripe.AuthenticationError("bad key")

    try:
        fetch_with_retry(bad_key, "sub_1", attempts=3, sleep=lambda s: None)
        raise AssertionError("expected an error")
    except stripe.AuthenticationError:
        pass
    assert len(calls) == 1


# --- comparison (real test database) ---

def test_in_sync_subscription_has_no_mismatch(clean_db):
    link(TENANT_FREE, "sub_ok")
    report = run_reconcile(fetch=lambda sid: "active")
    assert report.checked == 1 and report.mismatches == [] and report.errors == []


def test_missed_cancellation_is_reported(clean_db):
    link(TENANT_FREE, "sub_gone")           
    report = run_reconcile(fetch=lambda sid: "canceled")
    assert len(report.mismatches) == 1
    m = report.mismatches[0]
    assert (m.stripe_subscription_id, m.db_status, m.stripe_status) == ("sub_gone", "active", "canceled")


def test_subscription_missing_at_stripe_is_reported(clean_db):
    link(TENANT_FREE, "sub_ghost")
    report = run_reconcile(fetch=lambda sid: "missing")
    assert [m.stripe_status for m in report.mismatches] == ["missing"]


def test_unreachable_stripe_is_an_error_not_a_mismatch(clean_db):
    link(TENANT_FREE, "sub_x")

    def down(sid):
        raise stripe.APIConnectionError("network down")

    report = run_reconcile(fetch=down, attempts=2, sleep=lambda s: None)
    assert report.mismatches == []
    assert report.errors == [("sub_x", "APIConnectionError")]


def test_one_failure_does_not_stop_the_other_checks(clean_db):
    link(TENANT_FREE, "sub_bad")
    link(TENANT_PRO, "sub_good")

    def fetch(sid):
        if sid == "sub_bad":
            raise stripe.AuthenticationError("bad key")
        return "active"

    report = run_reconcile(fetch=fetch, sleep=lambda s: None)
    assert report.checked == 2
    assert [e[0] for e in report.errors] == ["sub_bad"]


def test_reconcile_never_changes_the_database(clean_db):
    link(TENANT_FREE, "sub_gone")
    before = db_row(TENANT_FREE)
    run_reconcile(fetch=lambda sid: "canceled")
    assert db_row(TENANT_FREE) == before