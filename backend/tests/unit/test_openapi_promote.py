from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings


def test_promote_declares_201_and_200_with_same_model() -> None:
    schema = TestClient(create_app(Settings())).get("/openapi.json").json()
    path = next(p for p in schema["paths"] if p.endswith("/traces/{trace_id}/promote"))
    responses = schema["paths"][path]["post"]["responses"]
    assert {"200", "201"} <= set(responses)
    refs = {
        code: responses[code]["content"]["application/json"]["schema"]["$ref"]
        for code in ("200", "201")
    }
    assert refs["200"] == refs["201"] == "#/components/schemas/GoldenDraftOut"
