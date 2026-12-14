import redis


def test_health_ok(client, db):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"db": "ok", "redis": "ok"}
    assert resp.headers["X-Request-ID"]


def test_health_redis_down(app, client, db):
    app.extensions["redis"] = redis.Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    resp = client.get("/health")
    assert resp.status_code == 503
    assert resp.get_json() == {"db": "ok", "redis": "error"}


def test_request_id_propagated(client, db):
    resp = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"


def test_error_shape_404(client):
    resp = client.get("/nope")
    assert resp.status_code == 404
    body = resp.get_json()
    assert body["error"]["code"] == "not_found"
    assert body["error"]["message"]


def test_error_shape_500(app, client):
    @app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    resp = client.get("/boom")
    assert resp.status_code == 500
    assert resp.get_json() == {"error": {"code": "internal_error", "message": "An unexpected error occurred."}}
