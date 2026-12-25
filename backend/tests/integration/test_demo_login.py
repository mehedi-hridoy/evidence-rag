"""Optional Google login on the public demo (ADR-0069 §8). Google is played by a local RSA key and
certificate: no network."""

import datetime
import hashlib
import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from chat_helpers import rows, scalar
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from test_demo_limits import (
    DEMO,
    NOON,
    ask,
    build,
    chat,
    collection,
    execute,
    ok,
    pool_for,
    upload,
    words,
)

from evidencerag.interfaces.api.app import create_app
from evidencerag.services import sweep as sweep_service
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

CLIENT_ID = "123-test.apps.googleusercontent.com"
ONE, TWO, THREE = "a1" * 32, "b2" * 32, "c3" * 32  # browser secrets


def key_and_certificate() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return private.decode(), cert.public_bytes(serialization.Encoding.PEM).decode()


KEY, CERT = key_and_certificate()
OTHER_KEY, _ = key_and_certificate()


def who(secret: str) -> dict[str, str]:
    return {"X-Visitor": secret}


def nonce_of(secret: str) -> str:
    return hashlib.sha256(bytes.fromhex(secret)).hexdigest()


def token(secret: str, sub: str = "g-user-1", *, key: str = KEY, **claims: Any) -> str:
    now = int(time.time())
    payload = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": sub,
        "nonce": nonce_of(secret),
        "iat": now,
        "exp": now + 3600,
        "email": "person@example.com",
        "name": "A Person",
        **claims,
    }
    signer = crypt.RSASigner.from_string(key, key_id="k1")
    return jwt.encode(signer, payload).decode()


class Google:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.fetches = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        if self.status == 0:
            raise httpx.ConnectTimeout("no route")
        return httpx.Response(
            self.status,
            content=json.dumps({"k1": CERT}),
            headers={"cache-control": "public, max-age=600"},
        )


def client(db_url: str, google: Google | None = None, **overrides: Any) -> TestClient:
    base = {**DEMO, "google_client_id": CLIENT_ID, "llm_fake_delay_s": 0.0}
    settings = Settings(database_url=db_url, **{**base, **overrides})
    transport = httpx.MockTransport(google or Google())
    return TestClient(create_app(settings, google_transport=transport))


def login(c: TestClient, secret: str, credential: str | None = None) -> Any:
    return c.post(
        "/api/v1/login",
        json={"credential": credential or token(secret)},
        headers=who(secret),
    )


def names(c: TestClient, secret: str) -> list[str]:
    got = ok(c.get("/api/v1/collections", headers=who(secret)))
    return sorted(i["name"] for i in got["items"])


def code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


@pytest.fixture
def c(migrated_db_url: str) -> Iterator[TestClient]:
    with client(migrated_db_url) as c:
        yield c


def test_login_moves_files_and_chats_and_a_second_browser_sees_them(
    c: TestClient, migrated_db_url: str
) -> None:
    coll = collection(c, who(ONE))
    ok(upload(c, coll, words(20), who(ONE)))
    assert build(c, coll, who(ONE))["status"] == "ready"
    conversation = chat(c, coll, who(ONE))
    assert ask(c, conversation, who(ONE)).status_code == 202

    assert ok(c.get("/api/v1/login", headers=who(ONE))) == {"account": False}
    assert ok(login(c, ONE)) == {"account": True}
    assert ok(c.get("/api/v1/login", headers=who(ONE))) == {"account": True}
    assert names(c, ONE) == ["mine"]
    assert ask(c, conversation, who(ONE)).status_code == 202

    assert names(c, TWO) == []
    assert c.get(f"/api/v1/conversations/{conversation}", headers=who(TWO)).status_code == 404
    ok(login(c, TWO))
    assert names(c, TWO) == ["mine"]
    ok(c.get(f"/api/v1/conversations/{conversation}", headers=who(TWO)))
    account = "g:" + hashlib.sha256(b"g-user-1").hexdigest()
    assert rows(migrated_db_url, "SELECT DISTINCT owner FROM collections") == [(account,)]

    stored = str(rows(migrated_db_url, "SELECT * FROM logins"))
    assert "g-user-1" not in stored and "person@" not in stored


def test_logging_in_while_an_answer_and_a_build_run(migrated_db_url: str) -> None:
    with client(migrated_db_url) as c:
        coll = collection(c, who(ONE))
        ok(upload(c, coll, words(20), who(ONE)))
        assert build(c, coll, who(ONE))["status"] == "ready"
        conversation = chat(c, coll, who(ONE))
    with client(migrated_db_url, llm_fake_delay_s=0.3) as c:  # slow enough to sign in during
        sent = ok(
            c.post(
                f"/api/v1/conversations/{conversation}/messages",
                json={"content": "How?"},
                headers=who(ONE),
            ),
            202,
        )
        ok(upload(c, coll, words(20, "z"), who(ONE), name="g.md"))
        started = ok(c.post(f"/api/v1/collections/{coll}/index-builds", headers=who(ONE)), 202)
        assert scalar(migrated_db_url, "SELECT status FROM generations") == "streaming"
        ok(login(c, ONE))
        events = c.get(f"/api/v1/generations/{sent['generation_id']}/events", headers=who(ONE))
        assert events.status_code == 200
        deadline = time.monotonic() + 30
        url = f"/api/v1/index-builds/{started['id']}"
        while ok(c.get(url, headers=who(ONE)))["status"] == "building":
            assert time.monotonic() < deadline
            time.sleep(0.03)
        assert ok(c.get(url, headers=who(ONE)))["status"] == "ready"
        assert scalar(migrated_db_url, "SELECT status FROM generations") == "completed"


@pytest.mark.parametrize(
    "credential",
    [
        lambda: token(ONE, aud="another-app"),
        lambda: token(ONE, iss="https://evil.example"),
        lambda: token(ONE, iat=int(time.time()) - 7200, exp=int(time.time()) - 3600),
        lambda: token(TWO),  # made for another browser: a reused token
        lambda: token(ONE, nonce=None),
        lambda: token(ONE, key=OTHER_KEY),
        lambda: "not.a.token",
    ],
    ids=["audience", "issuer", "expired", "other-browser", "no-nonce", "signature", "garbage"],
)
def test_bad_tokens_are_refused(c: TestClient, migrated_db_url: str, credential: Any) -> None:
    got = login(c, ONE, credential())
    assert code(got) == (401, "login_failed")
    assert got.json()["error"]["message"] == "Google sign-in did not work. Try again."
    assert scalar(migrated_db_url, "SELECT count(*) FROM logins") == 0


@pytest.mark.parametrize("status", [0, 500])
def test_google_unreachable_is_retryable_and_keys_are_kept(
    migrated_db_url: str, status: int
) -> None:
    google = Google(status)
    with client(migrated_db_url, google) as c:
        got = login(c, ONE)
        assert code(got) == (503, "service_unavailable") and got.json()["error"]["retryable"]
        google.status = 200
        ok(login(c, ONE))
        ok(login(c, TWO))
        assert google.fetches == 2  # the failure, then one fetch for both


def test_usage_is_carried_over_and_added(migrated_db_url: str) -> None:
    with client(migrated_db_url, demo_limit_items=(3, 100, 100)) as c:
        collection(c, who(ONE), "a")
        ok(login(c, ONE))  # account: 1
        collection(c, who(TWO), "b")
        collection(c, who(TWO), "c")
        ok(login(c, TWO))  # 1 + 2 = 3: used up, and no error for it
        for secret in (ONE, TWO):
            got = c.post("/api/v1/collections", json={"name": "d"}, headers=who(secret))
            assert code(got) == (429, "daily_limit")
        query = "SELECT subject, used FROM usage WHERE scope = 'owner'"
        account = "g:" + hashlib.sha256(b"g-user-1").hexdigest()
        assert rows(migrated_db_url, query) == [(account, 3)]


def test_logout_and_one_secret_never_stands_for_two_accounts(
    c: TestClient, migrated_db_url: str
) -> None:
    collection(c, who(ONE))
    ok(login(c, ONE))
    assert c.delete("/api/v1/login", headers=who(ONE)).status_code == 204
    assert c.delete("/api/v1/login", headers=who(ONE)).status_code == 204
    assert names(c, ONE) == []  # nothing stayed with the browser
    assert ok(c.get("/api/v1/login", headers=who(ONE))) == {"account": False}

    ok(login(c, ONE))
    assert names(c, ONE) == ["mine"]
    ok(login(c, ONE, token(ONE, "g-user-2")))
    assert names(c, ONE) == []  # the first account keeps its own
    assert scalar(migrated_db_url, "SELECT count(*) FROM logins") == 1
    ok(login(c, TWO))
    assert names(c, TWO) == ["mine"]


def test_a_stray_left_under_the_secret_follows_it_out(c: TestClient, migrated_db_url: str) -> None:
    ok(login(c, ONE))
    collection(c, who(THREE), "stray")
    # As a request that was in flight while ONE signed in would have left it.
    execute(migrated_db_url, "UPDATE collections SET owner = %s", "v:" + nonce_of(ONE))
    c.delete("/api/v1/login", headers=who(ONE))
    assert names(c, ONE) == []


def test_an_ended_login_says_so_and_never_falls_back(c: TestClient, migrated_db_url: str) -> None:
    coll = collection(c, who(ONE))
    ok(login(c, ONE))
    execute(migrated_db_url, "UPDATE logins SET expires_at = now() - interval '1 second'")
    for got in (
        c.get("/api/v1/collections", headers=who(ONE)),
        c.get("/api/v1/login", headers=who(ONE)),
        c.get(f"/api/v1/collections/{coll}/documents", headers=who(ONE)),
        c.delete("/api/v1/my-data", headers=who(ONE)),
    ):
        assert code(got) == (401, "login_expired")
        assert got.json()["error"]["message"] == (
            "You were signed out. Sign in again to see your files."
        )

    def sweep(**kwargs: Any) -> None:
        with pool_for(migrated_db_url) as run:
            run(lambda pool: sweep_service.sweep(pool, **kwargs))

    sweep()  # just ended: still remembered, so the browser is told
    assert code(c.get("/api/v1/collections", headers=who(ONE))) == (401, "login_expired")
    ok(login(c, ONE))  # the same secret signs in again
    assert names(c, ONE) == ["mine"]
    sweep(now=NOON)  # years later
    assert scalar(migrated_db_url, "SELECT count(*) FROM logins") == 0


def test_delete_my_data_on_an_account_signs_every_browser_out(
    c: TestClient, migrated_db_url: str
) -> None:
    collection(c, who(ONE))
    ok(login(c, ONE))
    ok(login(c, TWO))
    assert c.delete("/api/v1/my-data", headers=who(TWO)).status_code == 204
    assert scalar(migrated_db_url, "SELECT count(*) FROM logins") == 0
    for secret in (ONE, TWO):
        assert names(c, secret) == []
        assert ok(c.get("/api/v1/login", headers=who(secret))) == {"account": False}
    assert scalar(migrated_db_url, "SELECT count(*) FROM collections WHERE deleted_at IS NULL") == 0


@pytest.mark.parametrize("overrides", [{"google_client_id": ""}, {"demo": False}])
def test_login_off(migrated_db_url: str, overrides: dict[str, Any]) -> None:
    with client(migrated_db_url, **overrides) as c:
        assert ok(c.get("/api/v1/health"))["google_client_id"] is None
        for method in ("GET", "POST", "DELETE"):
            got = c.request(method, "/api/v1/login", json={"credential": "x"}, headers=who(ONE))
            assert code(got) == (404, "not_found"), method


def test_health_names_the_client_id_and_the_header_is_checked(c: TestClient) -> None:
    assert ok(c.get("/api/v1/health"))["google_client_id"] == CLIENT_ID
    for method in ("GET", "POST", "DELETE"):
        got = c.request(method, "/api/v1/login", json={"credential": "x"})
        assert code(got) == (401, "visitor_required"), method
