from fastapi.testclient import TestClient

from backend.main import app


def test_frontend_and_javascript_assets_share_the_api_origin():
    with TestClient(app) as client:
        home = client.get("/")
        script = client.get("/assets/app.js")
        wrapper = client.get("/assets/api.js")

    assert home.status_code == 200
    assert home.headers["cache-control"] == "no-cache"
    assert '<script type="module" src="/assets/app.js">' in home.text
    assert '<section id="deck"' in home.text
    for asset in (script, wrapper):
        assert asset.status_code == 200
        assert "javascript" in asset.headers["content-type"]
    assert 'from "./api.js"' in script.text
    assert "/api/v1" in wrapper.text
