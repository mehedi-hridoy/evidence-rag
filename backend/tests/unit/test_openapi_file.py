"""docs/openapi.json is the API reference the README links to, so it must match the code."""

import json
from pathlib import Path

from evidencerag.interfaces.api.app import create_app

FILE = Path(__file__).parents[3] / "docs" / "openapi.json"


def test_the_published_api_reference_is_current() -> None:
    assert json.loads(FILE.read_text()) == json.loads(json.dumps(create_app().openapi())), (
        "run in backend/: uv run python scripts/export_openapi.py > ../docs/openapi.json"
    )
