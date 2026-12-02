# EVIDENCE

One proof per requirement in Section 6 of the capstone brief.
Environment: FastAPI + Postgres 16 (Docker), local. Tenant IDs are the fixed
seed IDs in `scripts/seed.py` (…0001 free, …0002 pro, …0003 tiny: 5 calls /
100 tokens, …0004 past_due).

| # | Requirement | Status | Proof |
|---|---|---|---|
| 1 | One usage event under retries (Probe 1) | Done | Section 1 |
| 2 | Over-limit requests rejected (Probe 2) | Done | Section 2 |
| 3 | 429 / 402 with a clear message | Done | Sections 2 and 3 |
| 4 | Monthly usage rolls up into cost | Done | Section 7 |
| 5 | AI token pricing rules (Probe 5) | Done | Section 7 |
| 6 | Pricing constants pinned in config | Done | Section 7 |
| 7 | Stripe Checkout end to end (Probe 3) | Done | Section 5 |
| 8 | Webhook signature + dedup (Probe 4) | Done | Section 6 |
| 9 | Data model, migrations, tenant isolation | Done | Sections 4 and 6 |
| 10 | README + diagram + required files | Done | Section 8 |

## 1. Metering is idempotent (Probe 1)

Same request, same `Idempotency-Key: probe1-001`, sent twice.

First request:
```
curl.exe -i -X POST http://localhost:8000/generate -H "Content-Type: application/json" -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001" -H "Idempotency-Key: probe1-001" --data "@body.json"

Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 05:29:14 GMT
server: uvicorn
content-length: 164
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","idempotency_key":"probe1-001","output":"Simulated response to: hello","usage":{"api_calls":1,"ai_tokens":2500}}
```

Second request (identical command):
```
Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 05:29:17 GMT
server: uvicorn
content-length: 164
content-type: application/json
idempotent-replay: true

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","idempotency_key":"probe1-001","output":"Simulated response to: hello","usage":{"api_calls":1,"ai_tokens":2500}}
```

Database after both requests:
```
 usage_type | quantity | idempotency_key 
------------+----------+-----------------
 ai_tokens  |     2500 | probe1-001
 api_calls  |        1 | probe1-001
(2 rows)
```

Shows: the second response body is identical to the first, and only one
`api_calls` and one `ai_tokens` event exist. The unique constraint
`uq_usage_idempotency` makes duplicates impossible.

## 2. Quota boundary (Probe 2)

Documented rule: a request is allowed when `used + requested <= limit` and
rejected when `used + requested > limit`. Tiny plan: 5 calls, 100 tokens/month.

Six requests of 20 tokens:
```
request 1 -> 200
request 2 -> 200
request 3 -> 200
request 4 -> 200
request 5 -> 200
request 6 -> 429
```

The request after the boundary:
```
HTTP/1.1 429 Too Many Requests
date: Tue, 01 Dec 2026 05:35:08 GMT
server: uvicorn
retry-after: 2658290
content-length: 190
content-type: application/json

{"error":"quota_exceeded","message":"Monthly api_calls quota exceeded: limit 5, used 5, requested 1.","usage_type":"api_calls","limit":5,"used":5,"requested":1,"retry_after_seconds":2658290}
```

A retry of an already-accepted request after the quota is full is replayed, not rejected:
```
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 05:35:45 GMT
server: uvicorn
content-length: 155
content-type: application/json
idempotent-replay: true

{"tenant_id":"00000000-0000-0000-0000-000000000003","idempotency_key":"tiny-3","output":"Simulated response to: hi","usage":{"api_calls":1,"ai_tokens":20}}
```

Stored usage afterwards (the rejected request stored nothing):
```
 usage_type | count | sum 
------------+-------+-----
 ai_tokens  |     5 | 100
 api_calls  |     5 |   5
(2 rows)
```

## 3. 402 for an inactive subscription

Tenant with a `past_due` subscription:
```
Header:
HTTP/1.1 402 Payment Required
date: Tue, 01 Dec 2026 05:36:51 GMT
server: uvicorn
content-length: 130
content-type: application/json

Body:
{"error":"subscription_inactive","message":"Subscription is past_due. Update payment or upgrade to continue.","status":"past_due"}
```

## 4. Persistence and tenant isolation

Another tenant is unaffected while the tiny tenant is at its limit:
```
Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 05:37:22 GMT
server: uvicorn
content-length: 156
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","idempotency_key":"iso-001","output":"Simulated response to: hi","usage":{"api_calls":1,"ai_tokens":20}}
```

Schema from migrations, with the idempotency constraint, the positive-quantity
check and the rollup index:
```
                                          Table "public.usage_events"
      Column       |           Type           | Collation | Nullable |                 Default                  
-------------------+--------------------------+-----------+----------+------------------------------------------
 id                | bigint                   |           | not null | nextval('usage_events_id_seq'::regclass)
 tenant_id         | uuid                     |           | not null | 
 usage_type        | character varying(20)    |           | not null | 
 quantity          | bigint                   |           | not null | 
 idempotency_key   | character varying(255)   |           | not null | 
 response_snapshot | jsonb                    |           |          | 
 created_at        | timestamp with time zone |           | not null | now()
Indexes:
    "usage_events_pkey" PRIMARY KEY, btree (id)
    "ix_usage_rollup" btree (tenant_id, usage_type, created_at)
    "uq_usage_idempotency" UNIQUE CONSTRAINT, btree (tenant_id, idempotency_key, usage_type)
Check constraints:
    "ck_usage_quantity_positive" CHECK (quantity > 0)
Foreign-key constraints:
    "usage_events_tenant_id_fkey" FOREIGN KEY (tenant_id) REFERENCES tenants(id)
```

## 5. Stripe Checkout flips Free -> Pro (Probe 3)

Environment: Stripe test mode (sandbox), `stripe listen` forwarding to
`localhost:8000/webhooks/stripe`. Test card `4242 4242 4242 4242`.
Tenant under test: `00000000-0000-0000-0000-000000000001` (Free).

Before: the tenant is on Free.
```
curl.exe -s -i http://localhost:8000/usage -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001"

Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 12:36:11 GMT
server: uvicorn
content-length: 245
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","plan":"free","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":3,"limit":1000},"ai_tokens":{"used":5020,"limit":100000}}}
```

Checkout session created:
```
curl.exe -s -X POST http://localhost:8000/checkout -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001"

{"checkout_url":"https://checkout.stripe.com/g/pay/cs_test...","session_id":"cs_test_a0B0vhokCasBLlQaSaFoI77LZuWPPIgdYNJBlbTVuVSPHQM0k7bTidK4Mb"}
```

Paid on the Stripe-hosted page with the test card; the browser landed on the
success URL. The redirect is not the source of truth, the webhook is.

Webhook delivery (`stripe listen` terminal):
```
2026-12-01 20:54:25   --> checkout.session.completed [evt_1UhqZhQbkMQBVsnA8dKszRsh]
2026-12-01 20:54:25  <--  [200] POST http://localhost:8000/webhooks/stripe [evt_1UhqZhQbkMQBVsnA8dKszRsh]
```

App log (uvicorn terminal):
```
INFO app.services.webhook_service: Event evt_1UhqZhQbkMQBVsnA8dKszRsh (checkout.session.completed): processed
INFO:     127.0.0.1:63256 - "POST /webhooks/stripe HTTP/1.1" 200 OK
INFO:     127.0.0.1:50581 - "GET /health?checkout=success HTTP/1.1" 200 OK
```

After: `GET /usage` shows the new plan and limits.
```
curl.exe -s -i http://localhost:8000/usage -H "X-Tenant-Id: 00000000-0000-0000-0000-000000000001"

Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 12:56:21 GMT
server: uvicorn
content-length: 246
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","plan":"pro","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":3,"limit":50000},"ai_tokens":{"used":5020,"limit":5000000}}}
```

Database state:
```
              tenant_id               | plan |  status  |    stripe_subscription_id    
--------------------------------------+------+----------+------------------------------
 00000000-0000-0000-0000-000000000001 | pro  | active   | sub_1UhqZfQbkMQBVsnAB0kxWwou
 00000000-0000-0000-0000-000000000002 | pro  | active   | 
 00000000-0000-0000-0000-000000000003 | tiny | active   | 
 00000000-0000-0000-0000-000000000004 | free | past_due | 
(4 rows)
```

Shows: the tenant moved from Free to Pro only after a signed webhook was
verified and processed, and `/usage` reports the Pro limits from the database.

## 6. Forged webhook rejected, real event processed once (Probe 4)

Forged signature:
```
curl.exe -s -i -X POST http://localhost:8000/webhooks/stripe -H "Content-Type: application/json" -H "Stripe-Signature: t=1,v1=forged" --data "{}"

Header:
HTTP/1.1 400 Bad Request
date: Tue, 01 Dec 2026 12:38:08 GMT
server: uvicorn
content-length: 80
content-type: application/json

Body:
{"error":"invalid_signature","message":"Webhook signature verification failed."}
```

Missing signature:
```
curl.exe -s -i -X POST http://localhost:8000/webhooks/stripe -H "Content-Type: application/json" --data "{}"

Header:
HTTP/1.1 400 Bad Request
date: Tue, 01 Dec 2026 12:38:37 GMT
server: uvicorn
content-length: 82
content-type: application/json

Body:
{"error":"missing_signature","message":"The Stripe-Signature header is required."}
```

Nothing changed: `processed_events` row count before and after these two requests.
```
Before:
 count 
-------
     0
(1 row)

After:
 count 
-------
     0
(1 row)
```

Triggered fixture events (not linked to any of my tenants) do not change any plan:
```
stripe trigger checkout.session.completed
stripe trigger customer.subscription.updated

2026-12-01 20:46:34   --> checkout.session.completed [evt_1UhqS5QbkMQBVsnACsPBGubY]
2026-12-01 20:46:34  <--  [200] POST http://localhost:8000/webhooks/stripe [evt_1UhqS5QbkMQBVsnACsPBGubY]
2026-12-01 20:47:16   --> customer.subscription.updated [evt_1UhqSmQbkMQBVsnAv8dokGWX]
2026-12-01 20:47:16  <--  [200] POST http://localhost:8000/webhooks/stripe [evt_1UhqSmQbkMQBVsnAv8dokGWX]
```

Subscriptions afterwards: tenant 1 is still free with no Stripe subscription id.
(Tenant 2 is Pro because the seed script creates it that way.)
```
SELECT s.tenant_id, p.name AS plan, s.status, s.stripe_subscription_id FROM subscriptions s JOIN plans p ON p.id = s.plan_id ORDER BY s.tenant_id;

              tenant_id               | plan |  status  | stripe_subscription_id 
--------------------------------------+------+----------+------------------------
 00000000-0000-0000-0000-000000000001 | free | active   | 
 00000000-0000-0000-0000-000000000002 | pro  | active   | 
 00000000-0000-0000-0000-000000000003 | tiny | active   | 
 00000000-0000-0000-0000-000000000004 | free | past_due | 
(4 rows)
```

A real event, delivered a second and third time. The event was fetched from
Stripe and re-signed locally with my webhook secret by `scripts/replay_event.py`
(the Stripe CLI cannot re-deliver to a listener, so this is a local replay, not
a Stripe retry). First delivery was the real `stripe listen` forward in Section 5.
```
python -m scripts.replay_event evt_<id> --times 2

send 1: HTTP 200 {"status":"duplicate"}
send 2: HTTP 200 {"status":"duplicate"}
```

App log:
```
INFO app.services.webhook_service: Duplicate event evt_1UhqZhQbkMQBVsnA8dKszRsh ignored
INFO:     127.0.0.1:51429 - "POST /webhooks/stripe HTTP/1.1" 200 OK
INFO app.services.webhook_service: Duplicate event evt_1UhqZhQbkMQBVsnA8dKszRsh ignored
INFO:     127.0.0.1:51431 - "POST /webhooks/stripe HTTP/1.1" 200 OK
```

Exactly one row for that event id, and the plan did not change:
```
 count 
-------
     1
(1 row)

Header:
HTTP/1.1 200 OK
date: Tue, 01 Dec 2026 13:03:59 GMT
server: uvicorn
content-length: 246
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000001","plan":"pro","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":3,"limit":50000},"ai_tokens":{"used":5020,"limit":5000000}}}
```

Shows: signatures are verified against the raw body before anything else, a
forged or unsigned request stores nothing, and the primary key on
`processed_events.id` makes a replayed event a no-op.

## 7. Cost rollup and token pricing (Probe 5)

Pinned prices (`app/config.py`, integer micro-USD, token prices per 1M tokens):
```
  app\config.py:22:class Pricing:
  app\config.py:23:    """Simulated prices, pinned in code (not env) so they cannot drift per machine.
  app\config.py:24:    All integer micro-USD (1 USD = 1_000_000). Token prices are per 1M tokens."""
  app\config.py:25:
  app\config.py:26:    api_call: int = 2_000                 # $0.002 per call
  app\config.py:27:    fresh_input_per_m: int = 1_000_000    # $1.00 per 1M fresh input tokens
  app\config.py:28:    cached_input_per_m: int = 250_000     # $0.25 per 1M cached input tokens
  app\config.py:29:    output_per_m: int = 4_000_000         # $4.00 per 1M output tokens (reasoning uses this too)
  app\config.py:30:    tokens_per_unit: int = 1_000_000
```

Rules: cached tokens are a subset of input (fresh = input - cached), reasoning is
billed at the output rate, and token counts are summed over the month and priced
once with a single integer division that rounds half up.

Calculator check, run before any database work:
```
19000
4
19009
```

Hand calculation (tenant `…0002`, Pro, baseline zero usage):
- A: input 10,000 (4,000 cached), output 2,000, reasoning 1,000.
  fresh 6,000 x 1,000,000 + cached 4,000 x 250,000 + 3,000 x 4,000,000 = 19,000,000,000
  -> 19,000 micro-USD.
- B and C: input 1 (1 cached), output 1 each.
- Totals: input 10,002, cached 4,002, output 2,002, reasoning 1,000, fresh 6,000.
  6,000,000,000 + 1,000,500,000 + 12,008,000,000 = 19,008,500,000; + 500,000 = 19,009,000,000
  -> 19,009 micro-USD. API calls: 3 x 2,000 = 6,000. Total 25,009 micro-USD.
- Pricing each event separately would give 19,000 + 4 + 4 = 19,008, so summing
  first removes the rounding drift.

Baseline `GET /usage` before the requests:
```
Header:
HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:41:06 GMT
server: uvicorn
content-length: 420
content-type: application/json

{"tenant_id":"00000000-0000-0000-0000-000000000002","plan":"pro","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":0,"limit":50000},"ai_tokens":{"used":0,"limit":5000000}},"token_breakdown":{"input_tokens":0,"cached_input_tokens":0,"output_tokens":0,"reasoning_tokens":0},"cost":{"api_calls_micro_usd":0,"ai_tokens_micro_usd":0,"total_micro_usd":0}}
```
Requests A, B, C (respectively):
```
HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:41:54 GMT
server: uvicorn
content-length: 171
content-type: application/json

{"tenant_id":"00000000-0000-0000-0000-000000000002","idempotency_key":"cost-a","output":"Simulated response to: pricing proof A","usage":{"api_calls":1,"ai_tokens":13000}}

HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:41:54 GMT
server: uvicorn
content-length: 167
content-type: application/json

{"tenant_id":"00000000-0000-0000-0000-000000000002","idempotency_key":"cost-b","output":"Simulated response to: pricing proof B","usage":{"api_calls":1,"ai_tokens":2}}

HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:41:54 GMT
server: uvicorn
content-length: 167
content-type: application/json

{"tenant_id":"00000000-0000-0000-0000-000000000002","idempotency_key":"cost-c","output":"Simulated response to: pricing proof C","usage":{"api_calls":1,"ai_tokens":2}}
```

`GET /usage` after (matches the hand calculation):
```
Header:
HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:42:10 GMT
server: uvicorn
content-length: 448
content-type: application/json

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000002","plan":"pro","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":3,"limit":50000},"ai_tokens":{"used":13004,"limit":5000000}},"token_breakdown":{"input_tokens":10002,"cached_input_tokens":4002,"output_tokens":2002,"reasoning_tokens":1000},"cost":{"api_calls_micro_usd":6000,"ai_tokens_micro_usd":19009,"total_micro_usd":25009}}
```

A retried request costs nothing extra:
```
Header:
HTTP/1.1 200 OK
date: Wed, 02 Dec 2026 01:43:25 GMT
server: uvicorn
content-length: 171
content-type: application/json
idempotent-replay: true

Body:
{"tenant_id":"00000000-0000-0000-0000-000000000002","idempotency_key":"cost-a","output":"Simulated response to: pricing proof A","usage":{"api_calls":1,"ai_tokens":13000}}{"tenant_id":"00000000-0000-0000-0000-000000000002","plan":"pro","status":"active","period_start":"2026-12-01T00:00:00Z","period_end":"2027-01-01T00:00:00Z","usage":{"api_calls":{"used":3,"limit":50000},"ai_tokens":{"used":13004,"limit":5000000}},"token_breakdown":{"input_tokens":10002,"cached_input_tokens":4002,"output_tokens":2002,"reasoning_tokens":1000},"cost":{"api_calls_micro_usd":6000,"ai_tokens_micro_usd":19009,"total_micro_usd":25009}}
```

Cached greater than input is rejected, nothing stored:
```
HTTP/1.1 422 Unprocessable Content
date: Wed, 02 Dec 2026 01:43:37 GMT
server: uvicorn
content-length: 231
content-type: application/json

{"detail":[{"type":"value_error","loc":["body"],"msg":"Value error, cached_input_tokens cannot exceed input_tokens","input":{"prompt":"bad","simulated_output_tokens":1,"input_tokens":3,"cached_input_tokens":5},"ctx":{"error":{}}}]}
```

Stored rows:
```
 usage_type | quantity | input_tokens | cached_input_tokens | output_tokens | reasoning_tokens | idempotency_key 
------------+----------+--------------+---------------------+---------------+------------------+-----------------
 api_calls  |        1 |            0 |                   0 |             0 |                0 | cost-a
 ai_tokens  |    13000 |        10000 |                4000 |          2000 |             1000 | cost-a
 api_calls  |        1 |            0 |                   0 |             0 |                0 | cost-b
 ai_tokens  |        2 |            1 |                   1 |             1 |                0 | cost-b
 api_calls  |        1 |            0 |                   0 |             0 |                0 | cost-c
 ai_tokens  |        2 |            1 |                   1 |             1 |                0 | cost-c
(6 rows)
```

Shows: the cached-input and reasoning-token rules produce exactly the hand-computed
totals, `GET /usage` reports them, and a replay does not change the cost.

## 8. README, diagram and required files

The Section 10 required files are tracked in git:
```
git ls-files README.md capstone.yaml EVIDENCE.md BUILDLOG.md .env.example docs/design.md

.env.example
BUILDLOG.md
EVIDENCE.md
README.md
capstone.yaml
docs/design.md
```

`README.md` has the system description, an ASCII architecture diagram, the plan and pricing
tables, exact setup steps (`docker compose up -d`, `alembic upgrade head`,
`python -m scripts.seed`, `uvicorn`, `stripe listen`), seeded tenants, and a limitations
section. `capstone.yaml` has `run`, `seed`, `base_url` and the endpoints to probe.

## 9. Automated tests

Run against a separate `metering_test` database (created and migrated by the test run).
```
pytest -v

================================================ test session starts ================================================
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0
collected 40 items 

tests/test_idempotency.py::test_same_key_twice_records_one_event PASSED                                                                           [  2%]
tests/test_idempotency.py::test_different_keys_are_separate_events PASSED                                                                         [  5%]
tests/test_idempotency.py::test_same_key_on_two_tenants_is_not_shared PASSED                                                                      [  7%]
tests/test_idempotency.py::test_key_reused_with_different_body_is_422 PASSED                                                                      [ 10%]
tests/test_idempotency.py::test_concurrent_requests_with_one_key_create_one_event PASSED                                                          [ 12%]
tests/test_pricing.py::test_worked_example_from_design_doc PASSED                                                                                 [ 15%]
tests/test_pricing.py::test_month_totals_price_to_19009 PASSED                                                                                    [ 17%]
tests/test_pricing.py::test_summing_first_differs_from_pricing_each_event PASSED                                                                  [ 20%]
tests/test_pricing.py::test_reasoning_is_billed_as_output PASSED                                                                                  [ 22%]
tests/test_pricing.py::test_cached_input_is_cheaper_than_fresh PASSED                                                                             [ 25%]
tests/test_pricing.py::test_cached_is_not_added_on_top_of_input PASSED                                                                            [ 27%]
tests/test_pricing.py::test_rounds_half_up_once PASSED                                                                                            [ 30%]
tests/test_pricing.py::test_zero_usage_costs_nothing PASSED                                                                                       [ 32%]
tests/test_pricing.py::test_cached_greater_than_input_is_rejected PASSED                                                                          [ 35%]
tests/test_pricing.py::test_api_call_cost PASSED                                                                                                  [ 37%]
tests/test_quota.py::test_api_call_boundary_5_ok_6th_rejected PASSED                                                                              [ 40%]
tests/test_quota.py::test_token_boundary_exactly_at_limit_is_allowed PASSED                                                                       [ 42%]
tests/test_quota.py::test_one_over_the_limit_is_all_or_nothing PASSED                                                                             [ 45%]
tests/test_quota.py::test_input_and_reasoning_tokens_count_toward_quota PASSED                                                                    [ 47%]
tests/test_quota.py::test_cached_tokens_are_not_double_counted_in_quota PASSED                                                                    [ 50%]
tests/test_quota.py::test_retry_of_accepted_request_is_replayed_when_quota_is_full PASSED                                                         [ 52%]
tests/test_quota.py::test_full_tenant_does_not_affect_another_tenant PASSED                                                                       [ 55%]
tests/test_quota.py::test_past_due_subscription_is_402_and_stores_nothing PASSED                                                                  [ 57%]
tests/test_usage_cost.py::test_fresh_tenant_costs_nothing PASSED                                                                                  [ 60%]
tests/test_usage_cost.py::test_probe5_totals_match_hand_calculation PASSED                                                                        [ 62%]
tests/test_usage_cost.py::test_replay_does_not_change_cost PASSED                                                                                 [ 65%]
tests/test_validation.py::test_missing_idempotency_key_is_400 PASSED                                                                              [ 67%]
tests/test_validation.py::test_missing_tenant_header_is_400 PASSED                                                                                [ 70%]
tests/test_validation.py::test_malformed_tenant_id_is_400_not_500 PASSED                                                                          [ 72%]
tests/test_validation.py::test_unknown_tenant_is_404 PASSED                                                                                       [ 75%]
tests/test_validation.py::test_cached_greater_than_input_is_422_and_stores_nothing PASSED                                                         [ 77%]
tests/test_validation.py::test_zero_output_tokens_is_422 PASSED                                                                                   [ 80%]
tests/test_webhooks.py::test_forged_signature_is_400_and_changes_nothing PASSED                                                                   [ 82%]
tests/test_webhooks.py::test_missing_signature_is_400 PASSED                                                                                      [ 85%]
tests/test_webhooks.py::test_checkout_completed_upgrades_free_to_pro PASSED                                                                       [ 87%]
tests/test_webhooks.py::test_same_event_twice_is_processed_once PASSED                                                                            [ 90%]
tests/test_webhooks.py::test_subscription_deleted_returns_tenant_to_free PASSED                                                                   [ 92%]
tests/test_webhooks.py::test_late_updated_event_cannot_resurrect_pro PASSED                                                                       [ 95%]
tests/test_webhooks.py::test_subscription_past_due_blocks_generate_with_402 PASSED                                                                [ 97%]
tests/test_webhooks.py::test_unhandled_event_type_is_ignored_and_not_claimed PASSED                                                               [100%]

============================================================ 40 passed, 1 warning in 3.46s =============================================================
```

Mutation check: breaking the code makes the tests fail.
```
=========================================== short test summary info =========================================== 
FAILED tests/test_quota.py::test_api_call_boundary_5_ok_6th_rejected - AssertionError: assert 429 == 200
FAILED tests/test_quota.py::test_token_boundary_exactly_at_limit_is_allowed - AssertionError: assert 429 == 200
FAILED tests/test_quota.py::test_cached_tokens_are_not_double_counted_in_quota - assert 429 == 200
3 failed, 5 passed, 1 warning in 1.18s

=========================================== short test summary info ===========================================
FAILED tests/test_pricing.py::test_worked_example_from_design_doc - assert 15000 == 19000
FAILED tests/test_pricing.py::test_month_totals_price_to_19009 - assert 15009 == 19009
FAILED tests/test_pricing.py::test_summing_first_differs_from_pricing_each_event - assert 15008 == 19008
FAILED tests/test_pricing.py::test_reasoning_is_billed_as_output - assert 0 == 4000
4 failed, 6 passed, 1 warning in 0.22s
```

## 10. Reconciliation job (shared requirement: background job with retries and failure alert)

Tests (retry with backoff, no retry on non-transient errors, mismatch detection, read-only):
```
pytest tests\test_reconcile.py -v

================================================ test session starts ================================================
configfile: pytest.ini
plugins: anyio-4.16.0
collected 9 items                                                                                                                                       

tests/test_reconcile.py::test_retry_recovers_after_transient_failures PASSED                                                                      [ 11%]
tests/test_reconcile.py::test_retry_gives_up_after_the_last_attempt PASSED                                                                        [ 22%]
tests/test_reconcile.py::test_non_retryable_error_is_not_retried PASSED                                                                           [ 33%]
tests/test_reconcile.py::test_in_sync_subscription_has_no_mismatch PASSED                                                                         [ 44%]
tests/test_reconcile.py::test_missed_cancellation_is_reported PASSED                                                                              [ 55%]
tests/test_reconcile.py::test_subscription_missing_at_stripe_is_reported PASSED                                                                   [ 66%]
tests/test_reconcile.py::test_unreachable_stripe_is_an_error_not_a_mismatch PASSED                                                                [ 77%]
tests/test_reconcile.py::test_one_failure_does_not_stop_the_other_checks PASSED                                                                   [ 88%]
tests/test_reconcile.py::test_reconcile_never_changes_the_database PASSED                                                                         [100%]

================================================ 9 passed, 1 warning in 0.58s ================================================
```

Run against the real Stripe sandbox, in sync:
```
python -m scripts.reconcile
echo "exit code: $LASTEXITCODE"

INFO stripe: message='Request to Stripe api' method=get url=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou
INFO stripe: message='Stripe API response' path=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou response_code=200
checked 1 subscription(s)
OK: all subscriptions match Stripe

exit code: 0
```

Forced mismatch (status set to past_due in the database, then restored):
```
docker compose exec db psql -U metering -d metering -c "UPDATE subscriptions SET status = 'past_due' WHERE tenant_id = '00000000-0000-0000-0000-000000000001';"

python -m scripts.reconcile

INFO stripe: message='Request to Stripe api' method=get url=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou
INFO stripe: message='Stripe API response' path=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou response_code=200
checked 1 subscription(s)
MISMATCH tenant=00000000-0000-0000-0000-000000000001 sub=sub_1UhqZfQbkMQBVsnAB0kxWwou db_status=past_due stripe_status=active
ERROR reconcile: MISMATCH: 1 subscription(s) differ from Stripe

echo "exit code: $LASTEXITCODE"

exit code: 1
```

Failure alert with an invalid key (not retried; exit code 2):
```
$env:STRIPE_API_KEY = "sk_test_not_a_real_key"

 python -m scripts.reconcile

INFO stripe: message='Request to Stripe api' method=get url=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou
INFO stripe: message='Stripe API response' path=https://api.stripe.com/v1/subscriptions/sub_1UhqZfQbkMQBVsnAB0kxWwou response_code=401
INFO stripe: error_code=None error_message='Invalid API Key provided: sk_test_**********_key' error_param=None error_type=invalid_request_error message='Stripe v1 API error received'
ERROR app.services.reconcile_service: Could not check sub_1UhqZfQbkMQBVsnAB0kxWwou after retries: AuthenticationError
checked 1 subscription(s)
ERROR could not check sub=sub_1UhqZfQbkMQBVsnAB0kxWwou: AuthenticationError
ERROR reconcile: FAILED: 1 subscription(s) could not be checked

echo "exit code: $LASTEXITCODE"

exit code: 2
```

Note: the retry-with-backoff path is demonstrated by the unit tests (injected failures and a
recorded sleep schedule `[1.0, 2.0]`), not against live Stripe.