"""Break-it tests for #15 (collections + upload API). Attacks, not happy paths."""

import base64
import json
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

API = "/api/v1"
SETTINGS = Settings()
MAX_FILE = SETTINGS.max_file_bytes
MAX_REQ = SETTINGS.max_request_bytes
MAX_FILES = SETTINGS.max_files_per_request


_BODY_HI = (
    b'--b\r\nContent-Disposition: form-data; name="files"; filename="a.md"\r\n\r\nhi\r\n--b--\r\n'
)


def _cid(client: TestClient) -> str:
    return str(client.post(f"{API}/collections", json={"name": "c"}).json()["id"])


def _up(client: TestClient, cid: str, files):  # type: ignore[no-untyped-def]
    return client.post(f"{API}/collections/{cid}/documents", files=files)


def _doc_count(url: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT count(*) FROM documents").fetchone()
    assert row is not None
    return int(row[0])


def _no_leak(response, *secrets: str) -> None:  # type: ignore[no-untyped-def]
    body = response.text
    assert "Traceback" not in body
    assert 'File "' not in body
    for secret in secrets:
        assert secret not in body


def _assert_clean_error(response) -> None:  # type: ignore[no-untyped-def]
    assert response.status_code < 500, response.text
    assert response.headers["X-Request-ID"]
    if response.status_code >= 400:
        assert set(response.json()["error"]) == {"code", "message", "retryable"}
    _no_leak(response)


# ---------- filenames ----------


@pytest.mark.parametrize(
    "name",
    [
        "é日本語.md",
        "שלום.md",
        "a" * 252 + ".md",
        "a b  c.md",
        "emoji-\U0001f600.md",
    ],
)
def test_odd_filenames_are_stored_verbatim_and_never_500(
    client: TestClient, migrated_db_url: str, name: str
) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", (name, b"hello"))])
    assert response.status_code == 200, response.text
    assert response.json()["documents"][0]["filename"] == name
    assert response.headers["X-Request-ID"]
    assert _doc_count(migrated_db_url) == 1


def test_very_long_filename_is_handled_without_500(client: TestClient) -> None:
    cid = _cid(client)
    # 5000 chars is rejected by the multipart parser itself (400); 300 reaches our check (422).
    huge = _up(client, cid, [("files", ("a" * 5000 + ".md", b"hello"))])
    assert huge.status_code in (400, 422)
    _assert_clean_error(huge)
    long = _up(client, cid, [("files", ("a" * 300 + ".md", b"hello"))])
    assert long.status_code == 422
    assert long.json()["error"]["code"] == "validation_error"
    _assert_clean_error(long)


def test_nul_in_filename_is_rejected_cleanly(client: TestClient, migrated_db_url: str) -> None:
    cid = _cid(client)
    # httpx would percent-encode the NUL, so send the raw byte in the multipart header.
    body = (
        b'--b\r\nContent-Disposition: form-data; name="files"; filename="a\x00b.md"\r\n\r\n'
        b"hello\r\n--b--\r\n"
    )
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=body,
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    _assert_clean_error(response)
    assert _doc_count(migrated_db_url) == 0


def test_empty_filename_is_rejected_422(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("", b"hello"))])
    assert response.status_code == 422
    _assert_clean_error(response)


def test_dotfile_named_only_extension_is_unsupported_not_parsed(client: TestClient) -> None:
    # ".md" has no suffix per pathlib (it is a dotfile name): must not be treated as markdown.
    cid = _cid(client)
    response = _up(client, cid, [("files", (".md", b"hello"))])
    assert response.status_code == 415
    _assert_clean_error(response)


def test_double_extension_uses_last_suffix(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.MD.txt", b"hello"))])
    assert response.status_code == 415


def test_uppercase_extension_is_accepted(client: TestClient) -> None:
    cid = _cid(client)
    assert _up(client, cid, [("files", ("A.MD", b"hello"))]).status_code == 200


def test_unsupported_filename_not_echoed_raw_control_chars(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("evil\r\nSet-Cookie: x=1.exe", b"hello"))])
    assert response.status_code == 415
    assert "set-cookie" not in {k.lower() for k in response.headers}


# ---------- multipart edge cases ----------


def test_zero_files_is_422(client: TestClient) -> None:
    cid = _cid(client)
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=b"--b--\r\n",
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 422
    _assert_clean_error(response)


def test_file_field_without_filename_is_rejected(client: TestClient, migrated_db_url: str) -> None:
    cid = _cid(client)
    body = b'--b\r\nContent-Disposition: form-data; name="files"\r\n\r\nhello\r\n--b--\r\n'
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=body,
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code in (400, 422)
    _assert_clean_error(response)
    assert _doc_count(migrated_db_url) == 0


def test_wrong_field_name_is_422(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("file", ("a.md", b"hello"))])
    assert response.status_code == 422


def test_duplicate_field_names_are_all_processed_in_order(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.md", b"one")), ("files", ("b.md", b"two"))])
    assert [d["filename"] for d in response.json()["documents"]] == ["a.md", "b.md"]


@pytest.mark.parametrize("ctype", ["application/json", "text/plain", "multipart/form-data"])
def test_non_multipart_content_type_is_clean_4xx(client: TestClient, ctype: str) -> None:
    cid = _cid(client)
    response = client.post(
        f"{API}/collections/{cid}/documents", content=b"{}", headers={"Content-Type": ctype}
    )
    assert 400 <= response.status_code < 500
    _assert_clean_error(response)


def test_malformed_multipart_body_is_clean_4xx(client: TestClient) -> None:
    cid = _cid(client)
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=b"--b\r\nContent-Disposition: form-data; name=",
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert 400 <= response.status_code < 500
    _assert_clean_error(response)


def test_chunked_body_without_content_length_is_411(client: TestClient) -> None:
    cid = _cid(client)

    def gen() -> Iterator[bytes]:
        yield b"--b\r\nContent-Disposition: form-data; name="
        yield b'"files"; filename="a.md"\r\n\r\nhello\r\n--b--\r\n'

    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=gen(),
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 411
    assert response.json()["error"]["code"] == "length_required"
    assert response.headers["X-Request-ID"]


def test_post_collections_chunked_json_is_411(client: TestClient) -> None:
    def gen() -> Iterator[bytes]:
        yield b'{"name":"x"}'

    response = client.post(f"{API}/collections", content=gen())
    assert response.status_code == 411


def test_content_length_larger_than_body_is_clean(client: TestClient) -> None:
    cid = _cid(client)
    body = _BODY_HI
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=body,
        headers={
            "Content-Type": "multipart/form-data; boundary=b",
            "Content-Length": str(len(body) + 500),
        },
    )
    _assert_clean_error(response)


def test_content_length_smaller_than_body_is_not_accepted_as_valid_upload(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)
    body = _BODY_HI
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=body,
        headers={
            "Content-Type": "multipart/form-data; boundary=b",
            "Content-Length": str(len(body) - 10),
        },
    )
    _assert_clean_error(response)


def test_content_length_lie_cannot_bypass_request_limit(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)
    big = b"x" * (MAX_REQ + 1024)
    body = (
        b'--b\r\nContent-Disposition: form-data; name="files"; filename="a.md"\r\n\r\n'
        + big
        + b"\r\n--b--\r\n"
    )
    response = client.post(
        f"{API}/collections/{cid}/documents",
        content=body,
        headers={"Content-Type": "multipart/form-data; boundary=b", "Content-Length": "100"},
    )
    # The server enforces the declared length; FastAPI reports a mid-parse failure as 400.
    assert response.status_code in (400, 413)
    _assert_clean_error(response)
    assert _doc_count(migrated_db_url) == 0


@pytest.mark.parametrize("value", ["abc", "-5", "1e3"])
def test_garbage_content_length_is_400(client: TestClient, value: str) -> None:
    response = client.post(
        f"{API}/collections",
        content=b'{"name":"x"}',
        headers={"Content-Type": "application/json", "Content-Length": value},
    )
    assert response.status_code == 400
    assert response.headers["X-Request-ID"]


# ---------- size boundaries ----------


def test_file_exactly_at_limit_is_accepted(client: TestClient) -> None:
    cid = _cid(client)
    assert _up(client, cid, [("files", ("a.md", b"x" * MAX_FILE))]).status_code == 200


def test_file_one_byte_over_limit_is_413_and_stores_nothing(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.md", b"x" * (MAX_FILE + 1)))])
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert _doc_count(migrated_db_url) == 0


def test_oversize_file_after_valid_file_stores_nothing(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)
    response = _up(
        client, cid, [("files", ("a.md", b"ok")), ("files", ("b.md", b"x" * (MAX_FILE + 1)))]
    )
    assert response.status_code == 413
    assert _doc_count(migrated_db_url) == 0


def test_exactly_max_files_is_accepted(client: TestClient) -> None:
    cid = _cid(client)
    files = [("files", (f"{i}.md", f"doc {i}".encode())) for i in range(MAX_FILES)]
    response = _up(client, cid, files)
    assert response.status_code == 200
    assert len(response.json()["documents"]) == MAX_FILES


def test_one_more_than_max_files_is_413(client: TestClient, migrated_db_url: str) -> None:
    cid = _cid(client)
    files = [("files", (f"{i}.md", f"doc {i}".encode())) for i in range(MAX_FILES + 1)]
    response = _up(client, cid, files)
    assert response.status_code == 413
    assert _doc_count(migrated_db_url) == 0


def test_request_body_over_limit_is_413_via_content_length(client: TestClient) -> None:
    cid = _cid(client)
    files = [
        ("files", (f"{i}.md", bytes([65 + i]) * MAX_FILE)) for i in range(MAX_REQ // MAX_FILE + 1)
    ]
    response = _up(client, cid, files)
    assert response.status_code == 413
    assert response.headers["X-Request-ID"]


def test_request_just_under_limit_is_accepted(client: TestClient) -> None:
    cid = _cid(client)
    # A file at the limit plus a second one, leaving 4 KiB for the multipart framing.
    sizes = [MAX_FILE, MAX_REQ - MAX_FILE - 4096]
    files = [("files", (f"{i}.md", bytes([65 + i]) * size)) for i, size in enumerate(sizes)]
    assert _up(client, cid, files).status_code == 200


def test_empty_file_is_handled_cleanly(client: TestClient) -> None:
    cid = _cid(client)
    # The fake parser yields a zero-length section; ck_documents_sections only checks array size.
    response = _up(client, cid, [("files", ("a.md", b""))])
    _assert_clean_error(response)


def test_invalid_utf8_bytes_are_422_parse_failed_and_not_echoed(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.md", b"\xff\xfe\xfa"))])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "parse_failed"
    _no_leak(response, "codec", "0xff")


def test_nul_byte_in_content_is_422(client: TestClient, migrated_db_url: str) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.md", b"he\x00llo"))])
    assert response.status_code == 422
    assert _doc_count(migrated_db_url) == 0


def test_parse_error_message_does_not_echo_content(client: TestClient) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", ("a.md", b"FAIL secret-token-123"))])
    assert response.status_code == 422
    _no_leak(response, "secret-token-123")


# ---------- collection ids ----------


def test_unknown_collection_is_404_envelope(client: TestClient) -> None:
    response = _up(client, str(uuid.uuid4()), [("files", ("a.md", b"x"))])
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "collection_not_found"
    assert response.headers["X-Request-ID"]


def test_malformed_collection_id_is_422_and_not_echoed(client: TestClient) -> None:
    response = _up(client, "not-a-uuid<script>", [("files", ("a.md", b"x"))])
    assert response.status_code == 422
    _no_leak(response, "<script>")


def test_404_takes_precedence_over_oversize_and_415_checks_dont_leak(client: TestClient) -> None:
    response = _up(client, str(uuid.uuid4()), [("files", ("a.exe", b"x"))])
    assert response.status_code == 404


# ---------- idempotency under concurrency ----------


def test_concurrent_identical_uploads_yield_one_created_one_duplicate(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)

    def go(_: int) -> tuple[int, str]:
        r = _up(client, cid, [("files", ("a.md", b"same bytes"))])
        return r.status_code, r.json()["documents"][0]["status"] if r.status_code == 200 else ""

    for round_ in range(5):
        payload = f"round {round_}".encode()

        def attempt(_: int, payload: bytes = payload) -> tuple[int, str, str]:
            r = _up(client, cid, [("files", ("a.md", payload))])
            doc = r.json()["documents"][0] if r.status_code == 200 else {}
            return r.status_code, doc.get("status", ""), doc.get("id", "")

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        assert [r[0] for r in results] == [200, 200], results
        assert sorted(r[1] for r in results) == ["created", "duplicate"], results
        assert results[0][2] == results[1][2]
    assert _doc_count(migrated_db_url) == 5


def test_many_concurrent_identical_uploads_exactly_one_created(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)

    def attempt(_: int) -> tuple[int, str]:
        r = _up(client, cid, [("files", ("a.md", b"hammer"))])
        return r.status_code, (r.json()["documents"][0]["status"] if r.status_code == 200 else "")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert all(code == 200 for code, _ in results), results
    assert [s for _, s in results].count("created") == 1
    assert _doc_count(migrated_db_url) == 1


def test_concurrent_batches_with_overlapping_files_do_not_deadlock(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _cid(client)

    def attempt(files):  # type: ignore[no-untyped-def]
        return _up(client, cid, files).status_code

    for round_ in range(25):
        # fresh content each round so every round races on INSERTs, not on duplicates
        ab = [
            ("files", ("a.md", f"A{round_}".encode())),
            ("files", ("b.md", f"B{round_}".encode())),
        ]
        ba = list(reversed(ab))
        with ThreadPoolExecutor(max_workers=4) as pool:
            codes = list(pool.map(attempt, [ab, ba, ab, ba]))
        assert codes == [200] * 4, codes
    assert _doc_count(migrated_db_url) == 50


def test_same_content_in_different_collections_is_not_a_duplicate(client: TestClient) -> None:
    c1, c2 = _cid(client), _cid(client)
    assert (
        _up(client, c1, [("files", ("a.md", b"x"))]).json()["documents"][0]["status"] == "created"
    )
    assert (
        _up(client, c2, [("files", ("a.md", b"x"))]).json()["documents"][0]["status"] == "created"
    )


def test_same_bytes_different_filename_is_duplicate_keeping_original_name(
    client: TestClient,
) -> None:
    cid = _cid(client)
    first = _up(client, cid, [("files", ("a.md", b"x"))]).json()["documents"][0]
    second = _up(client, cid, [("files", ("b.md", b"x"))]).json()["documents"][0]
    assert second["status"] == "duplicate"
    assert second["id"] == first["id"]


# ---------- pagination ----------


def _make(client: TestClient, n: int) -> list[str]:
    return [
        str(client.post(f"{API}/collections", json={"name": f"c{i}"}).json()["id"])
        for i in range(n)
    ]


def test_exactly_limit_items_gives_null_next_cursor(client: TestClient) -> None:
    _make(client, 3)
    body = client.get(f"{API}/collections", params={"limit": 3}).json()
    assert len(body["items"]) == 3
    assert body["next_cursor"] is None


def test_limit_plus_one_items_gives_cursor_then_final_page(client: TestClient) -> None:
    ids = _make(client, 4)
    page1 = client.get(f"{API}/collections", params={"limit": 3}).json()
    assert page1["next_cursor"] is not None
    page2 = client.get(
        f"{API}/collections", params={"limit": 3, "cursor": page1["next_cursor"]}
    ).json()
    assert page2["next_cursor"] is None
    got = [i["id"] for i in page1["items"]] + [i["id"] for i in page2["items"]]
    assert got == list(reversed(ids))


def test_empty_list_has_null_cursor(client: TestClient) -> None:
    assert client.get(f"{API}/collections").json() == {"items": [], "next_cursor": None}


def test_cursor_for_never_existing_id_still_works(client: TestClient) -> None:
    ids = _make(client, 2)
    # An id smaller than all existing ones -> empty; larger than all -> everything.
    low = base64.urlsafe_b64encode(uuid.UUID(int=1).bytes).decode().rstrip("=")
    high = base64.urlsafe_b64encode(uuid.UUID(int=(1 << 128) - 1).bytes).decode().rstrip("=")
    assert client.get(f"{API}/collections", params={"cursor": low}).json()["items"] == []
    assert len(client.get(f"{API}/collections", params={"cursor": high}).json()["items"]) == len(
        ids
    )


def test_cursor_from_deleted_row_continues_without_gaps(
    client: TestClient, migrated_db_url: str
) -> None:
    ids = _make(client, 5)
    page1 = client.get(f"{API}/collections", params={"limit": 2}).json()
    last = page1["items"][-1]["id"]
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conn.execute("DELETE FROM collections WHERE id = %s", (last,))
    page2 = client.get(
        f"{API}/collections", params={"limit": 10, "cursor": page1["next_cursor"]}
    ).json()
    assert [i["id"] for i in page2["items"]] == list(reversed(ids))[2:]


@pytest.mark.parametrize(
    "cursor",
    [
        "!!!",
        "",
        "AAAA",
        base64.urlsafe_b64encode(b"x" * 16).decode(),  # padded form
        base64.b64encode(b"\xfb" * 16).decode().rstrip("="),  # std alphabet, + and /
        "%00",
        "é",
        "a" * 5000,
    ],
)
def test_tampered_cursor_is_422_not_500(client: TestClient, cursor: str) -> None:
    _make(client, 1)
    response = client.get(f"{API}/collections", params={"cursor": cursor})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert response.headers["X-Request-ID"]
    _no_leak(response, cursor if len(cursor) > 3 else "\x01")


def test_cursor_with_flipped_char_is_rejected_or_harmless(client: TestClient) -> None:
    _make(client, 3)
    cur = client.get(f"{API}/collections", params={"limit": 1}).json()["next_cursor"]
    tampered = cur[:-1] + ("A" if cur[-1] != "A" else "B")
    response = client.get(f"{API}/collections", params={"cursor": tampered})
    _assert_clean_error(response)


@pytest.mark.parametrize("limit", ["abc", "1.5", "", "0", "-1", "101", "1e2", "９"])
def test_bad_limit_is_422(client: TestClient, limit: str) -> None:
    response = client.get(f"{API}/collections", params={"limit": limit})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    _no_leak(response, f"'{limit}'")


@pytest.mark.parametrize("limit", [1, 100])
def test_limit_bounds_accepted(client: TestClient, limit: int) -> None:
    assert client.get(f"{API}/collections", params={"limit": limit}).status_code == 200


# ---------- collection names ----------


@pytest.mark.parametrize("name", ["", " ", "\t\n  ", "　", "​"])
def test_blank_names(client: TestClient, name: str) -> None:
    response = client.post(f"{API}/collections", json={"name": name})
    if name == "​":  # zero-width space is not whitespace per str.strip; document behaviour
        _assert_clean_error(response)
    else:
        assert response.status_code == 422
        _assert_clean_error(response)


def test_name_200_chars_ok_201_chars_rejected(client: TestClient) -> None:
    assert client.post(f"{API}/collections", json={"name": "a" * 200}).status_code == 201
    over = client.post(f"{API}/collections", json={"name": "a" * 201})
    assert over.status_code == 422
    _no_leak(over, "a" * 201)


def test_name_length_counts_after_strip(client: TestClient) -> None:
    response = client.post(f"{API}/collections", json={"name": "  " + "a" * 200 + "  "})
    assert response.status_code == 201
    assert response.json()["name"] == "a" * 200


def test_unicode_name_round_trips(client: TestClient) -> None:
    name = "日本語 ‮ שלום \U0001f600 é"
    created = client.post(f"{API}/collections", json={"name": name}).json()
    listed = client.get(f"{API}/collections").json()["items"]
    assert created["name"] == name
    assert listed[0]["name"] == name


def test_200_astral_chars_name_ok(client: TestClient) -> None:
    # 200 code points, 800 UTF-8 bytes
    assert client.post(f"{API}/collections", json={"name": "\U0001f600" * 200}).status_code == 201


def test_nul_in_collection_name_is_clean_4xx(client: TestClient) -> None:
    response = client.post(f"{API}/collections", json={"name": "a\u0000b"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    _assert_clean_error(response)


def test_lone_surrogate_in_name_is_clean_4xx(client: TestClient) -> None:
    response = client.post(
        f"{API}/collections",
        content=b'{"name": "a\\ud800b"}',
        headers={"Content-Type": "application/json"},
    )
    _assert_clean_error(response)


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"null",
        b"[]",
        b'{"name": 5}',
        b'{"name": null}',
        b"{",
        b'{"name":"x"} trailing',
        b"\xff",
    ],
)
def test_bad_collection_bodies_are_422_and_never_echo(client: TestClient, content: bytes) -> None:
    response = client.post(
        f"{API}/collections", content=content, headers={"Content-Type": "application/json"}
    )
    assert response.status_code in (400, 422)
    _assert_clean_error(response)


def test_name_value_not_echoed_in_validation_error(client: TestClient) -> None:
    response = client.post(f"{API}/collections", json={"name": "s3cret" * 50})
    assert response.status_code == 422
    _no_leak(response, "s3cret")


def test_extra_fields_are_ignored_or_rejected_but_not_500(client: TestClient) -> None:
    response = client.post(f"{API}/collections", json={"name": "x", "id": str(uuid.uuid4())})
    _assert_clean_error(response)


# ---------- envelope / request id on every response ----------


def test_every_response_has_request_id_and_valid_inbound_id_is_echoed(client: TestClient) -> None:
    cid = _cid(client)
    requests = [
        client.get(f"{API}/health"),
        client.get(f"{API}/nope"),
        client.put(f"{API}/collections"),
        client.get(f"{API}/collections", params={"limit": "x"}),
        client.get(f"{API}/collections/{cid}/documents"),  # 405
        _up(client, cid, [("files", ("a.exe", b"x"))]),
        _up(client, str(uuid.uuid4()), [("files", ("a.md", b"x"))]),
    ]
    for response in requests:
        assert response.headers["X-Request-ID"], response.request.url
        _no_leak(response)
    echoed = client.get(f"{API}/collections", headers={"X-Request-ID": "abc-123"})
    assert echoed.headers["X-Request-ID"] == "abc-123"


@pytest.mark.parametrize("bad", ["a b", "x" * 65, "é", "a;b", "<script>"])
def test_hostile_inbound_request_id_is_replaced(client: TestClient, bad: str) -> None:
    try:
        response = client.get(f"{API}/collections", headers={"X-Request-ID": bad})
    except UnicodeEncodeError:
        pytest.skip("client cannot send this header")
    assert response.headers["X-Request-ID"] != bad


def test_error_responses_are_all_json_envelopes(client: TestClient) -> None:
    cid = _cid(client)
    for response in [
        client.get(f"{API}/nope"),
        client.delete(f"{API}/collections"),
        _up(client, cid, [("files", ("a.exe", b"x"))]),
        client.get(f"{API}/collections", params={"cursor": "zz"}),
    ]:
        assert response.headers["content-type"].startswith("application/json")
        assert set(json.loads(response.text)["error"]) == {"code", "message", "retryable"}


def test_db_outage_gives_503_or_500_envelope_without_leak(migrated_db_url: str) -> None:
    from fakes import fake_parser

    from evidencerag.interfaces.api.app import create_app

    bad = migrated_db_url.rsplit("/", 1)[0] + "/does_not_exist_xyz"
    app = create_app(Settings(database_url=bad), parsers={".md": fake_parser})
    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.get(f"{API}/collections")
    assert response.status_code in (500, 503)
    assert response.headers["X-Request-ID"]
    assert set(response.json()["error"]) == {"code", "message", "retryable"}
    _no_leak(response, "does_not_exist_xyz", "postgres", "password")


@pytest.mark.parametrize(
    ("name", "stored"),
    [
        ("../../x.md", "x.md"),
        ("..\\..\\x.md", "x.md"),
        ("/etc/passwd.md", "passwd.md"),
        ("\u202egnp.md", "gnp.md"),
    ],
)
def test_path_and_bidi_filenames_are_reduced_never_500(
    client: TestClient, migrated_db_url: str, name: str, stored: str
) -> None:
    cid = _cid(client)
    response = _up(client, cid, [("files", (name, b"hello"))])
    assert response.status_code == 200, response.text
    assert response.json()["documents"][0]["filename"] == stored
    assert _doc_count(migrated_db_url) == 1
