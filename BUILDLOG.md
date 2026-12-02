# BUILDLOG

AI-usage log for the Usage Metering & Billing Engine capstone.

## How I used AI

I built this with an AI assistant, working in three levels per step:
1. an outline with pseudocode and resources,
2. a scaffold with blanks I fill in,
3. the full solution with a line-by-line explanation.

For every file or technology I didn't understand, I asked the same set of questions:
what it does, why it's needed, when it's done in a project, how it differs at work,
an interview line, and two check questions. The notes below are those explanations,
condensed and reworded by me. The design doc, code, migrations and evidence
structure were AI-drafted, and I ran, tested and reviewed each piece against my
own repo and database.

## Where AI helped
- Scaffolding the project layout, Docker Compose, Alembic setup and seed script.
- Explaining concepts (idempotency, row locks, `ON CONFLICT`, migrations) at the level I needed.
- Catching mistakes in my own edits (seed script, evidence gaps).
- Writing the evidence commands so the probes are reproducible.
- Scaffolding the Stripe Checkout endpoint, the verified webhook handler, `processed_events` dedup and `GET /usage`, then explaining each file in the same six-part format.
- Writing `scripts/replay_event.py`, which re-signs a real Stripe event locally so I could prove replay dedup (the Stripe CLI can't re-deliver to a listener).
- Giving the exact PowerShell commands to capture Probe 3 and 4 evidence.
- Drafting README.md and capstone.yaml from the design doc and the repo's real commands. I checked every command against what I had already run, and replaced the repo URL with mine.
- Drafting the pytest suite (pricing, idempotency incl. a concurrent same-key test, quota boundaries, validation, webhook dedup, cost rollup) and the separate test-database fixture.
- Drafting the reconciliation job (read-only Stripe vs database comparison with retry/backoff and exit codes) and its tests, and explaining why only transient errors are retried.

## Where AI was wrong, or I had to fix things
- **Bash commands on Windows.** The first setup steps used `touch`, `&&` and `source`,
  which don't work in PowerShell. I switched to `New-Item`, separate lines, and `curl.exe`.
- **Destructive command.** The first file-creation snippet used `New-Item -Force`, which
  would have emptied files I'd already written. I used the safe version without `-Force`.
- **Docker image tag.** I guessed `alpine-16`; the real tag is `postgres:16-alpine`.
- **`config.py` crash.** Pydantic raised `Forward reference must be an expression` at
  startup because a field annotation was malformed. I fixed every field to the form
  `name: type = default`.
- **Circular import.** The AI first suggested importing the usage-type constants from
  `meter_service` into `quota_service`, which would be circular. It was caught before
  I ran it, and the constants moved to `app/constants.py`.
- **Seed script.** I applied the "tiny" and "past_due" tenant edits wrongly: the calls
  ended up after `main()`, and `status` was hard-coded to `"active"`. A review caught both.
  I moved the calls into `main()` and used `status=status`.
- **Evidence gaps.** My first `EVIDENCE.md` was missing response bodies, the 402 status
  line, and the schema's constraints and indexes. I reran the commands with `-i` and
  pasted the full output.
- **Seed hung on DB connection.** Docker Desktop wasn't running, so the database was
  unreachable and the seed script hung. I started Docker and reran it.
- Windows line-ending warnings (`LF will be replaced by CRLF`) on `git add` were harmless;
  I didn't change anything.
- Stripe doesn't support Philippines-based accounts, so I had to register under another 
  country for test mode only.
- **Placeholder command.** The Stripe CLI example used `prod_XXXXXXXX` as a stand-in product id. I ran it as written and got "No such product". I created the product first and used its real `prod_...` id.
- **Key and price from different Stripe accounts.** `Price.retrieve` failed with "No such price". The `sk_test_` key in `.env` belonged to a different account than the CLI that created the price. I compared account ids with `stripe.Account.retrieve()` and replaced the key with the one from the sandbox I currently have open in tab.
- **AI design revised.** The plan said I could find tenants through metadata so webhook events could arrive in any order. That would let a late `customer.subscription.updated` bring Pro back after a delete. I changed it so only `checkout.session.completed` links and upgrades a tenant, and `updated`/`deleted` only touch subscriptions already linked by `stripe_subscription_id`. `docs/design.md` said 402 covered `canceled`, so I updated it: `deleted` now returns the tenant to Free.
- **Stale design doc.** After the 402/`deleted` change, BUILDLOG said `docs/design.md` was updated, but its Decisions bullet still said 402 covered `canceled`.
- **Cost design revised three times.** The AI first suggested a JSONB `token_breakdown`, then three nullable columns, and finally four `NOT NULL DEFAULT 0` columns (including `output_tokens`) so the rollup is a plain SUM and the breakdown is never derived from `quantity`.

## Notes by part

### Docker Compose and Postgres
- The `POSTGRES_*` variables only take effect when the volume is first created; the image's
  startup script creates the user and database only when the data directory is empty.
  Changing them later does nothing until `docker compose down -v`.
- `${VAR:-default}` uses the value from `.env` if set, otherwise the default, so
  `docker compose up` still works when `.env` is missing.

### `app/config.py`
- A typed `Settings` object read once at startup from environment variables and `.env`.
  Secrets stay out of the code and out of git.
- `database_url` has no default because the app can't run without it, so a missing value
  should fail fast at startup. `app_env` has a harmless default of `"dev"`.
- At work: the same pattern, but values come from the platform or a secrets manager
  (never a laptop `.env`), with separate values for dev, staging and prod.
- Interview line: "Config lives in environment variables, validated once at startup
  through a typed settings object, so secrets never enter the repo."

### `app/db.py`
- Creates one pooled engine, a session factory, the `Base` class for models, and the
  `get_db` dependency that gives each request its own session.
- Q: What does `pool_pre_ping=True` protect against? A: Stale pooled connections, for
  example after a database restart. The pool tests a connection before using it and
  replaces a dead one instead of failing the request.
- Q: Why `yield` inside `try/finally`, not just returning a session? A: FastAPI runs the
  code after `yield` once the request is finished, even if the route raised an error, so
  `db.close()` always runs. Returning a session would leak connections until the pool is
  exhausted and the database refuses new ones.
- Interview line: "`db.py` creates one pooled engine and a session factory, and gives each
  request its own session that is always closed, so connections never leak."

### `app/main.py`
- The entry point: creates the FastAPI app, registers routers and the `AppError` handler.
  `/health` runs `SELECT 1`.
- Q: What does `Depends(get_db)` do, and when is the session closed? A: FastAPI calls
  `get_db` for each request and passes the session in as `db`. After the response, the
  `finally` block closes it.
- Q: Why does `/health` run `SELECT 1`? A: Returning "ok" alone can pass while the database
  is down. The query proves the whole path (server, config, session, Postgres) works.
- Interview line: "`main.py` creates the app and wires in routes and error handlers; the
  health check queries the database to prove the stack is reachable, not just the process."

### `app/models.py`
- Five tables as Python classes: `Plan`, `Tenant`, `Subscription`, `UsageEvent`, and
  `Processed Event`, with`
  the constraints that protect the billing logic.
- Q: What goes wrong with "check first, then insert" and no `UniqueConstraint`? A: Two
  concurrent retries can both pass the check before either inserts, so both insert and the
  usage is counted twice. The unique constraint makes the database reject the second insert
  atomically, whatever the timing.
- Q: Why does `Subscription.tenant_id` have both a `ForeignKey` and `unique=True`? A: The
  foreign key stops a subscription pointing at a tenant that doesn't exist. `unique` allows
  only one subscription per tenant.
- Interview line: "`models.py` defines the schema as Python classes, including a unique
  idempotency key, a foreign key per tenant, and a check that usage is positive."

### Alembic and migrations
- A migration is a versioned script that changes the database structure; Alembic writes,
  tracks and applies them. `env.py` imports my models and sets `target_metadata =
  Base.metadata` so autogenerate knows the desired schema. `alembic upgrade head` applies
  everything not yet applied.
- Q: Why read the generated migration before applying it? A: Autogenerate is a draft. It
  can be empty if the models aren't imported, miss constraints, or read a rename as "drop
  and add", which loses data. I checked all four tables and the three constraints appear.
- Q: How would I add `processed_events`, and what wouldn't I do? A: Add the model
  to `models.py`, run `alembic revision --autogenerate -m "add processed_events"`, review
  the new file, then `alembic upgrade head`. I would not edit the existing migration,
  because databases are already at that revision and history must stay fixed.
- Why not `create_all()`: it only creates missing tables and never alters existing ones,
  and it leaves no history or rollback.
- Why keep `quantity > 0` as a `CHECK` when Pydantic validates it too: Pydantic only guards
  the API. The database constraint also protects against bugs, scripts and manual SQL.
- What breaks without the `ForeignKey`: orphan subscriptions that point at no tenant, and
  nothing in the database would reject them.
- Interview line: "Alembic versions our schema as migrations, so any environment can be
  built or upgraded with one command, changes are reviewable and reversible, and the schema
  never drifts from the models."

### `scripts/seed.py`
- Loads the plans and demo tenants with fixed IDs. It's safe to run twice because it
  uses get-or-create. It also seeds a "tiny" plan (5 calls, 100 tokens) and a past_due
  tenant, so the quota boundary and the 402 are quick to demonstrate.
- Q: What if the seed ran twice without the existence check? A: The second run would try
  to insert plan "free" again and hit the unique constraint on `Plan.name`, crashing with
  an integrity error.
- Q: Why `flush()` before adding the `Subscription`, and how does it differ from
  `commit()`? A: `flush()` sends the SQL inside the open transaction so the tenant row
  exists and the foreign key can point at it, but nothing is permanent and it can still be
  rolled back. `commit()` makes everything permanent and visible to other sessions.
- Run as a module (`python -m scripts.seed`) so Python can find the `app` package.
- Interview line: "The seed script is an idempotent, repeatable way to load starting plans
  and demo tenants, so anyone can run the project from scratch and get the same state."

### `app/errors.py`
- `AppError` carries a status code, a machine-readable error code, a message, optional
  headers and extra fields. One handler in `main.py` turns it into JSON.
- Q: Why does a service raise `AppError` and not return a `JSONResponse`? A: Services
  should know business rules, not HTTP. Returning a response would couple the logic layer
  to the web layer and break the layered architecture.
- Q: Which parameters carry a 429's `Retry-After` and `limit`/`used`? A: `Retry-After`
  goes in `headers={"Retry-After": ...}`; `limit` and `used` go in the extra keyword
  fields (`**extra`), alongside `status_code=429`, the error code and the message.
- Interview line: "`AppError` lets the service layer signal expected failures with a
  status, a code and a message, and one central handler turns them into consistent JSON."

### `app/schemas.py`
- Pydantic models define the request and response contracts: input is validated at the
  boundary and output has a fixed shape.
- Q: What happens for `simulated_output_tokens: 0`? A: The client gets a 422 from Pydantic
  at the FastAPI boundary, before my route code runs, so the service never sees it.
- Q: Why is `GenerateRequest` separate from the `UsageEvent` model? A: One is the API
  contract and the other is storage. A client shouldn't be able to set fields like
  `tenant_id` or `created_at`, and the API shape can change without changing the tables.
- Interview line: "`schemas.py` defines the API contracts with Pydantic, so every input is
  validated at the boundary and every output has a fixed shape."

### `app/repositories/usage_repo.py`
- Holds all the SQL: a row lock on the tenant (`FOR UPDATE`), a lookup of an existing event
  by its key, and the `INSERT ... ON CONFLICT DO NOTHING` that enforces idempotency.
- Q: When does `insert_event` return `None`, and what does the service do? A: When a row
  with the same tenant, key and usage type already exists, so the insert was skipped. The
  service rolls back, loads the existing event and replays its stored response.
- Q: Why doesn't the repository call `commit()`? A: The service owns the transaction. The
  lock, the quota check and both inserts must succeed or fail together. If each function
  committed, a failure could leave the `api_calls` event stored without the `ai_tokens`
  event, and the lock would be released too early.
- Interview line: "The repository holds all SQL, including the idempotent insert and the
  per-tenant row lock, and never commits, so the service controls the transaction."

### `app/services/meter_service.py`
- One transaction per `/generate`: lock the tenant, replay the stored response if the key
  was used, check the quota, then write both usage events and commit.
- Q: Why `rollback()` before returning a replay? A: There is nothing to save, and ending
  the transaction releases the tenant row lock immediately so other requests aren't blocked.
- Q: Why would the quota check after the inserts be a bug? A: The sum would include the
  request's own quantity, so it would count itself and reject valid requests at the
  boundary. It also writes rows for requests that should never be stored and depends on
  every error path rolling back correctly. The check has to see usage as it was before.
- Interview line: "`meter_service` locks the tenant, replays a duplicate key, checks the
  quota, then writes both events atomically, so retries and concurrent requests can never
  double-count."

### `app/api/generate.py`
- The HTTP layer: validates the `X-Tenant-Id` and `Idempotency-Key` headers, calls the
  service, and adds `Idempotent-Replay: true` on a retry.
- Q: What does `X-Tenant-Id: hello` return, and what if `_parse_tenant_id` didn't exist? A:
  400 `invalid_tenant`, raised in the `except ValueError` branch. Without it the bad value
  would reach Postgres as a UUID, cause a database error, and surface as a 500.
- Q: Why default the headers to `None`? A: A missing header then reaches my code and gets
  my clear 400 in my error format. If it were required, FastAPI would return its own
  generic 422.
- Interview line: "The route validates headers and the body at the boundary, turns bad
  input into clean 4xx errors, and delegates billing logic to the service layer."

### Idempotency and the tenant lock
- Why lock the tenant row and keep the unique constraint? The lock makes requests for the
  same tenant take turns, so the replay and quota logic are correct and a duplicate waits,
  then replays cleanly. The constraint is the backstop: even if the lock logic had a bug,
  the database still can't store two events for one key.
- Why compare a request fingerprint on replay? To detect a key reused with a different body
  and return 422, instead of silently returning an unrelated stored response.

### Quota enforcement
- Why is `check_quota` after the lock and before the inserts? Before the lock, two
  requests at 999/1000 could both read 999 and both pass, exceeding the limit. After the
  inserts, the request would count itself (see `meter_service` above).
- Why check the replay before the quota? A retry of a request that was already accepted
  must still succeed after the quota is full. Otherwise a client whose response got lost
  would be told "quota exceeded" for something that was counted.
- 990 of 1,000 tokens used and a request for 20: `990 + 20 = 1010 > 1000`, so it is
  rejected with 429, all or nothing. The line that decides it is
  `if used + quantity > limit:` in `quota_service.py`.

### `app/api/deps.py`
- Holds `parse_tenant_id`, the shared check for the `X-Tenant-Id` header. It moved out of
  `generate.py` when `/checkout` needed the same logic, so the rule lives in one place.
- Q: What would a bad header reach without it? A: Postgres, as an invalid UUID, which
  would surface as a 500. With it the client gets a clean 400.
- Interview line: "I pulled tenant-header parsing into one shared helper that turns bad
  input into a clean 400, so every route validates identity the same way."

### `app/services/billing_service.py` and `app/api/checkout.py`
- `POST /checkout` validates the tenant, rejects a tenant that is already active on Pro
  (409), then asks Stripe for a subscription Checkout session. It writes nothing; the plan
  change belongs to the webhook.
- The tenant id is sent three times: `client_reference_id` and `metadata` on the session,
  and `subscription_data.metadata` on the subscription, because later subscription events
  don't carry the session.
- Q: Why does the route stay a plain `def`? A: It only makes blocking calls, so FastAPI
  runs it in a threadpool and the event loop isn't blocked.
- Interview line: "The billing service validates tenant and subscription state before
  calling Stripe and labels the session with the tenant id so webhooks can map events back."

### `processed_events` and its migration
- A table whose primary key is the Stripe event id. Inserting an id that already exists is
  a no-op, so the database enforces "each event once", like `uq_usage_idempotency` does for
  usage events. I added it as a new migration.
- Q: Why a new migration? A: Databases are already at the initial revision, so history stays
  fixed and changes go on top.
- Interview line: "Webhook dedup is a primary-key insert in the same transaction as the
  state change, so duplicates are no-ops and a failed handler rolls the claim back."

### `app/repositories/billing_repo.py`
- All billing SQL: tenant and plan lookups, subscription lookups with `FOR UPDATE`, create
  and update helpers that only `flush()`, and `claim_event` (`INSERT ... ON CONFLICT DO
  NOTHING ... RETURNING`). It never commits.
- Q: What does `claim_event` return on a duplicate? A: `False`, because the insert returned
  no row.
- Interview line: "The repository holds the SQL and row locks, and never commits, so the
  service controls the transaction."

### `app/services/webhook_service.py` and `app/api/webhooks.py`
- The route reads the raw body bytes and the `Stripe-Signature` header and passes them on;
  it declares no Pydantic model because the signature covers the exact bytes. It is
  `async def` for `request.body()` and runs the blocking service in a threadpool.
- The service verifies the signature first (forged or missing -> 400), ignores event types
  it doesn't handle, claims the event id, runs the handler and commits in one transaction.
  A handler error rolls everything back, including the claim, so Stripe's retry can succeed.
- Only `checkout.session.completed` links and upgrades a tenant. `deleted` returns the
  tenant to Free with status `active`.
- Q: What happens to the claim row if the handler raises? A: The rollback removes it, Stripe
  gets a 500, and its retry processes the event.
- Interview line: "The webhook verifies the signature on the raw body, claims the event id
  in the same transaction as the state change, and only links tenants from the checkout
  event, so forged requests, duplicates and out-of-order events can't corrupt a plan."

### `app/api/usage.py` and `app/services/usage_service.py`
- `GET /usage` returns the current month's used and limit for each usage type, plus plan
  and status. It reads my database, which mirrors Stripe through verified webhooks, and
  reuses `quota_service`'s month functions so it can't disagree with enforcement.
- Interview line: "`GET /usage` rolls up the month's events against the plan limits with
  the same month logic as quota enforcement."

### `scripts/replay_event.py`
- Fetches a real event from Stripe, signs the exact bytes with HMAC-SHA256 over
  `"{timestamp}.{body}"` using the webhook secret, and POSTs it repeatedly, with a fresh
  signature each time. It proves replay dedup. It is a local replay, not a Stripe
  re-delivery, because the Stripe CLI can't resend to a listener.
- Interview line: "I proved webhook idempotency by replaying a signed real event and
  showing the first delivery is processed and every replay is a no-op."

### `app/config.py` (Pricing) and `app/services/pricing_service.py`
- Prices are a frozen dataclass of integer micro-USD pinned in code. The calculator is a pure
  function: fresh = input - cached, cached tokens at the cheaper rate, reasoning priced with the
  output rate (there is no separate reasoning price to get wrong), one integer division rounding
  half up.
- Why sum before pricing: pricing each event rounds each one and drifts; summing the month's token
  counts first rounds once.
- Interview line: "Cost is computed from integer token counts summed over the month and priced
  once, so there are no floats and no per-event rounding drift."

### Token breakdown migration
- Four NOT NULL DEFAULT 0 columns on `usage_events`, backfilled so old ai_tokens rows count as
  output, plus CHECKs (cached <= input, non-negative). `quantity` stays the total for quotas.
- The idempotency fingerprint uses `exclude_defaults=True`, so keys stored before the token fields
  existed still replay instead of returning 422.

### `README.md` and `capstone.yaml`
- The README is the entry point for a stranger: what it does, the diagram, the plan and pricing tables, the run steps, and an honest limitations list. `capstone.yaml` is the machine-readable version: how to run, seed, and which endpoints to probe.
- `run:` waits for the database healthcheck (`docker compose up -d --wait`) before migrating, so a clean machine doesn't race the database.
- Interview line: "I documented the system so a stranger can run it from a clean clone, and kept the limitations list honest, because that is what a reviewer trusts."

### `tests/`
- Tests run against a separate `metering_test` database: `conftest.py` swaps the database name in `settings` before `app.db` is imported, creates the database, applies the Alembic migrations, and truncates + reseeds before each DB test. A guard refuses to truncate any database not ending in `_test`.
- Pricing tests are pure and need no database. Webhook tests sign hand-built events with a fake secret, so they run offline.
- Interview line: "I tested the money paths directly: boundary values, a concurrent retry with one idempotency key, and duplicate and out-of-order webhooks, against a real Postgres, and I checked the tests fail when I break the code."

### Reconciliation job (`scripts/reconcile.py`, `app/services/reconcile_service.py`)
- A read-only script that compares each linked subscription's status with Stripe's. Transient errors (connection, rate limit, 5xx) are retried with exponential backoff; authentication and bad-request errors are not. A final failure logs an ERROR and exits 2; mismatches exit 1.
- It is on-demand/schedulable, not a worker, and it reports but does not repair, because an automatic fix could itself be the bug.
- Interview line: "I added a read-only reconciliation script that catches missed webhooks, retries transient Stripe errors with backoff, and signals failure through its exit code, so a scheduler can alert on it."

## Status
All Section 6 requirements are done with pasted proof in EVIDENCE.md (rows 1-10), plus an automated pytest suite and a read-only Stripe reconciliation script. Acceptance probes 1-5 re-checked on Day 3.
Known gaps: no user authentication; the reconciliation job is a script (not a scheduled worker) and reports only; webhook replay is signed locally; see README "Limitations".