import httpx
import pytest
from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings


def _client() -> TestClient:
    return TestClient(create_app(Settings()))


def _preflight(origin: str) -> httpx.Response:
    return _client().options(
        "/api/v1/collections",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )


def test_preflight_from_localhost_3000_succeeds() -> None:
    r = _preflight("http://localhost:3000")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_preflight_from_foreign_origin_gets_no_acao() -> None:
    r = _preflight("http://evil.example")
    assert "access-control-allow-origin" not in r.headers


def test_cors_origins_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_CORS_ORIGINS", '["http://app.example"]')
    assert Settings().cors_origins == ["http://app.example"]
