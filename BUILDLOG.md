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
- Four tables as Python classes: `Plan`, `Tenant`, `Subscription`, `UsageEvent`, with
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
- Q: How would I add `processed_events` on Day 2, and what wouldn't I do? A: Add the model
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

## Status
- Schema, migrations, seed, idempotent metering, quota enforcement, Probes 1 and 2.
- Next: Stripe Checkout and webhooks (Probes 3 and 4), then cost math (Probe 5).