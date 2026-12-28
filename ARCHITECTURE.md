# Oura Analytics: repo review and target structure

## Context

The repo is a scaffold for a CRUD app that (1) ingests Oura API v2 data into Postgres and (2) exposes its own REST API over that data. So far there is config, an async SQLAlchemy engine, one `User` model, an Alembic skeleton, and an empty `ingestion/http_client.py`. This plan reviews what exists, fixes what is wrong, and defines what every directory and file is for. It was checked against the two Oura docs you attached. Nothing has been changed yet.

## Review of the existing scaffold

| File                                           | Problem                                                                                                                                                                                                                  | Fix                                                                                                                                                              |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config.py`                                    | `settings = Settings()` runs at import. Alembic, tests and tooling crash without a full `.env`. Missing settings: webhook verification token, token-encryption key, User-Agent, scopes, own-API key.                     | Use `@lru_cache get_settings()`. Add the missing fields. Keep the `OURA_`-style env aliases.                                                                     |
| `db/engine.py`                                 | `echo=True` is hard-coded and there is a stray `print(engine)`. No session factory.                                                                                                                                      | Add `async_sessionmaker` and a `get_session` helper. Take `echo` from settings.                                                                                  |
| `db/models.py`                                 | `Base` and `User` share one file. Tokens are stored as plaintext. `Fernet` is imported but unused. No `expires_at`, `scopes` or timestamps. `user_email` is required, but the `email` scope is optional. No data tables. | Split into a `models/` package. Encrypt tokens with a Fernet `TypeDecorator`. Add `token_expires_at`, `scopes`, `created_at`, `updated_at`. Make email nullable. |
| `alembic/env.py`                               | `target_metadata = None`, so autogenerate does nothing. `alembic.ini` still has the placeholder URL.                                                                                                                     | Import `Base.metadata`. Set the URL from `get_settings()`. A sync `postgresql+psycopg://` URL works with the existing driver.                                    |
| `__init__.py`                                  | `main()` is a no-op.                                                                                                                                                                                                     | Make it a CLI dispatcher (`serve`, `backfill`, `sync`, `subscribe-webhooks`).                                                                                    |
| `pyproject.toml`                               | No HTTP client, web framework, server or test deps.                                                                                                                                                                      | Add `httpx`, `fastapi`, `uvicorn[standard]`. Dev: `pytest`, `pytest-asyncio`, `respx`.                                                                           |
| `privacy-policy.html`, `terms-of-service.html` | Oura app registration needs these hosted. They are loose files at the repo root.                                                                                                                                         | Move to `docs/legal/`. They are not part of the Python package.                                                                                                  |

## Facts from the Oura docs that shape the design

- **OAuth2 only.** Personal access tokens are dead. Authorize at `cloud.ouraring.com/oauth/authorize` and exchange at `api.ouraring.com/oauth/token`. Use the server-side code flow with PKCE (S256) and a random `state`.
- **Refresh tokens are single-use.** Every refresh returns a new refresh token and invalidates the old one. The new pair must be persisted atomically (row lock, `SELECT ... FOR UPDATE`) or concurrent refreshes will lock the user out. Use `expires_in` for expiry; the docs contradict themselves (24h vs 30 days).
- **Every request needs a non-empty `User-Agent`**, or it may get a 403.
- **Rate limit:** 5000 requests per 5 minutes, enforced per token and per app. On 429, use `Retry-After`. `X-RateLimit-Tier` says which limit fired.
- **Apps are capped at 10 users** until Oura approves them.
- **Pagination:** `next_token`. Date endpoints take `start_date`/`end_date`. Heartrate and ring battery take `start_datetime`/`end_datetime`.
- **Webhooks are the preferred ongoing sync.** Subscriptions are per (`event_type`, `data_type`) and authenticate with `x-client-id` and `x-client-secret`. Subscriptions expire (`expiration_time`) and need renewal at `PUT /v2/webhook/subscription/renew/{id}`. The event payload has no data, only `event_type, data_type, object_id, event_time, user_id`, so you fetch by id afterwards.
- **Signature check:** `x-oura-signature` is the uppercase hex HMAC-SHA256 of `timestamp + body`, keyed with the client secret. Verify against the raw request bytes (not re-serialized JSON) and use `hmac.compare_digest`. Respond within 10 seconds, then process asynchronously.
- **Sandbox endpoints** (`/v2/sandbox/usercollection/*`) return fake data without an Oura account. Use them for development and tests.
- Sleep data only syncs when the user opens the Oura app. Activity, stress and heartrate sync in the background. Expect gaps and nulls.
- `/v2/usercollection/personal_info` returns the stable Oura user `id` with any token. Use it as `users.user_id`.

## Target structure

```
oura-analytics/
├── pyproject.toml            deps + `oura-analytics` console script
├── alembic.ini               script location only; URL comes from env.py
├── .env.example              documented env vars (committed; .env stays ignored)
├── alembic/
│   ├── env.py                target_metadata = Base.metadata; URL from settings
│   └── versions/             generated migrations, committed
├── docs/
│   ├── legal/                privacy-policy.html, terms-of-service.html
│   └── oura/                 the two API PDFs (reference)
├── tests/
│   ├── conftest.py           test DB, async session fixture, respx mock of Oura
│   ├── oura/                 client + auth tests (mocked HTTP)
│   ├── ingestion/            upsert idempotency, pagination, webhook signature
│   └── api/                  FastAPI TestClient tests
└── src/oura_analytics/
    ├── __init__.py           main(): CLI dispatch (serve | backfill | sync | subscribe-webhooks)
    ├── config.py             pydantic Settings + cached get_settings()
    ├── db/
    ├── oura/
    ├── ingestion/
    └── api/
```

### `db/`: persistence only, no HTTP and no Oura knowledge

- `base.py`: `Base(AsyncAttrs, DeclarativeBase)` plus a shared timestamp mixin (`created_at`, `updated_at`).
- `engine.py`: `engine`, `async_sessionmaker`, and `get_session()`. No prints, `echo` from settings.
- `types.py`: `EncryptedString` TypeDecorator (Fernet key from settings).
- `models/`
  - `user.py`: `users`. PK `user_id` (Oura id), `email` (nullable), `access_token` and `refresh_token` (encrypted), `token_expires_at`, `scopes`, `last_synced_at`.
  - `daily.py`: one table per daily dataset (`daily_sleep`, `daily_readiness`, `daily_activity`, `daily_stress`, `daily_spo2`, `daily_resilience`, `daily_cardiovascular_age`). Shared shape: PK Oura document `id`, FK `user_id`, `day` (indexed), `score` where one exists, and a `payload` JSONB column holding the full document. Typed columns are for the fields you query and chart. JSONB keeps ingestion resilient when Oura adds fields.
  - `sleep.py`: `sleep_periods` (several per day, so the PK is the document `id`; index on `user_id, day`), plus `sleep_time`.
  - `events.py`: `workouts`, `sessions`, `enhanced_tags`, `rest_mode_periods`, `vo2_max`.
  - `timeseries.py`: `heartrate_samples` (composite PK `user_id, timestamp, source`), `ring_battery_samples`. These are large, so consider time partitioning later.
  - `sync_state.py`: `sync_cursors` (`user_id, data_type, last_synced_day, last_next_token`) and `webhook_subscriptions` (`oura_id, data_type, event_type, expiration_time`).
  - `__init__.py`: imports every model so Alembic sees them.
- `repositories/`: queries and idempotent upserts (`INSERT ... ON CONFLICT DO UPDATE`). `users.py`, `datasets.py` (a generic upsert and range query that takes a model), `sync_state.py`. The API and ingestion layers go through these, never raw sessions with inline SQL.

### `oura/`: a typed client for the Oura API with no database

- `auth.py`: builds the authorize URL (PKCE and state), exchanges the code, refreshes tokens, revokes. Built on `authlib` (already a dependency) with its httpx client.
- `token_service.py`: `get_valid_access_token(user_id)`. Refreshes shortly before expiry, takes a row lock, and persists the rotated token pair in the same transaction. This is the only code allowed to read or write token columns.
- `client.py`: `OuraClient(httpx.AsyncClient)`. Always sends `Authorization: Bearer` and `User-Agent`. Provides `iter_pages(path, params)` that follows `next_token`. Retries 429 using `Retry-After` and 5xx with backoff. Maps 401 to "refresh and retry once" and 403 to a clear subscription or scope error. Has a `sandbox=True` switch that changes the base path.
- `schemas.py`: Pydantic models for Oura responses (`MultiDocumentResponse[T]`, the document types, the webhook event). All fields optional where the docs show nulls.
- `endpoints.py`: a table of dataset name to path, date-param style (`date` or `datetime`), and required scope. The single source of truth for what exists.

### `ingestion/`: Oura to Postgres orchestration

- `registry.py`: ties each dataset to its endpoint, Pydantic schema, ORM model and row-mapping function. Adding a dataset means adding one entry here plus one model.
- `mappers.py`: pure functions from Oura document to ORM row (extract typed columns, keep the full `payload`).
- `backfill.py`: first-connect historical load. Walks date ranges in 1 to 3 month chunks and upserts. Resumable through `sync_cursors`. Run once per user.
- `incremental.py`: `sync_user(user_id, data_types, since)`. Fetches from the last cursor (with a small overlap window) and upserts. Used by the CLI and by the reconciliation job.
- `webhooks.py`: pure logic. `verify_signature(raw_body, headers, secret)`, event parsing, and `handle_event(event)`, which fetches `object_id` and upserts. It also creates, renews and deletes subscriptions through the Oura webhook API using client id and secret. The HTTP route stays in `api/`.
- `runner.py`: scheduling entry points (backfill all, reconcile all, renew subscriptions), driven by the CLI and cron or systemd. No scheduler dependency at first.
- Delete the empty `http_client.py`. Its job now lives in `oura/client.py`.

### `api/`: your custom REST API (FastAPI)

- `app.py`: `create_app()` factory. Registers routers, error handlers and lifespan (engine dispose).
- `deps.py`: `get_session`, `get_current_user` (resolves the user the request is about), `require_api_key` (shared secret header for your own API).
- `schemas/`: request and response Pydantic models for your API. These are separate from the ORM models and from `oura/schemas.py`, so the public contract does not shift when the DB changes.
- `routers/`
  - `health.py`: `GET /health`.
  - `oauth.py`: `GET /auth/login` redirects to Oura. `GET /auth/callback` validates `state`, exchanges the code, calls `personal_info`, upserts the user, and queues a backfill. This uses `REDIRECT_URI`.
  - `users.py`: `GET /users`, `GET /users/{id}`, `DELETE /users/{id}` (revoke the token and delete data, as the privacy policy promises).
  - `data.py`: read endpoints per dataset, e.g. `GET /users/{id}/sleep?start_date=&end_date=`, `/daily-readiness`, `/heartrate`, with limit and offset pagination.
  - `sync.py`: `POST /users/{id}/sync` triggers an incremental sync or a backfill.
  - `webhooks.py`: `GET /oura-webhook` answers the verification challenge. `POST /oura-webhook` verifies the signature, returns 200 immediately, and hands the event to `ingestion.webhooks.handle_event` as a background task.

### Dependency rule

`api` depends on `ingestion` and `db`. `ingestion` depends on `oura` and `db`. `oura` depends on `db` only inside `token_service.py`. `db` depends on nothing. No imports upward.

## Open decisions (defaults chosen; tell me if you disagree)

1. **Framework:** FastAPI, because it is async like the SQLAlchemy setup and gives Pydantic validation and OpenAPI for free.
2. **"Post data to the DB" through your REST API:** I read this as triggering syncs plus accepting user-supplied records (e.g. your own annotations), not writing back into Oura. Oura data tables stay read-only through the API. Tell me if you want writable tables.
3. **Users:** multi-user shaped (`user_id` everywhere), even though the 10-user cap means a small number in practice.
4. **Storage shape:** typed columns plus full JSONB payload per dataset. The alternative is fully typed columns for every field, which costs much more migration work for little query benefit.

## Implementation order

1. Cleanup: lazy settings, engine fix, `.env.example`, move legal files and PDFs, add dependencies.
2. `db/`: base, encrypted type, `users` model, Alembic wired to metadata, first migration.
3. `oura/`: client and auth, tested with respx and the sandbox.
4. `api/oauth.py` plus `token_service` (the first end-to-end path: log in, store tokens).
5. Datasets: models and registry entries one at a time, starting with `daily_sleep`, `sleep_periods`, `daily_readiness`, `daily_activity`. Then backfill and incremental sync.
6. `api/` read routers and `POST /sync`.
7. Webhooks: endpoint, signature check, subscription management, renewal.
8. Remaining datasets (heartrate last, since it is the largest).

## Verification

- `uv run ruff check . && uv run ty check`
- `uv run pytest`. Oura HTTP is mocked with respx, the DB is a throwaway Postgres.
- `uv run alembic upgrade head` on an empty DB, then `alembic revision --autogenerate` should produce an empty diff.
- Hit the sandbox endpoints with the real client and run a backfill for a fake user. Re-running it should produce zero new rows (idempotent upserts).
- Run `uvicorn`, complete the OAuth flow with a real account, and confirm tokens are encrypted in the DB (`psql` shows ciphertext).
- Webhook check: POST a signed event and an unsigned event to `/oura-webhook` locally (or through ngrok). Signed returns 200 and ingests, unsigned returns 401.
