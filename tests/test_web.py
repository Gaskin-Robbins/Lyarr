import shutil
import time

import pytest
from conftest import SAMPLE
from fastapi.testclient import TestClient

from lyarr.web import create_app


@pytest.fixture
def client(settings, fake_piper):
    app = create_app(settings)
    shutil.copy(SAMPLE, settings.library / "sample.epub")
    return TestClient(app)


def wait(client, pid, status):
    for _ in range(200):
        state = client.get(f"/api/projects/{pid}").json()
        if state["status"] in (status, "error"):
            assert state["status"] == status, state.get("error")
            return state
        time.sleep(0.05)
    raise AssertionError(f"never reached {status}")


def analyzed(client):
    pid = client.post("/api/projects", json={"path": "sample.epub"}).json()["id"]
    return pid, wait(client, pid, "ready")


def test_review_then_compile(client, fake_piper):
    assert client.get("/api/library").json()[0]["path"] == "sample.epub"
    pid, state = analyzed(client)
    assert state["cast"][1]["name"] == "Mara Quill" and "paragraphs" not in state
    body = {"voices": {"Pip": "en_US-kathleen-low"}, "chapters": [1, 2, 3], "speed": 1, "format": "m4b"}
    assert client.post(f"/api/projects/{pid}/compile", json=body).status_code == 200
    done = wait(client, pid, "done")
    assert "metadata.json" in done["files"]
    assert client.get(f"/api/projects/{pid}/files/metadata.json").json()["title"] == "The Lantern at Saltmarsh"
    assert "en_US-kathleen-low" in {voice for voice, _ in fake_piper}


def test_upload(client):
    with SAMPLE.open("rb") as epub:
        pid = client.post("/api/upload", files={"file": ("my book.epub", epub)}).json()["id"]
    assert wait(client, pid, "ready")["name"] == "my book"
    listed = next(b for b in client.get("/api/library").json() if b["folder"] == "Uploads")
    assert listed["id"] == pid
    again = client.post("/api/projects", json={"path": listed["path"]}).json()
    assert again["id"] == pid and again["cast"] is None
    assert wait(client, pid, "ready")["cast"]
    assert client.post("/api/upload", files={"file": ("x.txt", b"x")}).status_code == 400


def test_rejects_bad_requests(client):
    assert client.post("/api/projects", json={"path": "../../etc/x.epub"}).status_code == 400
    assert client.post("/api/projects", json={"path": "missing.epub"}).status_code == 404
    assert client.get("/api/projects/nope").status_code == 404
    pid, _ = analyzed(client)
    body = {"voices": {"Pip": "bad"}, "chapters": [1], "speed": 1, "format": "m4b"}
    assert client.post(f"/api/projects/{pid}/compile", json=body).status_code == 400
    assert client.get(f"/api/projects/{pid}/files/state.json").status_code == 404


def test_preview_and_static(client):
    reply = client.post("/api/voices/preview", json={"voice": "en_US-amy-medium", "text": "Hello."})
    assert reply.status_code == 200 and reply.content.startswith(b"RIFF")
    assert client.get("/").status_code == 200 and client.get("/harp.svg").status_code == 200
    assert client.get("/api/voices").json()[0]["id"] == "en_US-lessac-medium"
