import logging

from fastapi import APIRouter

from app.core.errors import ConflictError


def test_liveness(make_client):
    r = make_client().get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_correlation_id_generated_and_echoed(make_client):
    client = make_client()
    assert len(client.get("/health").headers["x-correlation-id"]) == 32
    r = client.get("/health", headers={"X-Correlation-ID": "abc-123"})
    assert r.headers["x-correlation-id"] == "abc-123"


def test_oversized_correlation_id_replaced(make_client):
    r = make_client().get("/health", headers={"X-Correlation-ID": "x" * 200})
    assert len(r.headers["x-correlation-id"]) == 32


def test_readiness_503_when_database_down(make_client):
    # Nothing listens on this port; readiness must report 503, not crash.
    client = make_client(
        database_url="postgresql+psycopg://u:p@127.0.0.1:1/none", db_connect_timeout_s="1"
    )
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json()["database"] == "down"


def test_api_key_not_required_when_unset(make_client):
    assert make_client().get("/api/v1/info").status_code == 200


def test_api_key_enforced_when_set(make_client):
    client = make_client(api_key="s3cret")
    denied = client.get("/api/v1/info")
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "unauthorized"
    assert client.get("/api/v1/info", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/v1/info", headers={"X-API-Key": "s3cret"}).status_code == 200
    # Health probes stay open so orchestrators can reach them.
    assert client.get("/health").status_code == 200


def test_validation_error_envelope(make_client):
    from fastapi import FastAPI

    client = make_client()
    app: FastAPI = client.app  # type: ignore[assignment]
    router = APIRouter()

    @router.get("/t/{n}")
    def t(n: int) -> int:
        return n

    app.include_router(router)
    r = client.get("/t/notint")
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "validation_error"
    assert body["correlation_id"]


def test_app_error_and_unhandled_error_envelopes(make_client, caplog):
    client = make_client()
    router = APIRouter()

    @router.get("/conflict")
    def conflict() -> None:
        raise ConflictError("already exists", details={"id": 1})

    @router.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    client.app.include_router(router)  # type: ignore[attr-defined]
    r = client.get("/conflict")
    assert r.status_code == 409
    assert r.json()["error"]["details"] == {"id": 1}

    with caplog.at_level(logging.ERROR):
        r = client.get("/boom", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 500
    assert "secret internal detail" not in r.text  # internals never leak
    assert r.json()["error"]["code"] == "internal_error"
    # The errors that most need tracing must keep their correlation ID (and be readable by the UI).
    assert r.json()["error"]["correlation_id"] == r.headers["x-correlation-id"]
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert any("unhandled_exception" in rec.getMessage() for rec in caplog.records)
