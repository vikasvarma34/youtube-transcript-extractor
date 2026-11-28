import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_home_serves_accessible_transcript_interface():
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>YouTube Transcript Extractor</title>" in response.text
    assert 'for="url"' in response.text
    assert 'id="transcript" aria-labelledby="transcript-heading" readonly' in " ".join(response.text.split())
    assert 'href="/static/styles.css"' in response.text
    assert 'src="/static/app.js"' in response.text


@pytest.mark.parametrize("name,mime", [
    ("styles.css", "text/css"),
    ("app.js", "text/javascript"),
])
def test_static_asset_serving(name, mime):
    response = client.get(f"/static/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(mime)
    assert response.content
