import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

UNREACHABLE = Settings(database_url="postgresql://x:x@localhost:1/x", db_timeout_s=0.5)


def _app() -> FastAPI:
    app = create_app(UNREACHABLE)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(_app(), raise_server_exceptions=False) as test_client:
        yield test_client


def test_valid_header_is_echoed(client: TestClient) -> None:
    response = client.get("/nope", headers={"X-Request-ID": "abc-123_X.y"})
    assert response.headers["X-Request-ID"] == "abc-123_X.y"


def test_id_generated_when_absent(client: TestClient) -> None:
    first = client.get("/nope").headers["X-Request-ID"]
    second = client.get("/nope").headers["X-Request-ID"]
    assert len(first) == 32
    assert first != second


@pytest.mark.parametrize("bad", ["a b", "x" * 65, 'evil"}{', "", "a\tb"])
def test_invalid_header_is_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/nope", headers={"X-Request-ID": bad})
    assert response.headers["X-Request-ID"] != bad
    assert len(response.headers["X-Request-ID"]) == 32


def _json_lines(out: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def test_log_line_carries_same_id_as_header(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    response = client.get("/api/v1/health", headers={"X-Request-ID": "rid-1"})
    assert response.headers["X-Request-ID"] == "rid-1"
    lines = _json_lines(capsys.readouterr().out)
    access = [line for line in lines if line["message"] == "request completed"]
    assert len(access) == 1
    assert access[0]["request_id"] == "rid-1"
    assert {"timestamp", "level", "message", "request_id"} <= access[0].keys()


def test_every_stdout_line_is_json_with_matching_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with TestClient(create_app(UNREACHABLE)) as client:
        response = client.get("/api/v1/health")
    request_id = response.headers["X-Request-ID"]
    lines = _json_lines(capsys.readouterr().out)
    assert lines
    assert [line["request_id"] for line in lines if "request_id" in line] == [request_id]


def test_header_on_404(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.headers["X-Request-ID"]


def test_header_on_app_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.headers["X-Request-ID"]


def test_500_has_header_envelope_and_no_stack_trace(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    response = client.get("/boom", headers={"X-Request-ID": "rid-500"})
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "rid-500"
    assert response.json() == {
        "error": {"code": "internal_error", "message": "Internal server error", "retryable": False}
    }
    assert "secret internal detail" not in response.text
    assert "Traceback" not in response.text
    logged = [
        line
        for line in _json_lines(capsys.readouterr().out)
        if line["message"] == "unhandled error"
    ]
    assert len(logged) == 1
    assert logged[0]["request_id"] == "rid-500"
    assert "secret internal detail" in str(logged[0]["exception"])
