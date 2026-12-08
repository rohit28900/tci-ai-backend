import json
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.main import create_app


DATABASE_URL = "postgresql+psycopg://tci:test@localhost/tci"


def test_liveness_does_not_require_database_connectivity():
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))
    with TestClient(app) as client:
        with pytest.MonkeyPatch.context() as monkeypatch:
            connect = Mock(side_effect=AssertionError("liveness attempted to access PostgreSQL"))
            monkeypatch.setattr(app.state, "engine", Mock(connect=connect))
            response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert UUID(hex=response.headers["X-Request-ID"]).version == 4


def test_readiness_checks_database(monkeypatch):
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))
    with TestClient(app) as client:
        connection = Mock(execute=AsyncMock())
        manager = MagicMock()
        manager.__aenter__.return_value = connection
        monkeypatch.setattr(app.state, "engine", Mock(connect=Mock(return_value=manager)))
        response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    statement = connection.execute.call_args.args[0]
    assert str(statement) == "SELECT 1"
    manager.__aexit__.assert_awaited_once()


def test_failed_readiness_hides_connection_diagnostics(monkeypatch, capsys):
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))
    with TestClient(app) as client:
        connect = Mock(side_effect=OperationalError(None, None, RuntimeError("private DB detail")))
        monkeypatch.setattr(app.state, "engine", Mock(connect=connect))
        response = client.get("/api/v1/health/ready?token=sensitive", headers={"X-Request-ID": "client-value"})

    assert response.status_code == 503
    payload = response.json()["error"]
    assert payload["code"] == "service_unavailable"
    assert payload["request_id"] == response.headers["X-Request-ID"]
    assert payload["request_id"] != "client-value"
    assert "private DB detail" not in response.text
    log = capsys.readouterr().err
    record = json.loads(log.strip())
    assert record["request_id"] == payload["request_id"]
    assert record["route"] == "/api/v1/health/ready"
    assert "private DB detail" not in log
    assert "sensitive" not in log


def test_production_disables_openapi_and_does_not_log_unmatched_path(capsys):
    app = create_app(Settings(app_env="production", database_url=DATABASE_URL))
    with TestClient(app) as client:
        for path in ("/docs", "/openapi.json", "/sensitive-url-value"):
            response = client.get(path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "http_404"

    assert "sensitive-url-value" not in capsys.readouterr().err


def test_unexpected_errors_hide_payload_and_diagnostics(capsys):
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))

    @app.get("/error")
    def error():
        raise RuntimeError("sensitive-value")

    with TestClient(app) as client:
        response = client.get("/error")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "sensitive-value" not in response.text
    assert "sensitive-value" not in capsys.readouterr().err


def test_validation_error_uses_stable_code_and_hides_input(capsys):
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))

    @app.get("/validate")
    def validate(count: int):
        return {"count": count}

    with TestClient(app) as client:
        response = client.get("/validate?count=private-value")

    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "invalid_request",
        "message": "The request did not pass validation.",
        "request_id": response.headers["X-Request-ID"],
    }
    assert "private-value" not in capsys.readouterr().err


def test_invalid_database_url_remains_private():
    with pytest.raises(ValidationError) as result:
        Settings(app_env="test", database_url="private string")
    assert "private string" not in str(result.value)


@pytest.mark.parametrize("environment", ["test", "production"])
def test_auto_create_is_development_only(environment):
    with pytest.raises(ValidationError, match="available only in development"):
        Settings(app_env=environment, database_url=DATABASE_URL, db_auto_create_tables=True)
