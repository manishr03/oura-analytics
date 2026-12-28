# Oura Analytics

A personal analytics backend for Oura ring data. It does two things:

1. **Ingests** data from the Oura API v2 into PostgreSQL: a one-time historical backfill per user, incremental sync, and webhook-driven updates.
2. **Serves** your own REST API over the stored data (FastAPI, planned).

> **Status: early scaffold.** The project layout, configuration, database engine and a first model exist. The Oura client, OAuth flow, ingestion, REST API and CLI are planned but not yet implemented. [ARCHITECTURE.md](ARCHITECTURE.md) holds the review of the scaffold and the target design.

## What works today

- Settings from environment variables and `.env`, loaded lazily through `get_settings()` ([config.py](src/oura_analytics/config.py)).
- Async SQLAlchemy engine and session factory, with `get_session()` ([db/engine.py](src/oura_analytics/db/engine.py)).
- `Base` declarative class and a `TimestampMixin` ([db/base.py](src/oura_analytics/db/base.py)).
- A `User` model ([db/models/user.py](src/oura_analytics/db/models/user.py)). This is a placeholder. It stores tokens in plaintext and will be reshaped (encrypted tokens, expiry timestamp, scopes, timestamps).
- Ruff and ty configured as dev tools.

Not yet working:

- The `oura-analytics` command is a stub and does nothing.
- Alembic is installed but not wired up: `alembic.ini` still has a placeholder URL, `env.py` has `target_metadata = None`, and there are no migrations.
- No Oura client, OAuth flow, ingestion, webhook endpoints, REST API or tests.

## Requirements

- Python 3.13 or newer. `.python-version` pins 3.15.
- [uv](https://docs.astral.sh/uv/) for dependency and environment management.
- PostgreSQL.
- An Oura developer application (client ID and client secret). Oura apps are capped at 10 users until Oura approves them.

## Setup

```bash
uv sync
cp .env.example .env   # then fill in the values
```

Environment variables, read from `.env` or the process environment:

| Variable                 | Required | Description                                                                                                           |
| ------------------------ | -------- | --------------------------------------------------------------------------------------------------------------------- |
| `OURA_API_CLIENT_ID`     | yes      | Client ID of your Oura OAuth application.                                                                             |
| `OURA_API_CLIENT_SECRET` | yes      | Client secret of that application. Held as a secret value and not printed.                                            |
| `REDIRECT_URI`           | yes      | OAuth callback URL registered with Oura, for example `http://localhost:8000/auth/callback`. The route is still planned. |
| `DATABASE_URL`           | yes      | Async SQLAlchemy URL, for example `postgresql+psycopg://user:password@localhost:5432/oura`.                          |
| `DATABASE_ECHO`          | no       | `true` logs every SQL statement. Defaults to `false`.                                                                 |

`.env` is git-ignored. Never commit real credentials. Only `.env.example` is tracked.

## Development

```bash
uv run ruff check .
uv run ty check
```

Pytest and the test suite are planned (see the roadmap below) and are not yet in the dev dependencies.

## Project layout

```
oura-analytics/
├── src/oura_analytics/
│   ├── __init__.py                 CLI entry point (stub)
│   ├── config.py                   Settings and get_settings()
│   ├── db/
│   │   ├── base.py                 Base and TimestampMixin
│   │   ├── engine.py               engine, async_session_factory, get_session()
│   │   └── models/user.py          User model (placeholder)
│   └── ingestion/http_client.py    empty; to be removed (see ARCHITECTURE.md)
├── alembic/                        migration environment (no revisions yet)
├── docs/
│   ├── legal/                      privacy policy and terms of service
│   └── oura/                       Oura API v2 reference documents
├── ARCHITECTURE.md                 scaffold review and target design
├── .env.example                    documented environment variables
└── pyproject.toml                  dependencies and the oura-analytics script
```

The privacy policy and terms of service are kept in `docs/legal/`. Oura's app registration needs both hosted at a public URL.

## Database migrations

Alembic manages the schema. Once `env.py` imports the models' metadata and reads the URL from settings, the workflow will be:

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

Until then, these commands will not produce a useful migration.

## Oura API notes

These constraints shape the design. They come from Oura's API documentation, which is in `docs/oura/`.

- **OAuth2 only.** Personal access tokens are no longer accepted. The app uses the authorization code flow with PKCE (S256) and a random `state`.
- **Refresh tokens are single-use.** Each refresh returns a new refresh token and invalidates the old one, so the new pair must be saved atomically.
- **Every request needs a non-empty `User-Agent`**, or it may be rejected with 403.
- **Rate limit:** 5000 requests per 5 minutes, per token and per app. On 429, wait for `Retry-After`.
- **Pagination** uses `next_token`. Most endpoints take `start_date` and `end_date`. Heartrate and ring battery take `start_datetime` and `end_datetime`.
- **Webhooks** are the preferred way to keep data current. The signature is the uppercase hex HMAC-SHA256 of `timestamp + body`, keyed with the client secret. Verify it against the raw request bytes. Subscriptions expire and must be renewed. Webhook payloads contain only IDs, so each event triggers a fetch.
- **Sandbox endpoints** (`/v2/sandbox/usercollection/*`) return fake data without an Oura account. Use them for development and tests.
- **Sleep data** only syncs when the user opens the Oura app, and background data can arrive late. Expect gaps and nulls.

## Roadmap

The implementation order is in [ARCHITECTURE.md](ARCHITECTURE.md#implementation-order):

1. Cleanup: lazy settings, engine fix, `.env.example`, legal files, dependencies.
2. Database: base, encrypted token type, `users` model, Alembic wired to metadata, first migration.
3. Oura client and auth, tested with mocked HTTP and the sandbox.
4. OAuth routes and token service, the first end-to-end path.
5. Datasets, starting with daily sleep, sleep periods, readiness and activity, then backfill and incremental sync.
6. Read endpoints and manual sync.
7. Webhooks: endpoint, signature check, subscription management and renewal.
8. Remaining datasets, with heartrate last because it is the largest.
