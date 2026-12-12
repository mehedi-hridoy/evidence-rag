"""Fixes for the LOW findings of docs/launch/security-audit.md."""

import pytest
from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

API = "/api/v1"


def _collection(client: TestClient) -> str:
    r = client.post(f"{API}/collections", json={"name": "audit"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _upload(client: TestClient, cid: str, name: str) -> "object":
    return client.post(
        f"{API}/collections/{cid}/documents",
        files=[("files", (name, b"# t\nbody\n", "text/markdown"))],
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("name", "stored"),
    [
        ("../../etc/passwd.md", "passwd.md"),
        ("a/b/c.md", "c.md"),
        ("..\\..\\win.md", "win.md"),
        ("x.md/", "x.md"),
        ("invoice‮fdp.md", "invoicefdp.md"),  # RLO stripped
        ("é.md", "é.md"),  # NFC
    ],
)
def test_filenames_are_reduced_to_a_clean_basename(
    client: TestClient, name: str, stored: str
) -> None:
    r = _upload(client, _collection(client), name)
    assert r.status_code == 200, r.text  # type: ignore[attr-defined]
    assert r.json()["documents"][0]["filename"] == stored  # type: ignore[attr-defined]


@pytest.mark.integration
@pytest.mark.parametrize("name", ["..", "/", "../", "‮.md/.."])
def test_filenames_with_no_basename_are_422(client: TestClient, name: str) -> None:
    r = _upload(client, _collection(client), name)
    assert r.status_code == 422  # type: ignore[attr-defined]
    assert r.json()["error"]["code"] == "validation_error"  # type: ignore[attr-defined]


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_hidden_when_expose_docs_false(path: str) -> None:
    with TestClient(create_app(Settings(expose_docs=False))) as c:
        assert c.get(path).status_code == 404


def test_docs_served_by_default() -> None:
    with TestClient(create_app(Settings())) as c:
        assert c.get("/openapi.json").status_code == 200


@pytest.mark.integration
def test_api_responses_carry_hardening_headers(client: TestClient) -> None:
    r = client.get(f"{API}/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"


def test_error_responses_and_sse_headers_keep_their_own_cache_control() -> None:
    from evidencerag.interfaces.api import sse

    c = TestClient(create_app(Settings()))
    r = c.get(f"{API}/generations/not-a-uuid/events")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "cache-control" in {k.lower() for k in sse.HEADERS}  # untouched by the middleware


def test_cors_preflight_rejection_uses_the_error_envelope() -> None:
    c = TestClient(create_app(Settings()))
    pre = c.options(
        f"{API}/collections",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code == 400
    assert pre.json()["error"]["code"] == "cors_rejected"
    assert "access-control-allow-origin" not in pre.headers


def test_authorization_is_a_cors_allowed_header() -> None:
    c = TestClient(create_app(Settings()))
    pre = c.options(
        f"{API}/collections",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert pre.status_code == 200


def test_implicit_bidi_marks_are_stripped_too() -> None:
    from evidencerag.interfaces.api.schemas import sanitize_filename

    assert sanitize_filename("a‎b‏c؜d.md") == "abcd.md"
