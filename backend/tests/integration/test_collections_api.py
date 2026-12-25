import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration


def _create(client: TestClient, name: str) -> dict[str, str]:
    response = client.post("/api/v1/collections", json={"name": name})
    assert response.status_code == 201, response.text
    body: dict[str, str] = response.json()
    return body


def test_create_returns_201_with_fields(client: TestClient) -> None:
    body = _create(client, "  Docs  ")
    assert body["name"] == "Docs"
    assert {"id", "created_at"} <= body.keys()


@pytest.mark.parametrize("payload", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 201}])
def test_create_validation_error_is_envelope_without_echo(
    client: TestClient, payload: dict[str, str]
) -> None:
    response = client.post("/api/v1/collections", json=payload)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["retryable"] is False
    assert "x" * 50 not in response.text


def test_validation_error_does_not_echo_input(client: TestClient) -> None:
    response = client.get("/api/v1/collections", params={"limit": "SECRET-VALUE"})
    assert response.status_code == 422
    assert "SECRET-VALUE" not in response.text


def test_list_is_newest_first_and_paginates(client: TestClient) -> None:
    created = [_create(client, f"c{i}")["id"] for i in range(5)]

    first = client.get("/api/v1/collections", params={"limit": 2}).json()
    assert [c["id"] for c in first["items"]] == created[::-1][:2]
    assert first["next_cursor"]

    second = client.get(
        "/api/v1/collections", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert [c["id"] for c in second["items"]] == created[::-1][2:4]

    third = client.get(
        "/api/v1/collections", params={"limit": 2, "cursor": second["next_cursor"]}
    ).json()
    assert [c["id"] for c in third["items"]] == created[::-1][4:]
    assert third["next_cursor"] is None


def test_list_exact_page_has_no_next_cursor(client: TestClient) -> None:
    _create(client, "a")
    _create(client, "b")
    body = client.get("/api/v1/collections", params={"limit": 2}).json()
    assert len(body["items"]) == 2
    assert body["next_cursor"] is None


def test_list_empty(client: TestClient) -> None:
    assert client.get("/api/v1/collections").json() == {"items": [], "next_cursor": None}


@pytest.mark.parametrize("limit", [0, 101, -1])
def test_list_limit_bounds(client: TestClient, limit: int) -> None:
    assert client.get("/api/v1/collections", params={"limit": limit}).status_code == 422


def test_list_invalid_cursor_is_422(client: TestClient) -> None:
    response = client.get("/api/v1/collections", params={"cursor": "garbage!"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ---------- rename / delete (#52) ----------

MISSING_ID = "00000000-0000-7000-8000-000000000000"


def _upload_doc(client: TestClient, cid: str, name: str = "a.md", text: str = "hello") -> int:
    response = client.post(
        f"/api/v1/collections/{cid}/documents", files=[("files", (name, text.encode()))]
    )
    return response.status_code


def _ids(client: TestClient) -> list[str]:
    return [c["id"] for c in client.get("/api/v1/collections").json()["items"]]


def test_rename_ok_strips_and_persists(client: TestClient) -> None:
    created = _create(client, "old")
    response = client.patch(f"/api/v1/collections/{created['id']}", json={"name": "  new  "})
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "new"
    assert body["id"] == created["id"]
    assert body["created_at"] == created["created_at"]
    assert client.get("/api/v1/collections").json()["items"][0]["name"] == "new"


@pytest.mark.parametrize(
    "payload",
    [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 201}, {"name": "a\x00b"}, {"name": "a\nb"}],
)
def test_rename_validation_error(client: TestClient, payload: dict[str, str]) -> None:
    created = _create(client, "keep")
    response = client.patch(f"/api/v1/collections/{created['id']}", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "x" * 50 not in response.text
    assert client.get("/api/v1/collections").json()["items"][0]["name"] == "keep"


def test_rename_unknown_is_404(client: TestClient) -> None:
    response = client.patch(f"/api/v1/collections/{MISSING_ID}", json={"name": "n"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "collection_not_found"


def test_rename_malformed_uuid_is_422(client: TestClient) -> None:
    response = client.patch("/api/v1/collections/not-a-uuid", json={"name": "n"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_delete_empty_is_204_then_gone(client: TestClient) -> None:
    keep = _create(client, "keep")["id"]
    gone = _create(client, "gone")["id"]
    response = client.delete(f"/api/v1/collections/{gone}")
    assert response.status_code == 204
    assert response.content == b""
    assert _ids(client) == [keep]
    again = client.delete(f"/api/v1/collections/{gone}")
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "collection_not_found"


def test_delete_unknown_is_404(client: TestClient) -> None:
    response = client.delete(f"/api/v1/collections/{MISSING_ID}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "collection_not_found"


def test_delete_malformed_uuid_is_422(client: TestClient) -> None:
    response = client.delete("/api/v1/collections/not-a-uuid")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_delete_blocked_by_in_flight_document_insert_is_409(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _create(client, "busy")["id"]
    with psycopg.connect(migrated_db_url, connect_timeout=10) as other:
        other.execute("SET lock_timeout = '20s'")
        other.execute(
            "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
            " text, sections) VALUES (%s, 'x.md', 'h', 'v', 't', '[{}]')",
            (cid,),
        )  # transaction stays open: holds a lock on the collection row
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(lambda: client.delete(f"/api/v1/collections/{cid}"))
            time.sleep(0.5)  # let DELETE reach the lock wait
            assert not fut.done()
            other.commit()
            response = fut.result(timeout=20)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "collection_not_empty"
    assert cid in _ids(client)


def test_delete_non_empty_is_409_and_nothing_changes(client: TestClient) -> None:
    cid = _create(client, "full")["id"]
    assert _upload_doc(client, cid) == 200
    response = client.delete(f"/api/v1/collections/{cid}")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "collection_not_empty"
    assert error["retryable"] is False
    assert _ids(client) == [cid]
    # Still usable: a second upload to the same collection succeeds.
    assert _upload_doc(client, cid, "b.md", "other") == 200


def test_concurrent_upload_and_delete_never_500(client: TestClient) -> None:
    for i in range(10):
        cid = _create(client, f"race{i}")["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            up = pool.submit(_upload_doc, client, cid, f"f{i}.md", f"text{i}")
            de = pool.submit(lambda c=cid: client.delete(f"/api/v1/collections/{c}").status_code)
            up_status, del_status = up.result(), de.result()
        assert up_status in (200, 404)
        assert del_status in (204, 409)
        # Consistent outcome: deleted xor still present with its document.
        if del_status == 204:
            assert cid not in _ids(client)
        else:
            assert up_status == 200
            assert cid in _ids(client)


def test_list_has_document_count_and_active_build_id(client: TestClient) -> None:
    empty = _create(client, "empty")["id"]
    full = _create(client, "full")["id"]
    for name, text in [("a.md", "one"), ("b.md", "two")]:
        r = client.post(
            f"/api/v1/collections/{full}/documents", files=[("files", (name, text.encode()))]
        )
        assert r.status_code == 200, r.text
    items = {c["id"]: c for c in client.get("/api/v1/collections").json()["items"]}
    assert items[empty]["document_count"] == 0
    assert items[full]["document_count"] == 2
    assert items[full]["active_build_id"] is None
    assert items[full]["test_data"] is False


def test_list_documents_and_404(client: TestClient) -> None:
    cid = _create(client, "docs")["id"]
    assert client.get(f"/api/v1/collections/{cid}/documents").json() == {"items": []}
    for name, text in [("a.md", "hello"), ("b.md", "hi")]:
        client.post(
            f"/api/v1/collections/{cid}/documents", files=[("files", (name, text.encode()))]
        )
    items = client.get(f"/api/v1/collections/{cid}/documents").json()["items"]
    assert [d["filename"] for d in items] == ["a.md", "b.md"]
    assert {"id", "content_hash", "created_at", "char_count"} <= items[0].keys()
    missing = client.get("/api/v1/collections/00000000-0000-7000-8000-000000000000/documents")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "collection_not_found"
