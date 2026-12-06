# StockPilot: Inventory & POS Backend API

A production-style backend for a small retail / POS system, built with **FastAPI, PostgreSQL, SQLAlchemy 2.0, Alembic and Docker**.
The focus is correctness under real conditions: **stock can never be oversold, even with concurrent cashiers**, every stock change is audited, and access is controlled with **JWT + role-based access control**.

> **My contribution:** solo project, designed and implemented end to end by me (API, data model, migrations, tests, CI, Docker, Postman suite).

## Highlights

| Area | What is implemented |
|---|---|
| **Concurrency safety** | Orders lock product rows with `SELECT ... FOR UPDATE` in sorted order (prevents lost updates *and* deadlocks). A PostgreSQL test fires 10 parallel orders at 3 units of stock: exactly 3 succeed, 7 get `409`, stock ends at `0`. |
| **Transactions** | Order creation is all-or-nothing: validate, decrement stock, write order + items + audit rows, then commit. Any failure rolls everything back (tested). |
| **Auth & RBAC** | OAuth2 password flow with JWT, bcrypt hashing, 3 roles (`admin`, `manager`, `cashier`), reusable `require_roles()` dependency. Login errors are uniform, so accounts can't be enumerated. |
| **Data integrity** | DB-level `CHECK` constraints (`stock >= 0`, `price >= 0`, `quantity > 0`), `Numeric` money (no floats), price snapshot on order lines, soft-delete for products, append-only `stock_movements` audit log. |
| **Clean architecture** | `routers` (HTTP) -> `services` (business logic) -> `models` (ORM). Domain exceptions are mapped to HTTP errors in one place; routers contain no business logic. |
| **Validation & errors** | Pydantic v2 schemas, consistent error body `{"detail", "code"}`, correct status codes (401/403/404/409/422). |
| **Production touches** | Alembic migrations, `/health` with DB check, request-ID + latency logging, background task for low-stock alerts, pagination/search/filtering, non-root Docker image with healthcheck. |
| **Testing & CI** | 23 pytest tests (SQLite for speed, PostgreSQL for the full suite), Postman/newman collection (11 requests, 18 assertions), GitHub Actions: migration up/down/drift check + tests on Postgres + Docker build. |

## Architecture

```
app/
  api/            HTTP layer: routers + dependencies (auth, RBAC, pagination)
  services/       business logic (orders, inventory, auth), framework-agnostic
  models/         SQLAlchemy 2.0 ORM models
  schemas/        Pydantic request/response models
  core/           config (env), security (JWT/bcrypt), domain exceptions
  db/             engine/session, first-admin seeding
alembic/          migrations
tests/            pytest suite
postman/          API test collection
```

## Run it

**Docker (recommended)**
```bash
docker compose up --build
# API:  http://localhost:8000      Swagger UI: http://localhost:8000/docs
# Default admin: admin@stockpilot.dev / ChangeMe12345  (override via env, see .env.example)
```

**Local**
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # point DATABASE_URL at your PostgreSQL
alembic upgrade head
uvicorn app.main:app --reload
```

## Tests
```bash
pytest                                              # fast, in-memory SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/test_db pytest   # full suite incl. concurrency test
newman run postman/StockPilot.postman_collection.json                       # API-level checks (server running)
```

## API overview

| Method | Path | Access |
|---|---|---|
| POST | `/auth/register` | public (creates a `cashier`) |
| POST | `/auth/login` | public, returns JWT |
| GET | `/users/me` | any user |
| POST / GET | `/users` | admin |
| POST / GET | `/categories` | manager+ / any user |
| POST | `/products` | manager+ |
| GET | `/products?q=&category_id=&low_stock_below=&limit=&offset=` | any user |
| GET / PATCH / DELETE | `/products/{id}` | any user / manager+ / manager+ (soft delete) |
| POST | `/products/{id}/restock` | manager+ |
| POST | `/orders` | any user (stock-safe, atomic) |
| GET | `/orders`, `/orders/{id}` | cashier: own orders; manager+: all |
| POST | `/orders/{id}/cancel` | manager+ (restores stock once) |
| GET | `/reports/sales-summary?date_from=&date_to=` | manager+ (revenue + top products via SQL aggregation) |
| GET | `/health` | public |

## Key design decisions

- **Pessimistic row locking over "check then update".** A naive `if stock >= qty: stock -= qty` races under load. Locking rows in a deterministic order is simple, correct, and deadlock-free.
- **Stock changes go through one door.** `PATCH /products` can't edit stock; only orders, cancellations and restocks can, and each writes an audit row.
- **Money is `Decimal`/`Numeric(10,2)`**, serialised as strings to avoid float drift.
- **Least privilege by default.** Public registration only ever creates cashiers.
- **Cashiers get a 404 (not 403)** for other people's orders, so order IDs don't leak.

## Possible next steps
Redis caching for product listings, refresh tokens, Nginx reverse proxy + TLS, rate limiting, Celery/RQ for heavier background jobs.
