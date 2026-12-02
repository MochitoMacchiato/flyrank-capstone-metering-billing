# Design: Usage Metering & Billing Engine

## Problem
A SaaS backend must answer three questions per customer (tenant): how much have
they used, what does it cost, and have they hit their plan limit? This service
meters usage, enforces plan quotas before an action runs, prices usage, and keeps
plans in sync with Stripe test mode. It must prevent three bugs: double-counting a
retried request, letting a tenant exceed its quota, and trusting an unverified
or duplicated payment webhook.

## Data model
- plans(id, name UNIQUE, api_calls_limit, ai_tokens_limit)
- tenants(id uuid, name, created_at)
- subscriptions(id, tenant_id UNIQUE, plan_id, status, stripe_customer_id,
  stripe_subscription_id, updated_at)
- usage_events(id, tenant_id, usage_type, quantity > 0, idempotency_key,
  response_snapshot, created_at)
- processed_events(id = Stripe event id, event_type, processed_at)

Idempotency guarantee: UNIQUE (tenant_id, idempotency_key, usage_type) on
usage_events. The database rejects a second insert for the same key, so
duplicates are impossible even under concurrent retries.

Webhook dedup guarantee: processed_events.id is the primary key, so a Stripe
event id can be claimed only once.

Index: (tenant_id, usage_type, created_at) for the monthly rollup.

Token breakdown (cost step): usage_events gets four integer columns,
NOT NULL DEFAULT 0: input_tokens, cached_input_tokens, output_tokens,
reasoning_tokens. For an ai_tokens event, quantity is the total
(input + output + reasoning); cached tokens are a subset of input, so they are
not added again. CHECK (cached_input_tokens <= input_tokens). Existing
ai_tokens rows are backfilled with output_tokens = quantity.

## API surface
- POST /generate  (headers: X-Tenant-Id, Idempotency-Key; body: prompt,
  simulated_output_tokens, and optional input_tokens, cached_input_tokens,
  reasoning_tokens, all default 0)
- GET  /usage     (used and limit per usage type, month token breakdown, cost in 
  micro-USD, plan, status, period)
- POST /checkout
- POST /webhooks/stripe

## Decisions
- Boundary rule: usage up to and including the limit is allowed. A request is
  rejected when used + requested > limit (used == limit - 1 with qty 1 passes;
  used == limit with qty 1 fails). No partial consumption: all or nothing.
- 429 means the plan's quota is exceeded (includes a Retry-After header, the
  seconds until the next UTC month). 402 means the subscription is not active
  (past_due or another non-active Stripe status), so payment is needed.
  A deleted subscription is not 402: it returns the tenant to Free (below).
- Money is stored and computed as integer micro-units of USD
  (1 USD = 1,000,000), never floats.
- One /generate call records: one api_calls event (quantity 1) and one
  ai_tokens event (total tokens), in one transaction. Both quotas are checked
  before either is inserted. The token quota counts total tokens.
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
  (Free limits, re-subscribing possible).
- A reconciliation script (scripts/reconcile.py) compares each linked subscription's status
  with Stripe's. It is read-only and reports only. Transient Stripe errors are retried with
  exponential backoff (3 attempts); on final failure it logs an ERROR and exits non-zero (2)
  as the alert. Mismatches exit 1. It runs on demand or from an external scheduler, not inside
  the API process.

## Pricing rules (simulated prices, pinned in config)
All prices are integer micro-USD. Token prices are per 1,000,000 tokens.
- API call: 2,000 micro-USD per call ($0.002)
- Fresh input: 1,000,000 per 1M tokens ($1.00)
- Cached input: 250,000 per 1M tokens ($0.25, cheaper than fresh)
- Output: 4,000,000 per 1M tokens ($4.00)
- Reasoning: billed at the output rate, not a separate free category

Rules:
- Cached tokens are a subset of input: fresh = input - cached. Requests with
  cached > input are rejected (422).
- The rollup sums token counts per category over the month first, then prices
  the totals, so there is no per-event rounding drift.
- token_cost = (fresh*1_000_000 + cached*250_000 + (output+reasoning)*4_000_000
  + 500_000) // 1_000_000. This is one integer division, rounding half up, once.
- api_cost = calls * 2_000 (exact). total_cost = token_cost + api_cost.

Worked example: input 10,000 (of which cached 4,000), output 2,000, reasoning 1,000.
fresh = 6,000. Numerator = 6,000*1,000,000 + 4,000*250,000 + 3,000*4,000,000
= 19,000,000,000, so token_cost = 19,000 micro-USD ($0.019).

## Layers
routes (app/api) -> services (app/services) -> repositories (app/repositories) -> Postgres

## Known limitations
- Tenants are identified by the X-Tenant-Id header (no user authentication).
- Webhook events are not ordered by timestamp. Ignored events are still marked
  processed, so a subscription.updated that arrives before checkout.session.completed
  is dropped.
- processed_events is never cleaned up.
- GET /usage runs separate sum queries without a shared snapshot.

## Non-goal
No invoicing, proration, or overage billing.