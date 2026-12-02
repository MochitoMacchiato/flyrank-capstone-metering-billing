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
| 4 | Monthly usage rolls up into cost | Day 3 | pending |
| 5 | AI token pricing rules (Probe 5) | Day 3 | pending |
| 6 | Pricing constants pinned in config | Day 3 | pending |
| 7 | Stripe Checkout end to end (Probe 3) | Done | Section 5 |
| 8 | Webhook signature + dedup (Probe 4) | Done | Section 6 |
| 9 | Data model, migrations, tenant isolation | Done | Sections 4 and 6 |
| 10 | README + diagram + required files | Day 3 | pending |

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