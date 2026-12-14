# CLAUDE.md - Retail Promotion Planner

## Product
Multi-tenant B2B tool. Recommends promotions (product x customer segment x store x discount)
that are feasible on stock, margin and budget. Humans approve campaigns.
Full spec: docs/spec.md. Read ONLY the sections a task names.

## Stack
- backend/: Python 3.12, Flask 3 app factory + Blueprints, SQLAlchemy 2, Flask-Migrate,
  Flask-Smorest + Marshmallow, Flask-JWT-Extended, Celery + Redis, PostgreSQL 16
  (SQLite only for local quick start)
- backend/app/ai/: pandas, scikit-learn, XGBoost, mlxtend, NetworkX, OR-Tools.
  No Flask imports inside app/ai; functions take DataFrames + dicts, return DataFrames/dicts.
- frontend/: React 18, Vite, TypeScript, MUI, TanStack Query, React Router,
  Recharts, React Flow, React-Leaflet
- Deploy: frontend on Render (static site); API, Celery worker, Postgres, Redis on Railway

## Layout
backend/app/<module>/ routes.py schemas.py services.py models.py
modules: common auth organizations products inventory customers sales campaigns analytics ai
Routes stay thin; business logic lives in services.py.

## Hard rules
1. Tenant isolation: organization_id comes from the JWT via common/tenant.py.
   Every tenant-table query is filtered by it. Never trust organization_id from the request.
2. Roles checked on the backend with @require_roles(...).
   Roles: admin, marketing, inventory, finance, store, analyst. Store users see assigned stores only.
3. Important writes go to AuditLog via common/audit.py.
4. Any value that may be predicted carries value_kind: actual | forecast | estimate | synthetic.
5. Money = Decimal / NUMERIC(12,2). Timestamps UTC.
6. Lists are paginated (page, page_size <= 100).
7. Slow work (imports, training, recommendation runs) = Celery task; API returns a job id.

## Commands
- docker compose up -d
- cd backend && pytest -q
- flask db migrate -m "msg" && flask db upgrade
- cd frontend && npm run dev | npm test | npm run build

## How to work (token budget)
- Read only the files and spec sections the task names. Do not scan the whole repo.
- No explanations. Finish with a 3-line note: what changed, how to test, open issues.
- Edit files in place;
- never reprint unchanged files.
- Write tests with each feature, run them, stop when the "Done when" checks pass.
- If the spec is unclear, choose the simplest option and add one line to docs/decisions.md.
