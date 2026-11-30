import hashlib
import json
import uuid

from sqlalchemy.orm import Session

from app.errors import AppError
from app.repositories import usage_repo
from app.schemas import GenerateRequest

API_CALLS = "api_calls"
AI_TOKENS = "ai_tokens"


def _fingerprint(payload: GenerateRequest) -> str:
    raw = json.dumps(payload.model_dump(), sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def _replay(event, fingerprint: str) -> dict:
    snapshot = event.response_snapshot
    if snapshot["request_hash"] != fingerprint:
        raise AppError(
            422,
            "idempotency_key_reused",
            "This Idempotency-Key was already used with a different request body.",
        )
    return snapshot["response"]


def record_generate(
    db: Session, tenant_id: uuid.UUID, key: str, payload: GenerateRequest
) -> tuple[dict, bool]:
    """Meter one /generate call. Returns (response, was_replayed)."""
    fingerprint = _fingerprint(payload)

    tenant = usage_repo.get_tenant_for_update(db, tenant_id)
    if tenant is None:
        raise AppError(404, "tenant_not_found", "No tenant with that X-Tenant-Id.")

    existing = usage_repo.get_event(db, tenant_id, key, API_CALLS)
    if existing is not None:
        db.rollback()  # nothing to save; release the tenant lock now
        return _replay(existing, fingerprint), True

    # ---- STEP 4: quota check goes here (before anything is inserted) ----

    tokens = payload.simulated_output_tokens
    response = {
        "tenant_id": str(tenant_id),
        "idempotency_key": key,
        "output": f"Simulated response to: {payload.prompt[:50]}",
        "usage": {"api_calls": 1, "ai_tokens": tokens},
    }
    snapshot = {"request_hash": fingerprint, "response": response}

    inserted = usage_repo.insert_event(db, tenant_id, API_CALLS, 1, key, snapshot)
    if inserted is None:  # backstop: someone else's event with this key already exists
        db.rollback()
        existing = usage_repo.get_event(db, tenant_id, key, API_CALLS)
        return _replay(existing, fingerprint), True

    usage_repo.insert_event(db, tenant_id, AI_TOKENS, tokens, key)
    db.commit()
    return response, False