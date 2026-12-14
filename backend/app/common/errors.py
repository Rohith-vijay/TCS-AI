import logging

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from app.extensions import db

log = logging.getLogger(__name__)


def _code(name: str) -> str:
    return name.lower().replace(" ", "_").replace("'", "")


def handle_error(exc: Exception):
    try:
        db.session.rollback()  # never leave half-applied changes in the session after an error
    except Exception:
        log.exception("rollback_failed")
    if isinstance(exc, HTTPException):
        status = exc.code or 500
        body = {"code": _code(exc.name), "message": exc.description}
        # flask-smorest / webargs validation errors carry field messages here
        messages = (getattr(exc, "data", None) or {}).get("messages")
        if messages:
            body["details"] = messages
    else:
        log.exception("unhandled_error")
        status = 500
        body = {"code": "internal_error", "message": "An unexpected error occurred."}
    return jsonify({"error": body}), status


def register_error_handlers(app: Flask) -> None:
    # Registered after api.init_app so it replaces flask-smorest's HTTPException handler.
    app.register_error_handler(HTTPException, handle_error)
    app.register_error_handler(Exception, handle_error)
