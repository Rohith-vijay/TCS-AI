"""structlog JSON logs. Every line carries request_id (bound per request); stdlib loggers render the same way."""
import logging
import sys
import time
import uuid

import structlog
from flask import Flask, g, request

SHARED = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
]


def _extra_fields(_, __, event_dict):
    """Keep supporting logging.info(..., extra={"extra_fields": {...}}) from older call sites."""
    record = event_dict.get("_record")
    if record is not None and hasattr(record, "extra_fields"):
        event_dict.update(record.extra_fields)
    return event_dict


def configure(level: str = "INFO") -> None:
    structlog.configure(
        processors=[*SHARED, structlog.processors.StackInfoRenderer(),
                    structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[*SHARED, _extra_fields],
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.format_exc_info, structlog.processors.JSONRenderer(default=str)],
    ))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def get_logger(name: str):
    return structlog.get_logger(name)


def init_logging(app: Flask) -> None:
    configure(app.config.get("LOG_LEVEL", "INFO"))
    log = get_logger("app.request")

    @app.before_request
    def _start():
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        g.start_time = time.perf_counter()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=g.request_id)

    @app.after_request
    def _finish(response):
        response.headers["X-Request-ID"] = g.get("request_id", "")
        duration_ms = round((time.perf_counter() - g.get("start_time", time.perf_counter())) * 1000, 2)
        log.info("request", method=request.method, path=request.path, status=response.status_code,
                 duration_ms=duration_ms)
        return response

    @app.teardown_request
    def _clear(_exc):
        structlog.contextvars.clear_contextvars()
