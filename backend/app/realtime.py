"""Socket.IO. With a Redis REDIS_URL the server uses it as message_queue, so Celery workers (separate processes)
can emit to browsers. Rooms: org:<org_id> and user:<user_id> (joined on an authenticated connect)."""
from flask import Flask
from flask_socketio import SocketIO

socketio = SocketIO()


def init_realtime(app: Flask) -> None:
    redis_url = app.config["REDIS_URL"]
    socketio.init_app(
        app,
        message_queue=None if redis_url.startswith("memory://") else redis_url,
        async_mode=app.config["SOCKETIO_ASYNC_MODE"],
        cors_allowed_origins=app.config["CORS_ORIGINS"],
        logger=False,
        engineio_logger=False,
    )
    from app import socket_events  # noqa: F401  registers connect/disconnect handlers


def org_room(org_id) -> str:
    return f"org:{org_id}"


def user_room(user_id) -> str:
    return f"user:{user_id}"


def emit(event: str, data: dict, *, org_id=None, user_id=None) -> None:
    """Emit to an org room or a user room. Never raises: real-time is best effort, the API stays the source of truth."""
    room = user_room(user_id) if user_id is not None else org_room(org_id)
    try:
        socketio.emit(event, data, to=room)
    except Exception:  # pragma: no cover - transport problems must not fail a request or task
        import logging

        logging.getLogger(__name__).exception("socket_emit_failed")
