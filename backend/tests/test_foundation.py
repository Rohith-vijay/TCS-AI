import json
import logging

from app.realtime import socketio


def test_openapi_served_under_api_docs(client):
    spec = client.get("/api/docs/openapi.json")
    assert spec.status_code == 200
    paths = spec.get_json()["paths"]
    assert "/api/v1/campaigns" in paths and "/api/v1/ai/recommendations/generate" in paths
    assert client.get("/api/docs/").status_code == 200  # Swagger UI


def _render(record) -> dict:
    return json.loads(logging.getLogger().handlers[0].format(record))


def test_logs_are_json_with_request_id(client, caplog):
    caplog.set_level(logging.INFO)
    resp = client.get("/health", headers={"X-Request-ID": "req-123"})
    assert resp.headers["X-Request-ID"] == "req-123"
    rec = [r for r in caplog.records if r.name == "app.request"][-1]
    entry = _render(rec)
    assert entry["event"] == "request" and entry["request_id"] == "req-123" and entry["path"] == "/health"
    assert entry["level"] == "info" and entry["ts"].endswith("Z")


def test_stdlib_loggers_render_through_structlog(app, caplog):
    logging.getLogger("app.test").warning("hello", extra={"extra_fields": {"k": 1}})
    entry = _render([r for r in caplog.records if r.name == "app.test"][-1])
    assert entry["event"] == "hello" and entry["k"] == 1 and entry["logger"] == "app.test"


def test_error_envelope(client):
    resp = client.get("/api/v1/products")
    assert resp.status_code == 401
    assert set(resp.get_json()["error"]) >= {"code", "message"}


def test_socketio_accepts_connection(app):
    sio = socketio.test_client(app)
    assert sio.is_connected()
    sio.disconnect()
