import logging

from flask import current_app
from sqlalchemy import text

from app.extensions import db

log = logging.getLogger(__name__)


def _check_db() -> str:
    try:
        db.session.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        log.exception("health_db_failed")
        db.session.rollback()
        return "error"


def _check_redis() -> str:
    try:
        current_app.extensions["redis"].ping()
        return "ok"
    except Exception:
        log.exception("health_redis_failed")
        return "error"


def health_status() -> dict:
    return {"db": _check_db(), "redis": _check_redis()}
