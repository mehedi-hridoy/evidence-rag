import uuid
from collections.abc import Callable

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from evidencerag.core.rate_limit import Rate
from evidencerag.interfaces.api.access import AccessControlMiddleware
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

KEY = "s3cret-key-0123456789"
AUTH = {"Authorization": f"Bearer {KEY}"}
EVENTS = f"/api/v1/generations/{uuid.uuid4()}/events"
BAD = "/api/v1/generations/not-a-uuid/events"  # 422 once it passes the middleware, no DB needed


def _client(**overrides: object) -> TestClient:
    return TestClient(create_app(Settings(**overrides)))  # type: ignore[arg-type]


def _db(db_url: str, **overrides: object) -> TestClient:
    return _client(database_url=db_url, **overrides)


@pytest.mark.integration
def test_auth_off_by_default(migrated_db_url: str) -> None:
    with _db(migrated_db_url) as c:
        assert c.get("/api/v1/collections").status_code == 200


@pytest.mark.integration
def test_missing_wrong_and_any_valid_key(migrated_db_url: str) -> None:
    other = "another-key-0123456789"
    with _db(migrated_db_url, access_keys=f"{other}, {KEY}") as c:
        missing = c.get("/api/v1/collections")
        assert missing.status_code == 401
        assert missing.headers["www-authenticate"] == "Bearer"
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
        assert (
            c.get("/api/v1/collections", headers={"Authorization": f"Bearer {other}"}).status_code
            == 200
        )
        assert c.post("/api/v1/collections", json={"name": "x"}).status_code == 401


@pytest.mark.integration
def test_health_is_exempt(migrated_db_url: str) -> None:
    with _db(migrated_db_url, access_keys=KEY) as c:
        assert c.get("/api/v1/health").status_code == 200


def test_no_query_parameter_key_even_on_sse() -> None:
    with _client(access_keys=KEY) as c:
        assert c.get(EVENTS).status_code == 401
        assert c.get(f"{EVENTS}?access_key={KEY}").status_code == 401
        assert c.get(BAD, headers=AUTH).status_code == 422


def test_short_key_fails_startup() -> None:
    with pytest.raises(RuntimeError, match="at least 16"):
        create_app(Settings(access_keys="short"))


def test_preflight_needs_no_key() -> None:
    c = _client(access_keys=KEY)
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


def test_429_with_retry_after_and_envelope_health_exempt() -> None:
    with _client(rate_limit_enabled=True, rate_limit_other_per_min=3) as c:
        assert [c.get(BAD).status_code for _ in range(3)] == [422, 422, 422]
        r = c.get(BAD)
        assert r.status_code == 429
        assert int(r.headers["retry-after"]) >= 1
        assert r.json()["error"] == {
            "code": "rate_limited",
            "message": "Too many requests; retry shortly",
            "retryable": True,
        }
        assert all(c.get("/api/v1/health").status_code != 429 for _ in range(5))


def test_brute_force_keys_get_429_before_401() -> None:
    with _client(access_keys=KEY, rate_limit_enabled=True, rate_limit_other_per_min=3) as c:
        codes = [
            c.get(BAD, headers={"Authorization": f"Bearer guess-{i}"}).status_code for i in range(5)
        ]
        assert codes == [401, 401, 401, 429, 429]
        # Even the right key is blocked once the IP's bucket is empty.
        assert c.get(BAD, headers=AUTH).status_code == 429


def test_messages_and_regenerate_share_a_bucket_others_separate() -> None:
    with _client(rate_limit_enabled=True, rate_limit_messages_per_min=1) as c:
        msg = f"/api/v1/conversations/{uuid.uuid4()}/messages"
        regen = f"/api/v1/messages/{uuid.uuid4()}/regenerate"
        assert c.post(msg, json={}).status_code != 429
        assert c.post(regen).status_code == 429
        assert c.post(msg, json={}).status_code == 429
        assert c.get(BAD).status_code == 422


def test_runs_and_index_builds_share_builds_bucket() -> None:
    with _client(rate_limit_enabled=True, rate_limit_builds_per_min=1) as c:
        assert c.post("/api/v1/runs", json={}).status_code != 429
        build = f"/api/v1/collections/{uuid.uuid4()}/index-builds"
        assert c.post(build).status_code == 429


def test_limits_are_per_ip_not_per_key() -> None:
    with _client(access_keys=KEY, rate_limit_enabled=True, rate_limit_other_per_min=1) as c:
        assert c.get(BAD, headers=AUTH).status_code == 422
        assert c.get(BAD, headers=AUTH).status_code == 429  # same IP, same key


def test_forwarded_for_ignored_from_untrusted_peer() -> None:
    with _client(rate_limit_enabled=True, rate_limit_other_per_min=1) as c:
        assert c.get(BAD, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 422
        assert c.get(BAD, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 429


_RATES = {
    "messages": Rate(10),
    "messages_global": Rate(2),
    "uploads": Rate(10),
    "builds": Rate(10),
    "other": Rate(1),
}


def _direct(**kw: object) -> Callable[[str, str, str], int]:
    """Drive the middleware with a real peer address; returns the response status."""

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = AccessControlMiddleware(app, access_keys=[], rates=_RATES, **kw)  # type: ignore[arg-type]

    def call(peer: str, xff: str, path: str = "/api/v1/runs") -> int:
        status = 0

        async def send(m: Message) -> None:
            nonlocal status
            if m["type"] == "http.response.start":
                status = m["status"]

        async def receive() -> Message:
            return {"type": "http.request"}

        scope: Scope = {
            "type": "http",
            "method": "POST" if path.endswith("/messages") else "GET",
            "path": path,
            "headers": [(b"x-forwarded-for", xff.encode())],
            "client": (peer, 1234),
        }
        anyio.run(mw, scope, receive, send)
        return status

    return call


def test_forwarded_for_honoured_from_trusted_peer_rightmost_untrusted() -> None:
    call = _direct(trusted_proxies=["10.0.0.0/8"])
    # Peer is trusted: client = rightmost untrusted hop (5.5.5.5, not 10.0.0.9).
    assert call("10.0.0.2", "9.9.9.9, 5.5.5.5, 10.0.0.9") == 200
    assert call("10.0.0.2", "6.6.6.6, 5.5.5.5, 10.0.0.9") == 429  # same client
    assert call("10.0.0.2", "7.7.7.7") == 200  # different client
    # Untrusted peer: header ignored, the bucket is the peer itself.
    assert call("8.8.8.8", "1.2.3.4") == 200
    assert call("8.8.8.8", "4.3.2.1") == 429


def test_ipv6_clients_share_a_64_bucket() -> None:
    call = _direct()
    assert call("2001:db8::1", "") == 200
    assert call("2001:db8::ffff", "") == 429
    assert call("2001:db8:0:1::1", "") == 200


def test_global_messages_bucket_spans_ips() -> None:
    call = _direct()
    msg = "/api/v1/conversations/x/messages"
    assert call("1.1.1.1", "", msg) == 200
    assert call("2.2.2.2", "", msg) == 200
    assert call("3.3.3.3", "", msg) == 429  # global 2/min exhausted
