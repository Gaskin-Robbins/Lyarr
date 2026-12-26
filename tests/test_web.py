import shutil
import time
from dataclasses import replace
from pathlib import Path
from struct import unpack_from
from zipfile import ZIP_DEFLATED, ZipFile
from zlib import error as ZlibError

import pytest
from conftest import SAMPLE
from fastapi.testclient import TestClient

from lyarr import projects
from lyarr.characters import NARRATOR
from lyarr.synth import KokoroSynth, PiperSynth
from lyarr.voices import default_assignments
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
    (Path(done["output"]) / "metadata.json").unlink()
    refreshed = client.get(f"/api/projects/{pid}").json()
    assert "metadata.json" not in refreshed["files"] and refreshed["missing_files"] == 1
    assert client.get(f"/api/projects/{pid}/files/metadata.json").status_code == 404


def test_library_has_metadata_before_analysis(client, settings):
    (settings.library / "outside.epub").symlink_to(SAMPLE)
    book, = client.get("/api/library").json()
    assert book["title"] == "The Lantern at Saltmarsh"
    assert book["author"]
    assert book["status"] == "" and not book["uploaded"]


def test_library_handles_corrupt_compressed_metadata(client, settings):
    path = settings.library / "corrupt.epub"
    member = "META-INF/container.xml"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as epub:
        epub.writestr(member, "<container/>")
        header = epub.getinfo(member).header_offset
    data = bytearray(path.read_bytes())
    name_size, extra_size = unpack_from("<HH", data, header + 26)
    data[header + 30 + name_size + extra_size] = 0b111  # Reserved DEFLATE block type
    path.write_bytes(data)
    with ZipFile(path) as epub, pytest.raises(ZlibError):
        epub.read(member)

    response = client.get("/api/library")
    assert response.status_code == 200
    corrupt, valid = response.json()
    assert (corrupt["name"], corrupt["title"], corrupt["author"]) == ("corrupt", "", "")
    assert valid["title"] == "The Lantern at Saltmarsh"


def test_save_voices_without_compiling(client):
    pid, state = analyzed(client)
    url = f"/api/projects/{pid}/voices"
    selection = {"Pip": "en_US-kathleen-low"}
    saved = client.patch(url, json={"voices": selection})
    assert saved.status_code == 200
    assert saved.json()["voices"] == state["voices"] | selection
    reopened = client.get(f"/api/projects/{pid}").json()
    assert reopened["voices"] == saved.json()["voices"] and reopened["status"] == "ready"
    assert client.patch(url, json={"voices": {}}).json()["voices"] == reopened["voices"]
    assert client.patch(url, json={"voices": {"Pip": "bad"}}).status_code == 400
    assert client.patch(url, json={"voices": {"Someone else": selection["Pip"]}}).status_code == 400
    assert client.patch("/api/projects/missing/voices", json={"voices": selection}).status_code == 404
    assert client.get(f"/api/projects/{pid}").json()["voices"] == reopened["voices"]


def test_reanalysis_keeps_voices_for_the_returning_cast(client, monkeypatch):
    pid, state = analyzed(client)
    returning = {NARRATOR: "en_US-kathleen-low", "Pip": "en_US-libritts_r-medium#1"}
    removed = next(c for c in state["cast"] if c["name"] == "Tobias Fenn")
    choices = returning | {removed["id"]: "en_US-amy-medium"}
    assert client.patch(f"/api/projects/{pid}/voices", json={"voices": choices}).status_code == 200

    revised_cast = [c if c != removed else {**c, "name": "New character", "id": "new"} for c in state["cast"]]
    monkeypatch.setattr(projects, "summarize", lambda *_: revised_cast)
    assert client.post("/api/projects", json={"path": "sample.epub"}).json()["id"] == pid
    result = wait(client, pid, "ready")
    defaults = default_assignments(revised_cast, state["book"]["language"])
    retained = {c["id"]: state["voices"][c["id"]] for c in revised_cast if c["id"] in state["voices"]}
    assert result["voices"] == defaults | retained | returning
    assert removed["id"] not in result["voices"]


def test_kokoro_voice_catalog_and_project(client, settings, monkeypatch, fake_piper):
    assert client.get("/api/config").json()["tts"] == {
        "default_provider": "piper", "providers": ["piper", "kokoro"],
    }
    configured = TestClient(create_app(replace(settings, tts_provider="kokoro")))
    assert configured.get("/api/config").json()["tts"]["default_provider"] == "kokoro"
    all_voices = configured.get("/api/voices").json()
    assert {v["provider"] for v in all_voices} == {"piper", "kokoro"}
    kokoro_voices = configured.get("/api/voices", params={"provider": "kokoro"})
    assert kokoro_voices.status_code == 200
    assert kokoro_voices.json() == [v for v in all_voices if v["provider"] == "kokoro"]
    assert configured.get("/api/voices", params={"provider": "unknown"}).status_code == 400

    pid, state = analyzed(configured)
    assert all(v.startswith("kokoro:") for v in state["voices"].values())
    kokoro = "kokoro:bm_george"
    piper = "en_US-libritts_r-medium#1"
    selection = {NARRATOR: piper, "Pip": kokoro}
    url = f"/api/projects/{pid}"
    assert configured.patch(f"{url}/voices", json={"voices": selection}).status_code == 200
    assert configured.post("/api/projects", json={"path": "sample.epub"}).status_code == 200
    assert wait(configured, pid, "ready")["voices"] == state["voices"] | selection

    preview = {"voice": kokoro, "text": "Hello."}
    assert configured.post("/api/voices/preview", json=preview | {"voice": "kokoro:invalid"}).status_code == 400
    assert configured.post("/api/voices/preview", json=preview | {"text": ""}).status_code == 422
    monkeypatch.setattr(KokoroSynth, "speak", PiperSynth.speak)
    response = configured.post("/api/voices/preview", json=preview)
    assert response.status_code == 200 and response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF") and fake_piper == [(kokoro, "Hello.")]
    fake_piper.clear()

    assert configured.post(f"{url}/compile", json={"voices": {}, "chapters": [1, 2, 3]}).status_code == 200
    assert wait(configured, pid, "done")["output"]
    assert {piper, kokoro} <= {voice for voice, _ in fake_piper}


def test_reanalysis_uses_new_voice_catalog_when_book_language_changes(client, settings):
    pid, _ = analyzed(client)
    choices = {NARRATOR: "en_US-kathleen-low", "Pip": "en_US-libritts_r-medium#1"}
    assert client.patch(f"/api/projects/{pid}/voices", json={"voices": choices}).status_code == 200

    with ZipFile(SAMPLE) as source, ZipFile(settings.library / "sample.epub", "w") as replacement:
        for member in source.infolist():
            content = source.read(member)
            if member.filename.endswith(".opf"):
                content = content.replace(b"<dc:language>en-US</dc:language>", b"<dc:language>fr-FR</dc:language>")
            replacement.writestr(member, content)

    assert client.post("/api/projects", json={"path": "sample.epub"}).json()["id"] == pid
    result = wait(client, pid, "ready")
    assert result["book"]["language"] == "fr-FR"
    assert {NARRATOR, "Pip"} <= {c["id"] for c in result["cast"]}
    assert result["voices"] == default_assignments(result["cast"], "fr-FR")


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


def test_remove_corrupt_upload_but_not_library_book(client, settings):
    pid = client.post("/api/upload", files={"file": ("damaged.epub", b"not a zip")}).json()["id"]
    broken = wait(client, pid, "error")
    assert broken["error"] == "Could not read this EPUB. The file may be damaged; try another copy."
    uploaded = next(b for b in client.get("/api/library").json() if b["id"] == pid)
    assert uploaded["uploaded"] and not uploaded["title"] and uploaded["status"] == "error"
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert not Path(uploaded["path"]).exists()
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert client.delete(f"/api/projects/{pid}").status_code == 404
    external, _ = analyzed(client)
    assert client.delete(f"/api/projects/{external}").status_code == 400
    assert (settings.library / "sample.epub").is_file()
    assert [b["id"] for b in client.get("/api/library").json()] == [external]


def test_rejects_bad_requests(client):
    assert client.post("/api/projects", json={"path": "../../etc/x.epub"}).status_code == 400
    assert client.post("/api/projects", json={"path": "missing.epub"}).status_code == 404
    assert client.get("/api/projects/nope").status_code == 404
    pid, _ = analyzed(client)
    body = {"voices": {"Pip": "bad"}, "chapters": [1], "speed": 1, "format": "m4b"}
    assert client.post(f"/api/projects/{pid}/compile", json=body).status_code == 400
    assert client.get(f"/api/projects/{pid}/files/state.json").status_code == 404
    assert client.post(f"/api/projects/{pid}/compile", json={"voices": {}, "chapters": []}).json() == {
        "detail": "Select at least one chapter.",
    }


@pytest.mark.parametrize("speed", [0, 0.49, 2.01])
def test_rejects_out_of_range_speed_for_preview_and_compile(client, speed):
    responses = [
        client.post("/api/voices/preview", json={"voice": "en_US-amy-medium", "text": "Hello.", "speed": speed}),
        client.post("/api/projects/unknown/compile", json={"voices": {}, "chapters": [1], "speed": speed}),
    ]
    for response in responses:
        assert response.status_code == 422
        error, = response.json()["detail"]
        assert error["loc"] == ["body", "speed"]
        assert error["ctx"] == ({"ge": 0.5} if speed < 0.5 else {"le": 2})


def test_preview_and_static(client):
    reply = client.post("/api/voices/preview", json={"voice": "en_US-amy-medium", "text": "Hello."})
    assert reply.status_code == 200 and reply.content.startswith(b"RIFF")
    assert client.get("/").status_code == 200 and client.get("/harp.svg").status_code == 200
    assert client.get("/api/voices").json()[0]["id"] == "en_US-lessac-medium"
