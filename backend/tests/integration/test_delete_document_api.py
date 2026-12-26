import asyncio
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection

from evidencerag.adapters.storage import index_builds

pytestmark = pytest.mark.integration

MISSING_ID = "00000000-0000-7000-8000-000000000000"


def _collection(client: TestClient, name: str = "c") -> str:
    return str(client.post("/api/v1/collections", json={"name": name}).json()["id"])


def _upload(client: TestClient, cid: str, name: str = "a.md", text: str = "hello") -> str:
    response = client.post(
        f"/api/v1/collections/{cid}/documents", files=[("files", (name, text.encode()))]
    )
    assert response.status_code == 200, response.text
    return str(response.json()["documents"][0]["id"])


def _url(cid: str, did: str) -> str:
    return f"/api/v1/collections/{cid}/documents/{did}"


def test_delete_document_204_then_404_then_collection_deletable(client: TestClient) -> None:
    cid = _collection(client)
    did = _upload(client, cid)
    assert client.delete(f"/api/v1/collections/{cid}").status_code == 409
    response = client.delete(_url(cid, did))
    assert response.status_code == 204
    assert response.content == b""
    again = client.delete(_url(cid, did))
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "document_not_found"
    assert client.delete(f"/api/v1/collections/{cid}").status_code == 204


def test_delete_document_from_other_collection_is_404_and_kept(client: TestClient) -> None:
    a, b = _collection(client, "a"), _collection(client, "b")
    did = _upload(client, a)
    assert client.delete(_url(b, did)).status_code == 404
    assert client.delete(f"/api/v1/collections/{a}").status_code == 409  # document still there


def test_delete_document_unknown_collection_is_404(client: TestClient) -> None:
    response = client.delete(_url(MISSING_ID, MISSING_ID))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "collection_not_found"


def test_delete_document_malformed_ids_are_422(client: TestClient) -> None:
    cid = _collection(client)
    assert client.delete(_url(cid, "nope")).status_code == 422
    assert client.delete(_url("nope", MISSING_ID)).status_code == 422


def test_delete_document_referenced_by_a_build_is_409(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _collection(client)
    did = _upload(client, cid)

    async def make_build() -> None:
        async with await AsyncConnection.connect(migrated_db_url) as conn:
            build = await index_builds.start(
                conn,
                collection_id=UUID(cid),
                doc_set_hash="d",
                config_hash="c",
                chunker_config={},
                embed_model="m",
                embed_revision="r",
                environment={},
            )
            await index_builds.add_documents(conn, build.id, [UUID(did)])
            await conn.commit()

    asyncio.run(make_build())
    response = client.delete(_url(cid, did))
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "document_in_use"
    assert error["retryable"] is False
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conn.execute("DELETE FROM index_build_documents")
    assert client.delete(_url(cid, did)).status_code == 204


def test_concurrent_delete_of_same_document_is_one_204_rest_404(client: TestClient) -> None:
    from concurrent.futures import ThreadPoolExecutor

    cid = _collection(client)
    did = _upload(client, cid)
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(pool.map(lambda _: client.delete(_url(cid, did)).status_code, range(8)))
    assert codes == [204] + [404] * 7


def test_delete_document_removes_its_row_and_sections(
    client: TestClient, migrated_db_url: str
) -> None:
    cid = _collection(client)
    did = _upload(client, cid)
    assert client.delete(_url(cid, did)).status_code == 204
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        row = conn.execute("SELECT count(*) FROM documents WHERE id = %s", (did,)).fetchone()
    assert row == (0,)


def test_reupload_after_delete_creates_new_document(client: TestClient) -> None:
    cid = _collection(client)
    first = _upload(client, cid)
    assert client.delete(_url(cid, first)).status_code == 204
    response = client.post(
        f"/api/v1/collections/{cid}/documents", files=[("files", ("a.md", b"hello"))]
    )
    assert response.json()["documents"][0]["status"] == "created"


def test_409_does_not_leak_db_details(client: TestClient, migrated_db_url: str) -> None:
    cid = _collection(client)
    did = _upload(client, cid)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE fake_build_member2 (document_id UUID NOT NULL"
            " REFERENCES documents(id) ON DELETE RESTRICT)"
        )
        conn.execute("INSERT INTO fake_build_member2 VALUES (%s)", (did,))
    body = client.delete(_url(cid, did)).text
    for leak in ("fake_build_member2", "violates", "DETAIL", "documents_"):
        assert leak not in body
