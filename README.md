<<<<<<< HEAD
# AI Retail Promotion Planner

Multi-tenant promotion planner: forecasts demand, estimates promo uplift, checks stock/margin/budget
feasibility, optimizes discounts with OR-Tools CP-SAT, and routes campaigns through approval with stock reservation.

## Local quick start (SQLite, no Docker)

```bash
# backend (Python 3.11+)
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Linux/mac: .venv/bin/pip
export FLASK_APP=app:create_app JWT_SECRET_KEY=local-dev-secret-key-change-me-0123456789
python -m flask db upgrade
DEMO_PASSWORD='Demo-Pass-2026' python -m scripts.seed_demo --reset     # ~1 min
python -m flask run --port 5000

# frontend (second terminal)
cd frontend && npm install && npm run dev                              # http://localhost:5173
```

With no REDIS_URL set the API uses in-process Redis and runs Celery tasks inline (single process).
Full stack with Postgres, Redis and a Celery worker: `docker compose up -d`.

Demo logins: `admin|marketing|inventory|finance|store|analyst@demo-retail.example` (+ `admin@other-retail.example`),
password = the DEMO_PASSWORD used for the seed.

## What's in the app
- **Dashboard**: revenue, units, 4-week forecast, stock and campaign status; every number is labelled actual / synthetic / forecast / estimate.
- **Planner**: pick an objective (clear excess, grow revenue, protect margin), budget, dates and stores; the AI forecasts demand,
  estimates uplift, checks stock/margin/policy with reason codes and runs a CP-SAT optimizer within the budget. Create a campaign from the picks.
- **Campaigns**: draft -> submitted -> approved/rejected -> completed. Approval re-checks and reserves stock, blocks overlapping campaigns,
  and requires finance above the policy threshold. Approved/completed campaigns show actual vs expected performance.
- **Forecast explorer**: 26 weeks of history, 4-week forecast and discount scenarios for any store x product.
- **Customer segments**: RFM + category share, KMeans (k = 4), re-runnable.
- **Inventory, Products, Import (CSV + templates + rejected rows), Data quality, Settings** (policy versions, users and invites).

## Tests
`cd backend && python -m pytest -q` · `cd frontend && npm test && npm run build`
=======
# Retail Promotion Planner (TCS-AI)

**AI-Driven Personalized Promotion and Inventory Alignment Planner.** Retail / E-commerce, Problem Statement 3.

A multi-tenant B2B web app that recommends retail promotions (**product × customer segment × store × discount**) only when **stock, margin and budget make them feasible**, explains each recommendation, and sends every campaign through **human approval**.

> Promotions that marketing wants, inventory can support, and finance can approve, explained on one screen.

---

## Contents

- [Project status](#project-status)
- [The problem](#the-problem)
- [The solution](#the-solution)
- [Users and roles](#users-and-roles)
- [Architecture](#architecture)
- [Tech stack and why](#tech-stack-and-why)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Demo data and logins](#demo-data-and-logins)
- [API overview](#api-overview)
- [Data model](#data-model)
- [AI and ML design](#ai-and-ml-design)
- [Guardrails](#guardrails)
- [Security and multi-tenancy](#security-and-multi-tenancy)
- [Testing](#testing)
- [Known issues](#known-issues)
- [Roadmap](#roadmap)
- [Development conventions](#development-conventions)

---

## Project status

| Area | Status |
| --- | --- |
| Platform: auth, roles, tenancy, audit log, health, structured logging | ✅ Built and tested |
| Retail data: regions, stores, categories, products, inventory, customers, sales | ✅ Built and tested |
| CSV imports as background jobs, rejected-row reports, data-quality endpoint | ✅ Built (see [known issues](#known-issues)) |
| Deterministic synthetic demo data with known promotion effects | ✅ Built |
| Database tables for forecasts, segments, recommendations, campaigns, policies | ✅ Schema only |
| AI layer: forecasting, uplift, segmentation, affinity, optimisation | 🔜 Planned |
| Campaign workflow API (draft → approval → active → completed) | 🔜 Planned |
| Frontend planning screens (currently an API health page) | 🔜 Planned |

Phases P1–P7 are complete. Every design decision is recorded in [`docs/decisions.md`](docs/decisions.md).

---

## The problem

Retailers often run promotions without aligning **customer preference, inventory availability, local demand and margin targets**. Marketing, merchandising and store operations work from separate reports, so nobody has a shared view of whether a campaign is ready. The results:

- discounts on **low-stock items**, causing stockouts and unhappy customers
- **missed opportunities** on high-demand products
- discounts that **cut margin without building loyalty**
- **excess inventory** that is never cleared, and wasted marketing spend

Plans based only on historical sales and broad segments miss changing customer behaviour and regional differences.

## The solution

A decision-support workspace that connects customer behaviour, inventory, demand signals, campaign history and margin rules:

1. **Ingest** retail data (CSV imports or API) and report data-quality problems.
2. **Predict** baseline demand and the extra demand a discount creates (planned).
3. **Segment** customers by buying behaviour and link segments to the stores they visit (planned).
4. **Check feasibility** with rules: stock, margin floor, discount cap, budget, missing data (planned).
5. **Optimise** the set of offers under shared budget and stock limits (planned).
6. **Explain** each recommendation from its stored inputs, and show blocked offers with the reason.
7. **Approve**: marketing, then finance above policy thresholds. Approved campaigns reserve stock.
8. **Measure** real uplift against holdout control stores.

### Product principles

- **Human in the loop.** The system recommends; people approve. Nothing launches automatically.
- **Feasibility before ranking.** An offer that would cause a stockout or break the margin floor is never shown as recommended.
- **Honest numbers.** Every value that can be predicted carries `value_kind`: `actual | forecast | estimate | synthetic`.
- **Reproducible.** Every recommendation stores its input snapshot, policy version and model run.

---

## Users and roles

| Role | Responsibility | Access |
| --- | --- | --- |
| `admin` | Organization setup, regions, stores, users, invites | Everything in their organization |
| `marketing` | Plans campaigns, reviews recommendations | Products, customers, campaigns |
| `inventory` | Stock, reorder levels, product catalog | Products and inventory (write) |
| `finance` | Reviews discount depth and budget; second approver | Campaign economics |
| `store` | Sees campaigns and stock for their own stores | Assigned stores only; no customer data |
| `analyst` | Imports sales, studies forecasts and outcomes | Sales, analytics, customers (read) |

Roles are checked on the backend with `@require_roles(...)`. `admin` is not implied and must be listed explicitly.

---

## Architecture

```mermaid
flowchart LR
    FE["React frontend<br/>Vite · TypeScript · MUI<br/>TanStack Query"] -- "REST + JWT" --> API["Flask API<br/>gunicorn · Blueprints<br/>tenant scoping"]
    API -- SQLAlchemy --> PG[("PostgreSQL 16<br/>system of record")]
    API -- enqueue --> R[("Redis<br/>Celery broker<br/>token blocklist")]
    R -- jobs --> W["Celery worker<br/>CSV imports<br/>model runs (planned)"]
    W -- read/write --> PG
    W -. calls .-> AI["app/ai (planned)<br/>pandas · scikit-learn · XGBoost<br/>mlxtend · NetworkX · OR-Tools"]
```

- **Modular monolith.** One deployable backend split into modules with clear boundaries: `common`, `auth`, `organizations`, `products`, `inventory`, `customers`, `sales`, `imports`, `analytics`, `campaigns`, `ai`.
- **Slow work never runs in a request.** Imports, training and recommendation runs are Celery tasks. The API returns `202 {job_id}` and the client polls.
- **`app/ai` has no Flask imports.** Functions take DataFrames and dicts and return DataFrames and dicts, so the AI layer can become its own service later without a rewrite.
- **Hosting plan:** frontend on Render (static site); API, Celery worker, Postgres and Redis on Railway.

---

## Tech stack and why

| Layer | Choice | Why | Alternatives considered |
| --- | --- | --- | --- |
| Web framework | Flask 3, app factory + Blueprints | The ML stack is Python, so one language; light and explicit; a fresh app per test | Django (heavier), FastAPI (async not needed), Spring Boot (would split API and ML) |
| API docs and validation | Flask-Smorest + Marshmallow | OpenAPI/Swagger and validation from the same schemas | Hand-written OpenAPI |
| ORM and migrations | SQLAlchemy 2 + Alembic (Flask-Migrate) | Typed models, portable, versioned schema | Raw SQL |
| Database | PostgreSQL 16 (SQLite only for quick local runs and tests) | Concurrent writes from API and workers, exact NUMERIC money, COPY bulk loads | SQLite (one writer), MongoDB (relational data) |
| Jobs | Celery + Redis | Long imports and model runs with retries, off the request path | RQ, in-process threads |
| Auth | Flask-JWT-Extended, Argon2 | Stateless tokens carry org, role and stores; memory-hard password hashing | Server sessions, bcrypt |
| Frontend | React 18, Vite, TypeScript, MUI, TanStack Query, React Router | Typed UI, fast dev server, ready accessible components, server-state caching | Next.js (SSR not needed) |
| Charts and maps (planned) | Recharts, React Flow, React-Leaflet | Business charts, store graphs, store maps | D3 directly |
| ML (planned) | pandas, scikit-learn, XGBoost, mlxtend, NetworkX, OR-Tools | Standard, explainable tools for tabular forecasting, clustering, basket analysis, graphs, constrained optimisation | Deep learning (overkill for this data, harder to explain) |
| Packaging | Docker Compose | Whole system with one command | Manual installs |

---

## Repository layout

```
TCS-AI/
├── backend/
│   ├── app/
│   │   ├── __init__.py          # app factory: create_app()
│   │   ├── config.py            # Config / TestConfig (env-driven)
│   │   ├── celery_app.py        # Celery bound to the Flask app context
│   │   ├── extensions.py        # db, migrate, jwt, api, cors
│   │   ├── models.py            # imports every model so Alembic sees all tables
│   │   ├── common/              # tenant scoping, permissions, audit, errors, logging, pagination, types
│   │   ├── auth/                # register, login, refresh, logout, invites, lockout
│   │   ├── organizations/       # organization, regions, stores, users
│   │   ├── products/            # categories, products
│   │   ├── inventory/           # stock balances, adjustments, stock movement ledger
│   │   ├── customers/           # customers, segments, segment-store presence
│   │   ├── sales/               # sales, sale items, sales_daily aggregate
│   │   ├── imports/             # CSV import jobs (Celery), rejected rows, templates
│   │   ├── analytics/           # data-quality report, model runs, forecasts
│   │   └── campaigns/           # policy configs, recommendations, campaigns, approvals (schema)
│   ├── migrations/              # Alembic migrations
│   ├── scripts/seed_demo.py     # deterministic synthetic demo data
│   ├── tests/                   # pytest suite
│   ├── make_celery.py           # worker entry point
│   ├── wsgi.py                  # gunicorn entry point
│   └── requirements.txt
├── frontend/                    # React + Vite + TypeScript
├── data/demo/                   # CSV copy of the demo dataset
├── docs/decisions.md            # decision log (P1–P7)
├── docker-compose.yml           # postgres, redis, api, worker, frontend
├── .env.example
└── CLAUDE.md                    # project rules for AI-assisted development
```

Each backend module follows the same layout: `routes.py` (HTTP only) → `schemas.py` (validation) → `services.py` (business logic, transactions, audit) → `models.py` (tables).

---

## Getting started

### Prerequisites

- **Docker Desktop** (recommended), or
- Python 3.12+, Node 20+, PostgreSQL 16 and Redis 7 for a manual setup
- About 3 GB of free disk space for the Docker images

### Run with Docker Compose (recommended)

```bash
git clone https://github.com/rohith-vijay/TCS-AI.git
cd TCS-AI
cp .env.example .env               # Windows: copy .env.example .env
# edit .env: set DEMO_PASSWORD (12+ characters) and JWT_SECRET_KEY

docker compose up -d --build       # postgres, redis, api, worker, frontend
docker compose exec -e DEMO_PASSWORD=YourDemoPassword123 api python -m scripts.seed_demo --reset --no-csv
```

The API container runs `flask db upgrade` on start. Docker Compose does not pass `DEMO_PASSWORD` into the API container, so the seed command passes it with `-e`.

| URL | What |
| --- | --- |
| http://localhost:5173 | Frontend (currently shows API, database and Redis health) |
| http://localhost:5000/api/docs/swagger | Swagger UI: try every endpoint |
| http://localhost:5000/health | Health check (`{"db":"ok","redis":"ok"}`, 503 if either is down) |

Stop with `docker compose down` (data is kept in the `pgdata` volume; add `-v` to wipe it).

### Run without Docker

```bash
# 1. Start PostgreSQL 16 and Redis 7 locally, create database "promo"

# 2. Backend
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg://promo:promo@localhost:5432/promo
export REDIS_URL=redis://localhost:6379/0
export JWT_SECRET_KEY=change-me-to-a-long-random-string
export FLASK_APP=app:create_app
flask db upgrade
DEMO_PASSWORD='YourDemoPassword123' python -m scripts.seed_demo --reset
gunicorn -b 0.0.0.0:5000 -w 2 wsgi:app              # terminal 1
celery -A make_celery worker -l info                # terminal 2

# 3. Frontend
cd ../frontend
npm ci
VITE_API_URL=http://localhost:5000 npm run dev      # terminal 3
```

Without `DATABASE_URL` the backend falls back to `sqlite:///local.db`, which is fine for a quick look but not for running the worker alongside the API.

### Environment variables

| Variable | Used by | Default / example |
| --- | --- | --- |
| `DATABASE_URL` | api, worker | `postgresql+psycopg://promo:promo@localhost:5432/promo` (`postgres://` URLs are converted) |
| `REDIS_URL` | api, worker | `redis://localhost:6379/0` |
| `JWT_SECRET_KEY` | api | must be a long random string in any shared environment |
| `CORS_ORIGINS` | api | `http://localhost:5173` (comma-separated) |
| `FRONTEND_URL` | api | `http://localhost:5173` (used in invite links) |
| `LOG_LEVEL` | api, worker | `INFO` |
| `DEMO_PASSWORD` | seed script | 12+ characters, used for every demo user |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | docker compose | `promo` / `promo` / `promo` |
| `VITE_API_URL` | frontend | `http://localhost:5000` |

---

## Demo data and logins

`scripts/seed_demo.py` builds a deterministic dataset (seed 42) in about 35 seconds on PostgreSQL:

| What | Amount |
| --- | --- |
| Organization "Demo Retail" | 3 regions, 12 stores in real Indian cities (lat/lng, timezone) |
| Catalog | 8 categories, 300 products |
| Customers | 5,000 (loyalty tier, age band, preferred channel, home store; no PII) |
| Daily sales (`sales_daily`) | 104 weeks, ~1.16M rows |
| Raw transactions | last 28 days: ~30.5k sales, ~91.5k line items |
| Past promotions | 20 completed campaigns with holdout control stores |
| Organization "Other Retail" | tiny, for tenant-isolation demos |

**Patterns:** weekly cycle, Oct–Nov festive peak, Jan–Feb end-of-season dip, summer lift for cold categories.

**Planted problems** (so the data-quality checks and AI have something to find): ~3% products without cost, ~6% inventory stale for 7+ days, slow movers with 90+ days of cover, stockout days on popular items.

**Ground truth for the AI.** Promotion lift is generated as `(1 − discount)^(−elasticity) × noise(0.9–1.1)`, and the true elasticity and lift of every promotion are saved to `data/demo/promotions_ground_truth.csv`. An uplift model can be checked directly against these known answers.

**Logins** (password = your `DEMO_PASSWORD`):

| Email | Role |
| --- | --- |
| `admin@demo-retail.example` | admin |
| `marketing@demo-retail.example` | marketing |
| `inventory@demo-retail.example` | inventory |
| `finance@demo-retail.example` | finance |
| `store@demo-retail.example` | store (2 assigned stores) |
| `analyst@demo-retail.example` | analyst |
| `admin@other-retail.example`, `store@other-retail.example` | the second organization |

Seed options: `--reset`, `--end-date YYYY-MM-DD`, `--weeks N`, `--products N`, `--customers N`, `--no-csv`.

---

## API overview

All endpoints except `/health` and login/register need `Authorization: Bearer <access_token>`. Full, interactive docs: `/api/docs/swagger`.

| Area | Endpoints |
| --- | --- |
| Health | `GET /health` |
| Auth | `POST /api/v1/auth/register` · `login` · `refresh` · `logout` · `accept-invite` · `GET /api/v1/auth/me` |
| Organization | `GET, PATCH /api/v1/organizations/me` |
| Regions | `GET, POST /api/v1/regions` · `GET, PATCH, DELETE /api/v1/regions/{id}` |
| Stores | `GET, POST /api/v1/stores` · `GET, PATCH, DELETE /api/v1/stores/{id}` |
| Users | `POST /api/v1/users/invite` · `PATCH /api/v1/users/{id}` |
| Categories | `GET, POST /api/v1/categories` · `GET, PATCH, DELETE /api/v1/categories/{id}` |
| Products | `GET, POST /api/v1/products` · `GET, PATCH, DELETE /api/v1/products/{id}` |
| Inventory | `GET, POST /api/v1/inventory` · `GET, PATCH, DELETE /api/v1/inventory/{id}` · `POST /api/v1/inventory/adjustments` |
| Customers | `GET, POST /api/v1/customers` · `GET, PATCH, DELETE /api/v1/customers/{id}` |
| Imports | `POST /api/v1/imports/{kind}` · `GET /api/v1/imports/{job_id}` · `GET /api/v1/imports/{job_id}/rejected.csv` · `GET /api/v1/imports/templates/{kind}.csv` |
| Data quality | `GET /api/v1/data-quality` |
| Planned | `/api/v1/ai/segments/run`, `/ai/forecasts/run`, `/ai/recommendations/generate`, `/ai/recommendations`, `/api/v1/campaigns` (+ submit, approve, reject) |

Import kinds: `products`, `inventory`, `customers`, `sales`, `stores`.

**Conventions**

- Errors: `{"error": {"code", "message", "details?"}}`.
- Lists are paginated: `?page=1&page_size=50` (max 100) → `{"items", "page", "page_size", "total"}`.
- Money is sent and returned as 2-decimal strings (`"12.50"`); stored as `NUMERIC(12,2)`.
- Timestamps are UTC ISO-8601.
- Every response echoes `X-Request-ID` (sent or generated), and every log line carries it.

Quick try:

```bash
TOKEN=$(curl -s -X POST localhost:5000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@demo-retail.example","password":"YourDemoPassword123"}' | jq -r .access_token)

curl -s localhost:5000/api/v1/products?page_size=5 -H "Authorization: Bearer $TOKEN" | jq
curl -s localhost:5000/api/v1/data-quality -H "Authorization: Bearer $TOKEN" | jq
```

---

## Data model

| Group | Tables | Notes |
| --- | --- | --- |
| Tenancy | `organizations`, `users`, `regions`, `stores` | Stores carry lat/lng and timezone |
| Catalog | `categories` (with parent), `products` | Cost and price nullable; missing values flagged by data quality |
| Stock | `inventory`, `stock_movements` | Current balance + append-only ledger (`reason`, `qty_delta`, `on_hand_after`) |
| Customers | `customers`, `segments`, `segment_memberships`, `segment_store_presence` | No PII columns; segment reach per store |
| Sales | `sales`, `sale_items`, `sales_daily` | `sales_daily` = store × product × day with `is_promo`, `discount_pct`, `was_out_of_stock`: the training table |
| AI outputs | `model_runs`, `forecasts` | Forecast `scenario` (baseline/promo), `discount_pct`, lower/upper bounds |
| Planning | `policy_configs`, `recommendations`, `campaigns`, `campaign_items`, `campaign_approvals` | Versioned policies; recommendation `input_snapshot` + `policy_version` + `model_run_id`; campaign `control_group`, item `reserved_qty` |
| Platform | `audit_logs`, `notifications`, `import_jobs`, `import_rejected_rows` | |

Every tenant table uses `TenantMixin`: UUID `id`, indexed `organization_id`, `created_at`, `updated_at`.

**Key design choices**

- **`sales_daily` with promo and stockout flags.** Promo days would otherwise inflate the baseline forecast, and zero sales on an empty shelf would be read as zero demand.
- **Versioned `policy_configs`.** Margin floor, max discount, safety buffer and finance-review thresholds at organization, category or product scope. A change inserts `version + 1`; rows are never edited, so past decisions stay explainable.
- **`input_snapshot` on recommendations.** Stock and forecasts change daily; the snapshot answers "why was this recommended?" later.
- **Enums as `VARCHAR` + `CHECK`.** Portable between SQLite and Postgres, and adding a value needs no `ALTER TYPE`.

---

## AI and ML design

> **Status: planned.** The data foundation is built for it; the models are the next phase.

**Rule:** use AI only where prediction, pattern-finding or language is needed. Anything that must always be correct (stock limits, margin floors, approvals, tenancy) is deterministic code.

| Step | Approach | Why |
| --- | --- | --- |
| Baseline demand forecast | Seasonal-naive baseline; XGBoost on lags, rolling means, calendar, festival, price, promo flags, only if it beats the baseline | Explainable, strong on tabular data; a model must earn its place |
| Promotion uplift | Category price elasticity: `lift(d) = (1 − d)^(−ε)`, estimated by log-log regression on promo days | Without uplift, the stock check would compare stock with normal demand and miss the promo spike |
| Customer segments | RFM + category share, standardised, K-Means, k by silhouette score | Behaviour-based personalisation; segments with business names |
| Product affinity | Association rules (mlxtend FP-Growth): support, confidence, lift | Bundles, halo and cannibalisation effects |
| Store relationships | NetworkX graph of stores by demand similarity / proximity; communities | Share signal across similar stores; suggest stock transfer instead of a discount |
| Feasibility | **Rules, no AI** | Must be 100% reliable and auditable |
| Offer selection | OR-Tools optimisation, objective set by campaign goal (clear stock / grow revenue) | Offers share one budget and one stock pool; greedy picks can break shared limits |
| Explanations | Templates from `input_snapshot`; optional LLM wording, validated so every number exists in the inputs | No invented numbers |

**Feasibility constraints** (defaults from `policy_configs`):

```
promo_units ≤ (on_hand − reserved) × (1 − safety_buffer)
margin_after_discount ≥ min_margin_pct
discount ≤ max_discount_pct
price, cost and stock all present
Σ campaign spend ≤ budget
```

**Evaluation plan**

- Forecast: time-based backtests (never random splits); WAPE against seasonal-naive. MAPE is avoided because most store-product days sell about 1 unit.
- Uplift: compare estimated elasticity with the true values in `promotions_ground_truth.csv`; in real use, promoted stores minus holdout stores.
- Recommender: 100% of shown offers pass feasibility; adoption rate of recommendations.
- Segments: silhouette score plus a business review.

---

## Guardrails

| Guardrail | Enforcement | Status |
| --- | --- | --- |
| Tenants can't see each other's data | Org id only from JWT; `scoped()` on every query; 404 on foreign ids | ✅ |
| Users act only within their role | `@require_roles` on every route | ✅ |
| Stock never below zero or below reserved | Guarded single `UPDATE` + DB `CHECK`; 409 otherwise | ✅ |
| Every stock change traceable | `StockMovement` + `AuditLog` in one transaction | ✅ |
| No PII stored or imported | No PII columns; PII-looking keys/columns rejected | ✅ |
| Predictions never shown as facts | `value_kind` on every predicted value | ✅ schema |
| No promotion that causes a stockout | Promo demand × safety buffer ≤ available stock | 🔜 |
| Margin floor, discount cap, budget | Versioned policies; blocked with reason | 🔜 |
| Missing data never guessed | Blocked as "missing data"; shown in data-quality report | ✅ report, 🔜 block |
| Explanations never invent numbers | Templates; any LLM output validated against inputs | 🔜 |
| A person approves every campaign | Approval stages; finance review above thresholds | 🔜 (schema ready) |
| No discriminatory targeting | Segments from purchase behaviour only; no individual pricing | 🔜 policy |

---

## Security and multi-tenancy

- **Shared database, tenant column.** `common/tenant.py` reads `org_id`, `role` and `store_ids` from the verified JWT; `scoped(Model)` always filters by organization, and for `store` users by assigned stores. Another tenant's id returns **404**.
- **Passwords:** Argon2. **Tokens:** access 15 min, refresh 7 days; role/store changes apply on the next access token; deactivation blocks login and refresh immediately.
- **Lockout:** 5th failed login locks for 15 min (423). Unknown email and wrong password return the same 401.
- **Logout** uses a Redis blocklist that **fails closed**: if Redis is unreachable, tokens are treated as revoked.
- **Invites:** random 32-byte token, only its SHA-256 stored, 72 h expiry, single use.
- **Safety rules:** the last active admin can't be demoted or deactivated; a store user needs at least one store.
- **Privacy:** customers have no name/phone/address; delete is a hard erasure (sales keep `customer_id = NULL`); marketing consent stored with timestamp.
- **Audit:** important writes go to `audit_logs` with actor, before/after, request id and IP.

---

## Testing

```bash
cd backend && pytest -q          # 158 tests, ~30 s (SQLite in memory, fakeredis, Celery eager)
cd frontend && npm test          # vitest
```

| Suite | Covers |
| --- | --- |
| `test_organizations.py` | stores, regions, users, invites, last-admin rules |
| `test_imports.py` | CSV validation, rejected rows, idempotency, sales grouping |
| `test_auth.py` | login, lockout, refresh, logout, fail-closed blocklist, invites |
| `test_inventory.py` | adjustments, negative-stock refusal, movement ledger |
| `test_customers.py` | PII rejection, consent, erasure |
| `test_products.py` | catalog rules, money format, referenced deletes |
| `test_tenant_permissions.py` | cross-tenant 404s, role checks |
| `test_seed_demo.py` | determinism and CSV consistency |
| `test_health.py`, `test_models.py`, `test_migrations.py` | health 503, constraints, migrations match models |

Last full verification (14 Dec 2026): 158/158 tests pass; migrations apply on PostgreSQL 16; seed loads in ~35 s; 21/21 live end-to-end API checks pass with a real Celery worker (after the worker fix below).

---

## Known issues

| Issue | Effect | Fix |
| --- | --- | --- |
| The Celery worker never imports `app.imports.tasks` | With Docker Compose every CSV import stays `queued` (`KeyError: 'imports.run'` in the worker log). Tests miss it because Celery runs eagerly in-process | In `backend/app/celery_app.py`, after `config_from_object(...)`: `celery.conf.imports = ("app.imports.tasks",)`. Add one integration test with a real worker |
| `forecasts` unique key excludes `discount_pct` | Promo forecasts at 10% and 20% for the same day can't both be stored in one run | Add `discount_pct` to the unique constraint |
| `campaign_items` unique key includes nullable `segment_id` | Postgres treats NULLs as distinct, so duplicate store-wide items are possible | `NULLS NOT DISTINCT` (PG 15+) or a partial unique index |
| `recommendations.status` has no blocked state | Blocked offers and their reasons can't be stored | Add `infeasible` status + `block_reason` |
| Only 28 days of customer-level transactions in the seed | RFM segmentation sees a thin window | Seed longer customer history or a customer × category × month table |
| Uploaded CSVs stored in Postgres (`bytea`, ≤ 50 MB) | Database and backup bloat | Object storage, or delete after processing |
| Invite links are written to logs | Live tokens in logs | Add an email provider |
| `DEMO_PASSWORD` not passed to the API container by compose | Seeding inside the container needs `-e DEMO_PASSWORD=…` | Add it to `x-backend-env` |

---

## Roadmap

1. Fix the schema and worker issues above.
2. `app/ai`: baseline forecast → uplift (validated against ground truth) → segments → feasibility → optimiser.
3. Recommendation Celery job and campaign service: approval stages, re-check at approval, stock reservation, overlap checks.
4. Frontend: login, recommendation board, offer detail with explanation, blocked offers, campaign and approval queue, data-quality view.
5. Post-campaign measurement against holdout stores; feed measured uplift back into the models.
6. Deploy: Render (frontend) and Railway (API, worker, Postgres, Redis).

---

## Development conventions

From [`CLAUDE.md`](CLAUDE.md):

1. **Tenant isolation:** `organization_id` comes from the JWT via `common/tenant.py`; every tenant query is filtered by it.
2. **Roles** are checked on the backend with `@require_roles(...)`.
3. **Important writes** go to `AuditLog` via `common/audit.py`.
4. **Predicted values** carry `value_kind`: `actual | forecast | estimate | synthetic`.
5. **Money** is `Decimal` / `NUMERIC(12,2)`; **timestamps** are UTC.
6. **Lists** are paginated (`page_size ≤ 100`).
7. **Slow work** is a Celery task; the API returns a job id.

Other habits: routes stay thin and logic lives in `services.py`; write tests with each feature; when the spec is unclear, choose the simplest option and add one line to [`docs/decisions.md`](docs/decisions.md).

```bash
flask db migrate -m "message" && flask db upgrade   # schema change
cd frontend && npm run build                        # type-check + production build
```
>>>>>>> eaccaff80536c1b4e9afcd397e788f74e737103c
