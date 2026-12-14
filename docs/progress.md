# Upgrade progress: AI Retail Promotion Planner (real-time SaaS)

Resume from the first unticked phase. Each phase is ticked only after its checks pass, then committed.

- [x] Phase 1 - Foundation: Socket.IO + Redis queue, structlog JSON logs with request_id, OpenAPI at /api/docs, /health, error format, gunicorn eventlet, Docker (api, worker, beat, frontend)
- [x] Phase 2 - Data model: Job (progress), Notification, StoreGraph, Forecast bands, campaign states, PolicyConfig scopes, migration
- [x] Phase 3 - Security: refresh in httpOnly cookie, access in memory, Flask-Limiter on login, require_roles everywhere, tenant isolation tests
- [x] Phase 4 - Retail data + imports: CRUD, imports as Jobs with progress, seed (festive peak, real lat/lng, default password demo123)
- [x] Phase 5 - AI engine: silhouette KMeans, XGBoost forecast + backtest + quantiles, log-log uplift, mlxtend affinity, NetworkX store graph (beat), segment-aware recommendations with full reason codes, < 60 s
- [ ] Phase 6 - Campaign workflow: 10 states, transition table, overlap on submit, inventory + finance routing, reservations, control group, export, results vs control
- [ ] Phase 7 - Real-time: Socket.IO JWT auth, org/user rooms, job:progress/job:done, notification:new, inventory:changed; useSocket, live progress, bell, toasts
- [ ] Phase 8 - Premium frontend: theme (light/dark, Inter + Space Grotesk, indigo/emerald/amber/rose), collapsible nav, top bar, motion, skeletons, KPI counters, empty states, store map, store graph
- [ ] Phase 9 - Hardening: full pytest + frontend tests + build, docker-compose config check, README, run both servers (phase 9 text was cut off in the request; defined here)
