# Design: Usage Metering & Billing Engine

## Problem
A SaaS backend must answer three questions per customer (tenant): how much have
they used, what does it cost, and have they hit their plan limit? This service
meters usage, enforces plan quotas before an action runs, and keeps plans in
sync with Stripe test mode. It must prevent three bugs: double-counting a
retried request, letting a tenant exceed its quota, and trusting an unverified
or duplicated payment webhook.

## Data model
- plans(id, name UNIQUE, api_calls_limit, ai_tokens_limit)
- tenants(id uuid, name, created_at)
- subscriptions(id, tenant_id UNIQUE, plan_id, status, stripe_customer_id,
  stripe_subscription_id, updated_at)
- usage_events(id, tenant_id, usage_type, quantity > 0, idempotency_key,
  response_snapshot, created_at)

Idempotency guarantee: UNIQUE (tenant_id, idempotency_key, usage_type) on
usage_events. The database rejects a second insert for the same key, so
duplicates are impossible even under concurrent retries.

Index: (tenant_id, usage_type, created_at) for the monthly rollup.
Day 2 adds a processed_events table (Stripe event id) for webhook dedup.

## API surface
- POST /generate  (headers: X-Tenant-Id, Idempotency-Key)
- GET  /usage
- POST /checkout  (Day 2)
- POST /webhooks/stripe  (Day 2)

## Decisions
- Boundary rule: usage up to and including the limit is allowed. A request is
  rejected when used + requested > limit (used == limit - 1 with qty 1 passes;
  used == limit with qty 1 fails). No partial consumption: all or nothing.
- 429 means the plan's quota is exceeded (includes a Retry-After header, the
  seconds until the next UTC month); 402 means the subscription is not active
  (past_due or canceled), so payment or an upgrade is needed.
- Money stored as integer micro-units of USD (1 USD = 1,000,000), never floats.
- One /generate call records: one api_calls event (quantity 1) and one
  ai_tokens event (simulated output tokens), in one transaction. Both quotas
  are checked before either is inserted.
- Same Idempotency-Key replays the stored response with no new events.
- Billing month = calendar month in UTC.
- Reusing an Idempotency-Key with a different request body returns 422
  (the request fingerprint is stored inside response_snapshot).
- Check order inside one transaction: lock tenant -> replay existing key -> quota
  check -> insert. A retried request that was already accepted is replayed even
  if the quota is now exhausted.
- Demo-only "tiny" plan (5 calls, 100 tokens) and a past_due tenant are seeded
  to demonstrate the quota boundary and 402 quickly.
- Webhooks: the signature is verified against the raw request body before anything
  else (forged or missing -> 400). Each handled event id is claimed in
  processed_events (INSERT ... ON CONFLICT DO NOTHING) in the same transaction as
  the plan change, so a duplicate is acknowledged with 200 and ignored, and a
  failed handler rolls the claim back so Stripe's retry can succeed.
- Only checkout.session.completed links a tenant to a Stripe subscription and
  upgrades it to Pro. subscription.updated/deleted only change a subscription
  already linked by stripe_subscription_id, so a late event cannot resurrect Pro.
- subscription.deleted returns the tenant to the Free plan with status active
  (Free limits, re-subscribing possible). 402 applies to past_due and other
  non-active states.
- Known limitation: events are not ordered by timestamp.

## Layers
routes (app/api) -> services (app/services) -> repositories (app/repositories) -> Postgres

## Non-goal
No invoicing, proration, or overage billing. Tenants are identified by the
X-Tenant-Id header (no user authentication), which is a known limitation.