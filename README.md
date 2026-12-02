# Usage Metering & Billing Engine

A small backend service that answers three questions for every SaaS customer (tenant):
how much have they used, what does it cost, and have they hit their plan limit?

- **Metering:** each billable request records usage events, exactly once, even under retries.
- **Quotas:** usage is checked against the plan before the action runs (`429` over quota, `402` for an inactive subscription).
- **Cost:** usage is priced in integer micro-USD, including cached-input and reasoning-token rules.
- **Stripe (test mode only):** Checkout creates a Pro subscription; signed, deduplicated webhooks keep the tenant's plan in sync.

Built for the FlyRank Backend capstone. Stack: Python, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL 16 (Docker), Stripe test mode.

## Architecture

```
Client
  |  POST /generate   (X-Tenant-Id, Idempotency-Key)
  v
app/api  ->  app/services  ->  app/repositories  ->  PostgreSQL
(HTTP)       (rules)           (SQL only)

POST /generate
  lock tenant row
    -> key already used?  yes -> replay stored response (no new events)
    -> quota check (used + requested > limit?)  yes -> 429 / 402, store nothing
    -> insert api_calls event + ai_tokens event, commit (one transaction)

GET /usage
  sum month events -> token breakdown -> price once -> { used, limit, cost }

POST /checkout  -> Stripe Checkout (test mode) -> customer pays with a test card
Stripe --signed webhook--> POST /webhooks/stripe
  verify signature on the raw body (forged -> 400)
    -> claim event id in processed_events (replay -> ignored)
    -> update tenant plan / status in the same transaction
```

Repositories never commit. The service owns the transaction, so the lock, the quota check and both inserts succeed or fail together.

## Plans and limits

| Plan | API calls / month | AI tokens / month | Notes |
|---|---|---|---|
| free | 1,000 | 100,000 | Default plan |
| pro | 50,000 | 5,000,000 | Reached through Stripe Checkout |
| tiny | 5 | 100 | Demo only: makes the quota boundary quick to show |

The billing month is the calendar month in UTC.

## Quota and error rules

- A request is allowed when `used + requested <= limit` and rejected when `used + requested > limit`. All or nothing, no partial consumption.
- `429 quota_exceeded`: the plan's monthly quota would be exceeded. Includes a `Retry-After` header (seconds until the next UTC month) and the limit, used and requested numbers.
- `402 subscription_inactive`: the subscription is not `active` (for example `past_due`).
- `402 no_subscription`: the tenant has no subscription.
- A retry of an already-accepted request is replayed, even if the quota is now full (`Idempotent-Replay: true` header).
- The same `Idempotency-Key` with a different body returns `422 idempotency_key_reused`.
- A deleted Stripe subscription returns the tenant to Free (status `active`), not `402`.

## Pricing rules

All money is integer micro-USD (1 USD = 1,000,000). Prices are simulated and pinned in `app/config.py`.

| Item | Price |
|---|---|
| API call | 2,000 micro-USD ($0.002) per call |
| Fresh input tokens | 1,000,000 per 1M tokens ($1.00) |
| Cached input tokens | 250,000 per 1M tokens ($0.25) |
| Output tokens | 4,000,000 per 1M tokens ($4.00) |
| Reasoning tokens | Billed at the output rate |

- Cached tokens are a subset of input: `fresh = input - cached`. A request with `cached > input` is rejected with 422.
- The token quota counts total tokens (input + output + reasoning). Cached tokens are not added again.
- The month's token counts are summed per category first, then priced once:
  `token_cost = (fresh*1_000_000 + cached*250_000 + (output+reasoning)*4_000_000 + 500_000) // 1_000_000`
  (one integer division, rounding half up, once). `api_cost = calls * 2_000`.
- Worked example: input 10,000 (4,000 cached), output 2,000, reasoning 1,000 costs 19,000 micro-USD.

## API

| Method and path | Purpose |
|---|---|
| `POST /generate` | Dummy billable endpoint. Headers: `X-Tenant-Id`, `Idempotency-Key`. Body: `prompt`, `simulated_output_tokens`, optional `input_tokens`, `cached_input_tokens`, `reasoning_tokens` (default 0). |
| `GET /usage` | Month usage and limit per type, token breakdown, cost in micro-USD, plan, status, period. Header: `X-Tenant-Id`. |
| `POST /checkout` | Creates a Stripe Checkout session for the Pro plan. Writes nothing; only the webhook changes a plan. Header: `X-Tenant-Id`. |
| `POST /webhooks/stripe` | Receives signed Stripe events (`checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`). |
| `GET /health` | Runs `SELECT 1` against the database. |

Interactive docs are at `http://localhost:8000/docs` while the server runs.

## Setup

Requirements: Python 3, Docker (Docker Desktop on Windows), the Stripe CLI, and a free Stripe account in **test mode** (no card, no real money).

All commands are PowerShell (Windows). On macOS or Linux, use `source .venv/bin/activate` instead of the activate line and `cp` instead of `Copy-Item`.

```powershell
git clone https://github.com/MochitoMacchiato/flyrank-capstone-metering-billing.git
cd flyrank-capstone-metering-billing
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` (it is git-ignored). `DATABASE_URL` and the Postgres values work as-is for local use. For Stripe, fill in:

- `STRIPE_API_KEY`: a `sk_test_...` key from your Stripe **test mode** dashboard.
- `STRIPE_PRO_PRICE_ID`: the `price_...` id of a recurring test-mode price (create a product with a recurring price in the test dashboard).
- `STRIPE_WEBHOOK_SECRET`: the `whsec_...` value printed by `stripe listen` (below).

The key and the price must belong to the same Stripe account.

Start the database, create the schema, and load demo data:

```powershell
docker compose up -d
alembic upgrade head
python -m scripts.seed
```

Run the server (terminal 1):

```powershell
uvicorn app.main:app --reload
```

Forward Stripe webhooks to it (terminal 2). Copy the `whsec_...` it prints into `.env`, then restart uvicorn:

```powershell
stripe login
stripe listen --forward-to localhost:8000/webhooks/stripe
```

Check it is up:

```powershell
curl.exe -s http://localhost:8000/health
```

Postgres listens on host port 5433 (set by `POSTGRES_PORT`) to avoid clashing with a local Postgres.

### Seeded demo tenants

| Tenant | ID | Plan | Status |
|---|---|---|---|
| Demo Free | `00000000-0000-0000-0000-000000000001` | free | active |
| Demo Pro | `00000000-0000-0000-0000-000000000002` | pro | active |
| Demo Tiny | `00000000-0000-0000-0000-000000000003` | tiny (5 calls / 100 tokens) | active |
| Demo Past-Due | `00000000-0000-0000-0000-000000000004` | free | past_due (returns 402) |

## Try it

Save a request body, then send it twice with the same key. The second response carries `Idempotent-Replay: true` and no new usage is recorded:

```powershell
@'
{"prompt":"hello","simulated_output_tokens":2500}
'@ | Set-Content -Path body.json -Encoding ascii
curl.exe -i -X POST http://localhost:8000/generate -H "Content-Type: application/json" -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001" -H "Idempotency-Key: demo-001" --data "@body.json"
curl.exe -s http://localhost:8000/usage -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001"
```

To see a quota boundary, send 6 requests to the tiny tenant with different keys: the sixth returns 429.

To upgrade a tenant, `POST /checkout` returns a `checkout_url`. Open it, pay with the Stripe test card `4242 4242 4242 4242` (any future expiry, any CVC), and the webhook flips the tenant to Pro.

```powershell
curl.exe -s -X POST http://localhost:8000/checkout -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000003"
```

## Tests

`pytest` runs the suite. It needs the Docker database running and a `.env` (it creates and migrates a separate `metering_test` database, so demo data is never touched). Pricing tests need no database.

```powershell
pytest -v
```

Covered: pricing totals and rounding, idempotent metering (including six concurrent requests with one key), quota boundaries and 429/402 responses, input validation, webhook signature checks and duplicate/out-of-order events, and the cost rollup in `GET /usage`.

## Reconciliation job

`scripts/reconcile.py` compares each subscription linked to Stripe with Stripe's current status. It only reads and reports, so it can catch a missed webhook but does not repair it. Transient Stripe errors are retried with exponential backoff (3 attempts); a final failure logs an `ERROR` and exits with code 2, which is the alert for whatever scheduler runs it.

```powershell
python -m scripts.reconcile
```

Exit codes: `0` all match, `1` mismatches found, `2` Stripe unreachable or not configured. It is a script to run on demand or from Task Scheduler/cron, not a running worker, and nothing schedules it in this repo.

## Evidence

`EVIDENCE.md` holds one pasted proof per requirement: idempotency, quota boundary, 402/429, Checkout and webhook sync, forged and replayed webhooks, and cost totals. `BUILDLOG.md` records where AI helped and where it was wrong. `docs/design.md` is the design document.

`scripts/replay_event.py` re-sends a real Stripe event, signed locally with the webhook secret, to prove duplicate events are ignored:

```powershell
python -m scripts.replay_event evt_<id> --times 2
```

## Limitations

- Tenants are identified by the `X-Tenant-Id` header. There is no user authentication.
- Webhook events are not ordered by timestamp. Ignored events are still marked processed, so a `customer.subscription.updated` that arrives before `checkout.session.completed` is dropped.
- The webhook replay proof is signed locally with my webhook secret (`scripts/replay_event.py`). The Stripe CLI cannot re-deliver an event to a listener, so this is a local replay, not a Stripe retry.
- `processed_events` is never cleaned up.
- `GET /usage` runs separate sum queries without a shared snapshot, so a request landing between them can be reflected in one number and not another.
- Token prices are simulated and pinned in code. Changing them is a code change.
- The Checkout success and cancel URLs point at `/health`, not a real front end.
- The `tiny` plan and the `past_due` tenant exist only to demonstrate the quota boundary and the 402 response.
- Stripe test mode only. Live mode is never used.
- Validation errors from FastAPI use its default 422 shape, while application errors use `{"error", "message"}`.
- No invoicing, proration or overage billing (explicit non-goals).
- Webhook tests sign events with a made-up test secret and hand-built payloads. They do not use real Stripe-generated events (that is what the Probe 3 evidence shows).
- Not covered by automated tests: the claim rollback when a webhook handler raises, and the real Stripe Checkout flow.
- The reconciliation job is a script, not a managed background worker: nothing in this repo schedules it, and the "alert" is an ERROR log line plus a non-zero exit code (no email or chat notification).
- The reconciliation job reports mismatches but does not fix them.