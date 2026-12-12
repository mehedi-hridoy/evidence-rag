import uuid

import pytest
from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

KEY = "s3cret-key"
AUTH = {"Authorization": f"Bearer {KEY}"}
EVENTS = f"/api/v1/generations/{uuid.uuid4()}/events"


def _client(db_url: str, **overrides: object) -> TestClient:
    return TestClient(create_app(Settings(database_url=db_url, **overrides)))  # type: ignore[arg-type]


@pytest.mark.integration
def test_auth_off_by_default(migrated_db_url: str) -> None:
    with _client(migrated_db_url) as c:
        assert c.get("/api/v1/collections").status_code == 200


@pytest.mark.integration
def test_missing_wrong_and_valid_key(migrated_db_url: str) -> None:
    with _client(migrated_db_url, access_keys=f"other, {KEY}") as c:
        missing = c.get("/api/v1/collections")
        assert missing.status_code == 401
        assert missing.json()["error"] == {
            "code": "unauthorized",
            "message": "Missing or invalid access key",
            "retryable": False,
        }
        wrong = c.get("/api/v1/collections", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        assert KEY not in wrong.text
        assert c.get("/api/v1/collections", headers={"Authorization": KEY}).status_code == 401
        assert c.get("/api/v1/collections", headers=AUTH).status_code == 200
        # Query param is NOT accepted outside the events route.
        assert c.get(f"/api/v1/collections?access_key={KEY}").status_code == 401
        assert c.post("/api/v1/collections", json={"name": "x"}).status_code == 401


@pytest.mark.integration
def test_health_is_exempt(migrated_db_url: str) -> None:
    with _client(migrated_db_url, access_keys=KEY) as c:
        assert c.get("/api/v1/health").status_code == 200


def test_sse_accepts_query_param_only_on_events() -> None:
    settings = Settings(access_keys=KEY)
    with TestClient(create_app(settings)) as c:  # DB is not reached for these
        assert c.get(EVENTS).status_code == 401
        assert c.get(f"{EVENTS}?access_key=bad").status_code == 401
        # Authorised: reaches the router, which fails later (no DB) with something other than 401.
        r = c.get(f"/api/v1/generations/not-a-uuid/events?access_key={KEY}")
        assert r.status_code == 422
        r = c.get("/api/v1/generations/not-a-uuid/events", headers=AUTH)
        assert r.status_code == 422


def test_preflight_needs_no_key() -> None:
    c = TestClient(create_app(Settings(access_keys=KEY)))
    r = c.options(
        "/api/v1/collections",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert r.status_code == 200
    assert "authorization" in r.headers["access-control-allow-headers"].lower()


def test_rate_limit_429_with_retry_after_and_envelope() -> None:
    with TestClient(create_app(Settings(rate_limit_default_per_min=3))) as c:
        _check_429(c)


def _check_429(c: TestClient) -> None:
    url = "/api/v1/generations/not-a-uuid/events"
    assert [c.get(url).status_code for _ in range(3)] == [422, 422, 422]
    r = c.get(url)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    assert r.json()["error"] == {
        "code": "rate_limited",
        "message": "Too many requests; retry shortly",
        "retryable": True,
    }
    # Health is never limited.
    assert all(c.get("/api/v1/health").status_code != 429 for _ in range(5))


def test_message_category_is_limited_separately() -> None:
    c = TestClient(create_app(Settings(rate_limit_messages_per_min=1)))
    url = f"/api/v1/conversations/{uuid.uuid4()}/messages"
    assert c.post(url, json={}).status_code != 429
    assert c.post(url, json={}).status_code == 429
    assert c.get("/api/v1/generations/not-a-uuid/events").status_code == 422  # default bucket


def test_limits_are_per_key_and_proxy_header_needs_trust() -> None:
    url = "/api/v1/generations/not-a-uuid/events"
    c = TestClient(create_app(Settings(rate_limit_default_per_min=1)))
    assert c.get(url, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 422
    # Untrusted XFF is ignored: same client IP, so still limited.
    assert c.get(url, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 429

    t = TestClient(create_app(Settings(rate_limit_default_per_min=1, trust_proxy=True)))
    assert t.get(url, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 422
    assert t.get(url, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 422
    assert t.get(url, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 429

    k = TestClient(create_app(Settings(rate_limit_default_per_min=1, access_keys="a,b")))
    assert k.get(url, headers={"Authorization": "Bearer a"}).status_code == 422
    assert k.get(url, headers={"Authorization": "Bearer a"}).status_code == 429
    assert k.get(url, headers={"Authorization": "Bearer b"}).status_code == 422
