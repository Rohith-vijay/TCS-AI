import os
from datetime import timedelta


def _db_url(raw: str) -> str:
    # Railway/Heroku style URLs -> SQLAlchemy psycopg3 driver
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw[len(prefix):]
    return raw


class Config:
    # Local quick start: SQLite file + in-process Redis/Celery ("memory://"). docker-compose sets real URLs.
    SQLALCHEMY_DATABASE_URI = _db_url(os.getenv("DATABASE_URL", "sqlite:///app.db"))
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    REDIS_URL = os.getenv("REDIS_URL", "memory://")
    LOCAL_MODE = REDIS_URL.startswith("memory://")
    # Refresh token lives in an httpOnly cookie scoped to /api/v1/auth; access token only in browser memory.
    JWT_TOKEN_LOCATION = ["headers", "cookies"]
    JWT_REFRESH_COOKIE_PATH = "/api/v1/auth"
    JWT_REFRESH_COOKIE_NAME = "refresh_token"
    JWT_COOKIE_SECURE = os.getenv("JWT_COOKIE_SECURE", "false").lower() == "true"  # true in production (HTTPS)
    JWT_COOKIE_SAMESITE = os.getenv("JWT_COOKIE_SAMESITE", "Lax")  # "None" when API and SPA are on different sites
    JWT_COOKIE_CSRF_PROTECT = True  # cookie-authenticated calls need X-CSRF-TOKEN (returned at login)
    JWT_CSRF_IN_COOKIES = False
    JWT_SESSION_COOKIE = False
    RATELIMIT_STORAGE_URI = "memory://" if REDIS_URL.startswith("memory://") else REDIS_URL
    RATELIMIT_HEADERS_ENABLED = True
    LOGIN_RATE_LIMIT = os.getenv("LOGIN_RATE_LIMIT", "10 per minute")
    # eventlet under gunicorn in Docker; threading (+ simple-websocket) for local dev and tests
    SOCKETIO_ASYNC_MODE = os.getenv("SOCKETIO_ASYNC_MODE", "threading")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-only-change-me")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=15)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=7)
    ARGON2_PARAMS: dict = {}  # argon2-cffi defaults (RFC 9106 low-memory profile)
    LOGIN_MAX_FAILURES = 5
    LOGIN_LOCK_MINUTES = 15
    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    INVITE_EXPIRES_HOURS = 72
    MAX_IMPORT_BYTES = 50 * 1024 * 1024
    MAX_CONTENT_LENGTH = MAX_IMPORT_BYTES + 1024 * 1024
    CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

    API_TITLE = "Retail Promotion Planner API"
    API_VERSION = "v1"
    OPENAPI_VERSION = "3.0.3"
    OPENAPI_URL_PREFIX = "/api/docs"
    OPENAPI_SWAGGER_UI_PATH = "/"  # Swagger UI at /api/docs/, spec at /api/docs/openapi.json
    OPENAPI_SWAGGER_UI_URL = "https://cdn.jsdelivr.net/npm/swagger-ui-dist/"

    CELERY = {
        "broker_url": REDIS_URL,
        "result_backend": None if LOCAL_MODE else REDIS_URL,
        "task_ignore_result": False,
        "timezone": "UTC",
        "enable_utc": True,
        # local mode has no worker: tasks run inline in the request
        "task_always_eager": LOCAL_MODE,
        "task_eager_propagates": False,
        "beat_schedule": {"nightly-store-graph": {"task": "planner.nightly_store_graph",
                                                  "schedule": 24 * 3600.0}},  # rebuilt nightly (beat service)
    }


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    JWT_SECRET_KEY = "test-secret-at-least-32-bytes-long!!"
    ARGON2_PARAMS = {"time_cost": 1, "memory_cost": 1024, "parallelism": 1}  # fast hashes in tests
    CELERY = {**Config.CELERY, "task_always_eager": True, "task_eager_propagates": True}
    RATELIMIT_ENABLED = False  # enabled explicitly in the rate-limit test
    RATELIMIT_STORAGE_URI = "memory://"
