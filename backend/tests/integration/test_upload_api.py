import hashlib
import json

import psycopg
import pytest
from fakes import fake_parser
from fastapi.testclient import TestClient

from evidencerag.adapters.parsers.markdown import PARSER_VERSION
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

Files = list[tuple[str, tuple[str, bytes]]]


def _files(*items: tuple[str, str]) -> Files:
    return [("files", (name, content.encode())) for name, content in items]


def _collection(client: TestClient) -> str:
    return str(client.post("/api/v1/collections", json={"name": "c"}).json()["id"])


def _upload(client: TestClient, collection_id: str, files: Files):  # type: ignore[no-untyped-def]
    return client.post(f"/api/v1/collections/{collection_id}/documents", files=files)


def _count(url: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT count(*) FROM documents").fetchone()
    assert row is not None
    return int(row[0])


def _assert_envelope(response, code: str) -> None:  # type: ignore[no-untyped-def]
    assert response.json()["error"]["code"] == code
    assert set(response.json()["error"]) == {"code", "message", "retryable"}
    assert response.headers["X-Request-ID"]


def test_round_trip_stores_document_with_sections(client: TestClient, migrated_db_url: str) -> None:
    cid = _collection(client)
    response = _upload(client, cid, _files(("docs/a.md", "hello")))

    assert response.status_code == 200
    (doc,) = response.json()["documents"]
    assert doc["filename"] == "a.md"  # basename only (security audit)
    assert doc["content_hash"] == hashlib.sha256(b"hello").hexdigest()
    assert doc["parser_version"] == "fake-1"
    assert doc["status"] == "created"
    with psycopg.connect(migrated_db_url) as conn:
        row = conn.execute(
            "SELECT text, sections, collection_id::text FROM documents WHERE id = %s", (doc["id"],)
        ).fetchone()
    assert row == ("hello", [{"heading_path": [], "start": 0, "end": 5}], cid)


def test_reupload_is_idempotent(client: TestClient, migrated_db_url: str) -> None:
    cid = _collection(client)
    first = _upload(client, cid, _files(("a.md", "one"))).json()["documents"][0]
    again = _upload(client, cid, _files(("a.md", "one"), ("b.md", "two")))

    assert again.status_code == 200
    a, b = again.json()["documents"]
    assert (a["id"], a["status"]) == (first["id"], "duplicate")
    assert b["status"] == "created"
    assert _count(migrated_db_url) == 2


def test_same_bytes_twice_in_one_request(client: TestClient, migrated_db_url: str) -> None:
    cid = _collection(client)
    response = _upload(client, cid, _files(("a.md", "same"), ("copy.md", "same")))

    first, second = response.json()["documents"]
    assert [first["status"], second["status"]] == ["created", "duplicate"]
    assert second["id"] == first["id"]
    assert _count(migrated_db_url) == 1


def test_same_bytes_in_another_collection_is_created(client: TestClient) -> None:
    one, two = _collection(client), _collection(client)
    _upload(client, one, _files(("a.md", "x")))
    response = _upload(client, two, _files(("a.md", "x")))
    assert response.json()["documents"][0]["status"] == "created"


def test_parse_failure_stores_nothing(client: TestClient, migrated_db_url: str) -> None:
    cid = _collection(client)
    response = _upload(client, cid, _files(("ok.md", "fine"), ("bad.md", "FAIL")))

    assert response.status_code == 422
    _assert_envelope(response, "parse_failed")
    assert _count(migrated_db_url) == 0


def test_db_failure_on_second_file_stores_nothing(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = documents_repo.insert_or_get
    calls = 0

    async def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        if calls == 2:
            raise psycopg.OperationalError("boom")
        return await real(*args, **kwargs)

    monkeypatch.setattr(documents_repo, "insert_or_get", flaky)
    app = create_app(Settings(database_url=migrated_db_url), parsers={".md": fake_parser})
    with TestClient(app, raise_server_exceptions=False) as client:
        cid = _collection(client)
        response = _upload(client, cid, _files(("a.md", "one"), ("b.md", "two")))

    assert calls == 2
    assert response.status_code == 500
    _assert_envelope(response, "internal_error")
    assert _count(migrated_db_url) == 0


def test_unknown_collection_is_404(client: TestClient) -> None:
    response = _upload(client, "01926f1e-8a3b-7c4d-9e5f-0123456789ab", _files(("a.md", "x")))
    assert response.status_code == 404
    _assert_envelope(response, "collection_not_found")


def test_malformed_collection_id_is_422(client: TestClient) -> None:
    response = _upload(client, "not-a-uuid", _files(("a.md", "x")))
    assert response.status_code == 422
    _assert_envelope(response, "validation_error")


def test_unsupported_extension_is_415_and_stores_nothing(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _collection(client)
    response = _upload(client, cid, _files(("a.md", "x"), ("b.docx", "y")))
    assert response.status_code == 415
    _assert_envelope(response, "unsupported_media_type")
    assert _count(migrated_db_url) == 0


def test_extension_match_is_case_insensitive(client: TestClient) -> None:
    cid = _collection(client)
    assert _upload(client, cid, _files(("A.MD", "x"))).status_code == 200


def test_default_app_parses_markdown_and_rejects_other_types(migrated_db_url: str) -> None:
    with TestClient(create_app(Settings(database_url=migrated_db_url))) as client:
        cid = _collection(client)
        ok = _upload(client, cid, _files(("a.md", "# A\nx\n")))
        assert ok.status_code == 200
        assert ok.json()["documents"][0]["parser_version"] == PARSER_VERSION
        assert _upload(client, cid, _files(("a.docx", "x"))).status_code == 415


def test_missing_files_field_is_422(client: TestClient) -> None:
    cid = _collection(client)
    response = client.post(f"/api/v1/collections/{cid}/documents")
    assert response.status_code == 422


def test_per_file_limit_is_413(migrated_db_url: str) -> None:
    settings = Settings(database_url=migrated_db_url, max_file_bytes=10)
    with TestClient(create_app(settings, parsers={".md": fake_parser})) as client:
        cid = _collection(client)
        response = _upload(client, cid, _files(("a.md", "x" * 11)))
    assert response.status_code == 413
    _assert_envelope(response, "payload_too_large")


def test_file_count_limit_is_413(migrated_db_url: str) -> None:
    settings = Settings(database_url=migrated_db_url, max_files_per_request=2)
    with TestClient(create_app(settings, parsers={".md": fake_parser})) as client:
        cid = _collection(client)
        response = _upload(client, cid, _files(("a.md", "1"), ("b.md", "2"), ("c.md", "3")))
    assert response.status_code == 413
    _assert_envelope(response, "payload_too_large")


def test_request_size_limit_is_413_in_envelope(migrated_db_url: str) -> None:
    settings = Settings(database_url=migrated_db_url, max_request_bytes=500)
    with TestClient(create_app(settings, parsers={".md": fake_parser})) as client:
        cid = _collection(client)
        response = _upload(client, cid, _files(("a.md", "x" * 1000)))
    assert response.status_code == 413
    _assert_envelope(response, "payload_too_large")


def test_body_without_content_length_is_411(client: TestClient) -> None:
    def chunks():  # type: ignore[no-untyped-def]
        yield b'{"name": "c"}'

    response = client.post(
        "/api/v1/collections", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 411
    _assert_envelope(response, "length_required")


def test_unknown_route_uses_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    _assert_envelope(response, "not_found")


def test_method_not_allowed_uses_envelope(client: TestClient) -> None:
    response = client.delete("/api/v1/collections")
    assert response.status_code == 405
    _assert_envelope(response, "method_not_allowed")


def test_request_id_is_echoed_on_errors(client: TestClient) -> None:
    response = client.get("/api/v1/nope", headers={"X-Request-ID": "rid-42"})
    assert response.headers["X-Request-ID"] == "rid-42"
    assert json.loads(response.text)["error"]["code"] == "not_found"


def test_unexpected_parser_error_is_500_without_details(migrated_db_url: str) -> None:
    def broken(data: bytes):  # type: ignore[no-untyped-def]
        raise RuntimeError("secret internal detail")

    app = create_app(Settings(database_url=migrated_db_url), parsers={".md": broken})
    with TestClient(app, raise_server_exceptions=False) as client:
        cid = _collection(client)
        response = _upload(client, cid, _files(("a.md", "x")))
    assert response.status_code == 500
    _assert_envelope(response, "internal_error")
    assert "secret internal detail" not in response.text
    assert _count(migrated_db_url) == 0


def test_invalid_utf8_is_parse_failed_422(client: TestClient) -> None:
    cid = _collection(client)
    response = _upload(client, cid, [("files", ("a.md", b"\xff\xfe"))])
    assert response.status_code == 422
    _assert_envelope(response, "parse_failed")


def test_filename_with_control_chars_is_422(client: TestClient) -> None:
    cid = _collection(client)
    # httpx would percent-encode the tab, so send the raw byte in the multipart header.
    body = (
        b'--b\r\nContent-Disposition: form-data; name="files"; filename="a\tb.md"\r\n\r\n'
        b"x\r\n--b--\r\n"
    )
    response = client.post(
        f"/api/v1/collections/{cid}/documents",
        content=body,
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 422
    _assert_envelope(response, "validation_error")


def test_filename_length_boundary(client: TestClient) -> None:
    cid = _collection(client)
    ok = _upload(client, cid, _files(("a" * 252 + ".md", "x")))
    too_long = _upload(client, cid, _files(("a" * 253 + ".md", "y")))
    assert ok.status_code == 200
    assert too_long.status_code == 422


def test_collection_name_with_control_chars_is_422(client: TestClient) -> None:
    response = client.post("/api/v1/collections", json={"name": "a\nb"})
    assert response.status_code == 422
    _assert_envelope(response, "validation_error")


def test_outcomes_follow_request_order_despite_hash_ordered_inserts(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _collection(client)
    names = [f"{i}.md" for i in range(6)]
    files = _files(*[(n, f"content-{n}") for n in names], ("again.md", "content-0.md"))
    docs = _upload(client, cid, files).json()["documents"]

    assert [d["filename"] for d in docs] == [*names, "0.md"]
    assert [d["status"] for d in docs] == ["created"] * 6 + ["duplicate"]
    assert docs[6]["id"] == docs[0]["id"]
    assert _count(migrated_db_url) == 6


def test_upload_txt_and_text_pdf_with_real_parsers(migrated_db_url: str) -> None:
    from fakes import make_pdf

    from evidencerag.interfaces.parsers import PARSERS

    with TestClient(create_app(Settings(database_url=migrated_db_url), parsers=PARSERS)) as c:
        cid = _collection(c)
        files: Files = [
            ("files", ("a.txt", b"hello\r\nworld")),
            ("files", ("b.pdf", make_pdf(["Some text"]))),
        ]
        response = _upload(c, cid, files)
        assert response.status_code == 200
        versions = [d["parser_version"] for d in response.json()["documents"]]
        assert versions == ["txt-0.1.1", "pdf-0.3.0"]


def test_scanned_pdf_is_422_not_500(migrated_db_url: str) -> None:
    from fakes import make_pdf

    from evidencerag.interfaces.parsers import PARSERS

    with TestClient(create_app(Settings(database_url=migrated_db_url), parsers=PARSERS)) as c:
        cid = _collection(c)
        response = _upload(c, cid, [("files", ("s.pdf", make_pdf([None])))])
        assert response.status_code == 422
        assert "scanned PDFs are not supported" in response.json()["error"]["message"]
        assert _count(migrated_db_url) == 0


def test_a_full_parse_queue_is_503_busy_with_retry_after(client: TestClient) -> None:
    cid = _collection(client)
    queue = client.app.state.parse_queue  # type: ignore[attr-defined]
    places = [queue.admit({"small"}) for _ in range(8)]
    for place in places:
        place.__enter__()
    big_enough = "x" * (256 * 1024 + 1)
    response = _upload(client, cid, _files(("a.md", big_enough)))
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "15"
    _assert_envelope(response, "busy")
    # Light text needs no place, and a freed place is used again.
    assert _upload(client, cid, _files(("b.md", "small"))).status_code == 200
    places[0].__exit__(None, None, None)
    assert _upload(client, cid, _files(("a.md", big_enough))).status_code == 200
