import json
from pathlib import Path

from backend.main import app


def test_openapi_matches_published_contract():
    path = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"
    assert app.openapi() == json.loads(path.read_text())
