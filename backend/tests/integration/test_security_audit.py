"""Pre-launch security and abuse audit (docs/launch/security-audit.md).

Tests without a marker are guards on defences that hold today. Tests marked
``xfail(strict=True)`` each record one real defect: they fail now, and turn the suite red
(XPASS) as soon as the defect is fixed, so the marker must then be removed. No product code
is changed here.
"""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from chat_helpers import new_conversation, running, seed_index, send
from fastapi.testclient import TestClient

from evidencerag.adapters.parsers.markdown import parse
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

API = "/api/v1"
LEAK_MARKERS = ("Traceback", 'File "', "psycopg", "SELECT ", "INSERT ", "site-packages")


@pytest.fixture
def lenient(migrated_db_url: str) -> Iterator[TestClient]:
    """Real parsers; unhandled server errors come back as 500 responses instead of raising."""
    app = create_app(Settings(database_url=migrated_db_url))
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _collection(client: TestClient) -> str:
    r = client.post(f"{API}/collections", json={"name": "audit"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _upload(
    client: TestClient, cid: str, name: str, data: bytes, ctype: str = "text/markdown"
) -> Any:
    return client.post(f"{API}/collections/{cid}/documents", files=[("files", (name, data, ctype))])


# --- HIGH: markdown parser ReDoS (adapters/parsers/markdown.py:_ATX_CLOSE, _ATTR) ---------------


@pytest.mark.xfail(
    strict=True,
    reason="HIGH: _ATX_CLOSE/_ATTR backtrack quadratically on long space runs inside a heading; "
    "20 KB takes ~7 s and a 2 MiB upload effectively hangs, holding the GIL (whole API stalls)",
)
@pytest.mark.parametrize(
    "doc",
    [
        pytest.param("# a" + " " * 8000 + "b\n", id="atx-close-spaces"),
        pytest.param("# a" + "\t" * 8000 + "b\n", id="atx-close-tabs"),
        pytest.param("# a" + " " * 8000 + "b {\n", id="attr-list"),
    ],
)
def test_heading_parse_time_is_linear_in_input_size(doc: str) -> None:
    started = time.perf_counter()
    parse(doc.encode())
    assert time.perf_counter() - started < 0.25


def test_deeply_nested_markdown_does_not_recurse_in_the_parser() -> None:
    parse((">" * 200_000 + " text\n").encode())
    parse(("- " * 100_000 + "x\n").encode())
    parse(("[" * 500_000).encode())


# --- MED: unvalidated integers reach SQL (routers/documents.py) ------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="MED: start/end have no upper bound; values past int64 overflow in Postgres -> 500",
)
@pytest.mark.parametrize("value", [2**63, 10**30])
def test_passage_offsets_beyond_int64_are_4xx(lenient: TestClient, value: int) -> None:
    r = lenient.get(f"{API}/documents/{uuid4()}/passages", params={"start": value, "end": value})
    assert r.status_code < 500, r.text


@pytest.mark.xfail(
    strict=True,
    reason="MED: chunk_tokens=1 is accepted: one 2 MiB document becomes ~400k chunks/embeddings "
    "(CPU, DB and disk amplification); no sane lower bound",
)
def test_index_build_rejects_degenerate_chunk_size(client: TestClient) -> None:
    cid = _collection(client)
    assert _upload(client, cid, "a.md", b"hello world " * 50).status_code == 200
    r = client.post(
        f"{API}/collections/{cid}/index-builds", json={"chunk_tokens": 1, "overlap_tokens": 0}
    )
    assert r.status_code == 422, r.text


# --- MED: no bound on concurrent generations (services/conversations.py send_message) ----------


@pytest.mark.xfail(
    strict=True,
    reason="MED: only one generation per conversation is limited; a key holder can open "
    "unlimited conversations and run unlimited concurrent LLM calls (cost and DoS)",
)
def test_concurrent_generations_across_conversations_are_bounded(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.5) as srv:
        client = srv.client()
        convs = [new_conversation(client, coll) for _ in range(40)]

        def go(conv: str) -> int:
            return send(srv.client(), conv).status_code

        with ThreadPoolExecutor(10) as ex:
            codes = list(ex.map(go, convs))
    assert any(c in (429, 503) for c in codes), (
        f"all {len(codes)} generations accepted: {set(codes)}"
    )


# --- LOW: spoofable / traversal filenames (routers/collections.py:upload_documents) -----------


@pytest.mark.xfail(
    strict=True,
    reason="LOW: path separators and '..' are stored and returned verbatim; any future download "
    "or export that uses the stored name becomes a traversal sink",
)
@pytest.mark.parametrize("name", ["../../etc/passwd.md", "a/b/c.md", "..\\..\\win.md", "x.md/"])
def test_filename_with_path_components_is_rejected_or_reduced(
    client: TestClient, name: str
) -> None:
    cid = _collection(client)
    r = _upload(client, cid, name, b"# t\nbody\n")
    if r.status_code == 200:
        stored = r.json()["documents"][0]["filename"]
        assert "/" not in stored and "\\" not in stored and ".." not in stored
    else:
        assert r.status_code in (400, 415, 422)


@pytest.mark.xfail(
    strict=True,
    reason="LOW: has_control_chars only rejects category Cc; bidi overrides (Cf) such as U+202E "
    "are accepted in filenames and names, enabling display spoofing (evil[RLO]fdp.md)",
)
def test_bidi_override_in_filename_is_rejected(client: TestClient) -> None:
    cid = _collection(client)
    r = _upload(client, cid, "invoice‮fdp.md", b"# t\nbody\n")
    assert r.status_code == 422, r.text


def test_content_type_is_ignored_and_binary_with_md_name_is_clean_422(client: TestClient) -> None:
    cid = _collection(client)
    r = _upload(client, cid, "x.md", b"\x89PNG\r\n\x1a\n\xff\xfe\x00", "text/markdown")
    assert r.status_code == 422 and r.json()["error"]["code"] == "parse_failed"
    r = _upload(client, cid, "x.pdf", b"# text", "text/markdown")  # suffix decides, not the MIME
    assert r.status_code == 415


def test_upload_limits_hold_at_the_edges(client: TestClient) -> None:
    cid = _collection(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    over = b"a" * (settings.max_file_bytes + 1)
    assert _upload(client, cid, "big.md", over).status_code == 413
    files = [("files", (f"{i}.md", b"# n%d\nx" % i, "text/markdown")) for i in range(201)]
    r = client.post(f"{API}/collections/{cid}/documents", files=files)
    assert r.status_code == 413
    files = [("files", (f"{i}.md", b"x", "text/markdown")) for i in range(1001)]
    r = client.post(f"{API}/collections/{cid}/documents", files=files)
    assert r.status_code == 400 and "error" in r.json()  # Starlette's own cap, still an envelope


# --- LOW: information exposure / hardening headers ---------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="LOW: /docs, /redoc and /openapi.json are public (and /docs loads assets from a CDN); "
    "there is no setting to turn them off for the public instance",
)
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_interactive_docs_are_not_served(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.xfail(
    strict=True,
    reason="LOW: no X-Content-Type-Options: nosniff (or other hardening headers) on API responses",
)
def test_api_responses_carry_nosniff(client: TestClient) -> None:
    r = client.get(f"{API}/health")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_cors_allows_only_configured_origins_and_never_credentials(client: TestClient) -> None:
    assert "*" not in Settings().cors_origins
    ok = client.get(f"{API}/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    evil = client.get(f"{API}/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers
    assert "access-control-allow-credentials" not in ok.headers
    pre = client.options(
        f"{API}/collections",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code == 400 and "access-control-allow-origin" not in pre.headers


# --- error envelope (PLT-4): shape and no leaks under malformed input --------------------------

_JSON = {"content-type": "application/json"}


def _fuzz_requests(cid: str) -> list[tuple[str, str, dict[str, Any]]]:
    deep = b'{"name":"d","body":' + b"[" * 50_000 + b"]" * 50_000 + b"}"
    bad_ids = ["not-a-uuid", "0" * 40, "%00", "%ff", "../../x", "1e3"]
    reqs: list[tuple[str, str, dict[str, Any]]] = [
        ("POST", "/collections", {"content": b"{", "headers": _JSON}),
        ("POST", "/collections", {"content": b"[]", "headers": _JSON}),
        ("POST", "/collections", {"content": b'{"name":' + b"[" * 50_000, "headers": _JSON}),
        ("POST", "/collections", {"content": b"x" * 5000, "headers": {"content-type": "x/y"}}),
        ("POST", "/pipeline-configs", {"content": deep, "headers": _JSON}),
        ("POST", "/pipeline-configs", {"json": {"name": "n", "body": {"a\u0000": 1}}}),
        ("POST", "/pipeline-configs", {"json": {"name": 5, "body": []}}),
        (
            "POST",
            f"/collections/{cid}/documents",
            {"content": b"--x", "headers": {"content-type": "multipart/form-data; boundary=x"}},
        ),
        (
            "POST",
            f"/collections/{cid}/documents",
            {"content": b"", "headers": {"content-type": "multipart/form-data"}},
        ),
        ("GET", "/collections", {"params": {"cursor": "A" * 5000, "limit": "-1"}}),
        ("GET", "/conversations", {"params": {"cursor": "%00%00", "limit": "x"}}),
        ("GET", "/runs", {"params": {"cursor": "zz==", "limit": 10**30}}),
        ("GET", "/comparisons", {"params": {"a": "x"}}),
        ("GET", f"/documents/{uuid4()}/passages", {"params": {"start": 10**30, "end": 10**30}}),
        ("PUT", "/collections", {}),
        ("DELETE", "/health", {}),
    ]
    for bad in bad_ids:
        for tail in (
            f"/collections/{bad}", f"/conversations/{bad}", f"/conversations/{bad}/messages",
            f"/generations/{bad}/events", f"/generations/{bad}/cancel", f"/runs/{bad}",
            f"/runs/{bad}/items", f"/traces/{bad}", f"/index-builds/{bad}",
            f"/collections/{bad}/documents", f"/documents/{bad}/passages",
        ):  # fmt: skip
            reqs.append(("GET", tail, {}))
    return reqs


def test_every_error_is_a_leak_free_json_envelope(lenient: TestClient) -> None:
    client = lenient
    cid = _collection(client)
    problems: list[str] = []
    for method, path, kwargs in _fuzz_requests(cid):
        try:
            r = client.request(method, API + path, **kwargs)
        except Exception as exc:  # noqa: BLE001 - a transport-level crash is itself a finding
            problems.append(f"{method} {path[:60]}: client raised {type(exc).__name__}")
            continue
        if r.status_code < 400:
            continue
        try:
            body = r.json()
        except json.JSONDecodeError:
            problems.append(f"{method} {path[:60]}: {r.status_code} non-JSON body {r.text[:60]!r}")
            continue
        err = body.get("error") if isinstance(body, dict) else None
        if not (
            isinstance(err, dict)
            and set(err) == {"code", "message", "retryable"}
            and isinstance(err["code"], str)
            and isinstance(err["message"], str)
            and isinstance(err["retryable"], bool)
        ):
            problems.append(f"{method} {path[:60]}: {r.status_code} bad envelope {r.text[:80]!r}")
        if any(m in r.text for m in LEAK_MARKERS):
            problems.append(f"{method} {path[:60]}: leak in {r.text[:120]!r}")
    assert not problems, "\n".join(problems)


@pytest.mark.xfail(
    strict=True,
    reason="LOW: CORS rejection (preflight from a foreign origin) is Starlette's text/plain "
    "'Disallowed CORS origin', not the PLT-4 JSON envelope",
)
def test_cors_preflight_rejection_uses_the_error_envelope(client: TestClient) -> None:
    pre = client.options(
        f"{API}/collections",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code >= 400
    assert "error" in pre.json()
