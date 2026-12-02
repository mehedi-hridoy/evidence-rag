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
