import json
import os
import shutil
import time

import pytest
import requests
from conftest import SAMPLE
from fastapi.testclient import TestClient

from lyarr import ollama
from lyarr.book import Chapter, load_book
from lyarr.characters import split_book
from lyarr.compile import STAGING, compile_book
from lyarr.config import Settings
from lyarr.projects import Projects, analyze, project_id
from lyarr.synth import PiperSynth
from lyarr.web import create_app

not_root = pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs POSIX permissions")


class Reply:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def fake_ollama(monkeypatch, content=None, tags=None, post=None):
    tags = {"models": [{"name": "qwen3:8b"}]} if tags is None else tags
    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply(tags))
    monkeypatch.setattr(requests, "post", post or (lambda *a, **k: Reply({"message": {"content": content}})))


def small_book():
    return split_book([Chapter(1, "One", ["Ann waited by Tom. None came.", "“Hello.”"])])


@pytest.fixture
def needs_attribution(monkeypatch):
    def load_with_unattributed_quote(source):
        book = load_book(source)
        book.chapters.append(Chapter(book.chapters[-1].idx + 1, "Extra", ["“Anyone there?”"]))
        return book

    monkeypatch.setattr("lyarr.projects.load_book", load_with_unattributed_quote)


@pytest.mark.parametrize("tags", [[], "ok", {"models": None}, {"models": ["qwen3:8b"]}, {"models": [{}]}])
def test_malformed_model_list_falls_back(monkeypatch, tags):
    fake_ollama(monkeypatch, tags=tags)
    book, genders = small_book()
    assert "offline attribution" in ollama.refine(book, genders, "http://x", "qwen3:8b")


@pytest.mark.parametrize("content", [
    None, "", "[]", "null", '"text"', '{"quotes": null}', '{"quotes": [1]}', '{"quotes": [{"speaker": "Ann"}]}',
    '{"quotes": [{"id": Infinity, "speaker": "Ann"}]}', '{"quotes": [], "characters": [null]}',
    '{"quotes": [{"id": 1, "speaker": "An', "[" * 100_000,
])
def test_malformed_answer_keeps_offline_guess(monkeypatch, content):
    fake_ollama(monkeypatch, content)
    book, genders = small_book()
    before = [p.speaker for p in book[0]]
    assert "failed on 1 of 1" in ollama.refine(book, genders, "http://x", "qwen3:8b")
    assert [p.speaker for p in book[0]] == before


@pytest.mark.parametrize("quotes,characters", [
    ('{"id": 1, "speaker": "Tom"}, {"id": Infinity, "speaker": "Ann"}', ""),
    ('{"id": 1, "speaker": "Tom"}', '{"name": "Tom", "gender": "male"}, null'),
])
def test_bad_entry_applies_nothing_from_the_answer(monkeypatch, quotes, characters):
    fake_ollama(monkeypatch, f'{{"quotes": [{quotes}], "characters": [{characters}]}}')
    book, genders = small_book()
    before = [p.speaker for p in book[0]], dict(genders)
    assert "failed on 1 of 1" in ollama.refine(book, genders, "http://x", "qwen3:8b")
    assert ([p.speaker for p in book[0]], genders) == before


@pytest.mark.parametrize("speaker", [None, 7, ["Ann"]])
def test_non_string_speaker_is_ignored(monkeypatch, speaker):
    fake_ollama(monkeypatch, json.dumps({"quotes": [{"id": 1, "speaker": speaker}], "characters": []}))
    book, genders = small_book()
    before = [p.speaker for p in book[0]]
    ollama.refine(book, genders, "http://x", "qwen3:8b")
    assert [p.speaker for p in book[0]] == before


@pytest.mark.parametrize("error", [requests.ReadTimeout, requests.ConnectionError])
@pytest.mark.usefixtures("needs_attribution")
def test_failed_attribution_is_reported_as_offline(monkeypatch, settings, error):
    def post(*a, **k):
        raise error

    fake_ollama(monkeypatch, post=post)
    settings = Settings(settings.library, settings.output, settings.data, ollama_url="http://x")
    result = analyze(SAMPLE, settings, True)
    assert result["method"] == "offline" and result["notice"]


@pytest.mark.usefixtures("needs_attribution")
def test_successful_attribution_is_reported_as_ollama(monkeypatch, settings):
    fake_ollama(monkeypatch, '{"quotes": [], "characters": []}')
    settings = Settings(settings.library, settings.output, settings.data, ollama_url="http://x")
    assert analyze(SAMPLE, settings, True)["method"] == "Ollama (qwen3:8b)"


@pytest.mark.usefixtures("needs_attribution")
def test_slow_ollama_timeout_is_configurable(monkeypatch, tmp_path):
    seen = []

    def post(url, json, timeout):
        seen.append(timeout)
        raise requests.ReadTimeout

    fake_ollama(monkeypatch, post=post)
    env = {"LYARR_DATA": str(tmp_path), "LYARR_OLLAMA_URL": "http://x", "LYARR_OLLAMA_TIMEOUT": "42"}
    analyze(SAMPLE, Settings.from_env(env), True)
    assert seen and set(seen) == {(10, 42.0)}
    assert Settings.from_env({}).ollama_timeout == 900
    for bad in ("0", "-1", "nan", "soon"):
        with pytest.raises(ValueError):
            Settings.from_env({"LYARR_OLLAMA_TIMEOUT": bad})


def wait(projects, pid, *statuses):
    for _ in range(200):
        state = projects.get(pid)
        if state["status"] in statuses:
            return state
        time.sleep(0.05)
    raise AssertionError(projects.get(pid))


def test_restart_keeps_finished_work_and_flags_interrupted_jobs(settings):
    first = Projects(settings)
    first.update("done1", status="done", files=["a.m4b"], voices={"narrator": "en_US-amy-medium"})
    first.update("busy1", status="compiling")
    leftover = settings.output / ".lyarr-staging" / "tmpabc" / "book"
    leftover.mkdir(parents=True)
    second = Projects(settings)
    assert second.get("done1")["files"] == ["a.m4b"]
    assert second.get("busy1")["status"] == "error" and "restart" in second.get("busy1")["error"]
    assert not leftover.parent.parent.exists()


def test_server_start_keeps_a_running_compile(settings, fake_piper, tmp_path):
    result = analyze(SAMPLE, settings, False)
    paragraphs = {int(k): v for k, v in result["paragraphs"].items()}
    stale = settings.output / STAGING / "stale" / "book"
    stale.mkdir(parents=True)

    def start_server(*_):
        Projects(settings)
        assert not stale.parent.exists()
        assert len(list((settings.output / STAGING).iterdir())) == 1

    target = compile_book(
        load_book(SAMPLE), paragraphs, result["voices"], PiperSynth(settings.voices_dir), settings.output,
        tmp_path / "cache", chapters=[1], progress=start_server,
    )
    assert list(target.glob("*.m4b")) and not (settings.output / STAGING).exists()


@pytest.mark.parametrize("damaged", ["", "{\"id\": ", "\0\0\0", "[]"])
def test_damaged_state_does_not_block_startup(settings, damaged):
    source = settings.library / "sample.epub"
    settings.library.mkdir(parents=True)
    shutil.copy(SAMPLE, source)
    pid = project_id(source)
    path = settings.data / "projects" / pid / "state.json"
    path.parent.mkdir(parents=True)
    path.write_text(damaged)
    projects = Projects(settings)
    assert projects.all() == []
    with pytest.raises(KeyError):
        projects.get(pid)
    projects.start_analysis(source, False)
    assert wait(projects, pid, "ready")["cast"]


def test_worker_survives_a_failed_state_write(settings, monkeypatch):
    projects = Projects(settings)
    update, broken = projects.update, []

    def flaky(pid, **changes):
        if pid == "bad" and changes.get("status") != "queued":
            broken.append(pid)
            raise OSError(28, "No space left on device")
        return update(pid, **changes)

    monkeypatch.setattr(projects, "update", flaky)
    projects._enqueue("bad", ("analyze", False))
    projects._enqueue("good", ("analyze", False), source=str(SAMPLE))
    assert wait(projects, "good", "ready", "error")["status"] == "ready"
    assert broken and projects.worker.is_alive()


@not_root
@pytest.mark.parametrize("folder", ["data", "output"])
def test_health_reports_unwritable_volume(settings, folder):
    client = TestClient(create_app(settings))
    assert client.get("/api/health").status_code == 200
    target = getattr(settings, folder)
    target.chmod(0o500)
    try:
        reply = client.get("/api/health")
    finally:
        target.chmod(0o700)
    assert reply.status_code == 503 and str(target) in reply.json()["detail"]


def test_health_ignores_ollama(settings):
    settings = Settings(settings.library, settings.output, settings.data, ollama_url="http://127.0.0.1:1")
    assert TestClient(create_app(settings)).get("/api/health").status_code == 200


@not_root
def test_unusable_output_does_not_stop_the_server(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    env = {"LYARR_DATA": str(tmp_path / "data"), "LYARR_OUTPUT": str(locked / "audiobooks")}
    try:
        assert TestClient(create_app(Settings.from_env(env))).get("/api/health").status_code == 503
    finally:
        locked.chmod(0o700)


@not_root
def test_library_skips_unsearchable_folders(settings):
    client = TestClient(create_app(settings))
    shutil.copy(SAMPLE, settings.library / "ok.epub")
    locked = settings.library / "locked"
    locked.mkdir()
    shutil.copy(SAMPLE, locked / "hidden.epub")
    locked.chmod(0o600)
    try:
        reply = client.get("/api/library")
    finally:
        locked.chmod(0o700)
    assert [b["path"] for b in reply.json()] == ["ok.epub"]
