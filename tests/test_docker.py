"""Runs docker-compose.example.yml for real. Opt in with LYARR_DOCKER_TEST=1."""

import json
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests
from conftest import SAMPLE

pytestmark = pytest.mark.skipif(not os.environ.get("LYARR_DOCKER_TEST"), reason="set LYARR_DOCKER_TEST=1")

ROOT = Path(__file__).parent.parent
PROJECT = "lyarr-test"
URL = "http://127.0.0.1:18756"


class FakeOllama(BaseHTTPRequestHandler):
    mode = "ok"

    def log_message(self, *args):
        pass

    def reply(self, payload: bytes):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.reply(json.dumps({"models": [{"name": "qwen3:8b"}]}).encode())

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.mode == "slow":
            time.sleep(5)
        content = "not json" if self.mode == "malformed" else json.dumps({"quotes": [], "characters": []})
        try:
            self.reply(json.dumps({"message": {"content": content}}).encode())
        except ConnectionError:
            pass


@pytest.fixture(scope="module")
def ollama_port():
    server = ThreadingHTTPServer(("0.0.0.0", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("stack")
    books, audiobooks = tmp / "books", tmp / "audiobooks"
    books.mkdir()
    audiobooks.mkdir()
    audiobooks.chmod(0o777)  # the container's uid 1000 may not be the caller's
    books.chmod(0o755)
    shutil.copy(SAMPLE, books / "sample.epub")
    override = tmp / "override.yml"
    override.write_text(
        f"services:\n  lyarr:\n    build: !override {ROOT.as_posix()}\n    image: lyarr:test\n"
        f"    container_name: {PROJECT}\n    ports: !override ['127.0.0.1:18756:8756']\n"
    )

    def compose(*args, **env):
        command = ["docker", "compose", "-p", PROJECT, "-f", str(ROOT / "docker-compose.example.yml"),
                   "-f", str(override), *args]
        env = os.environ | {"BOOKS_PATH": str(books), "AUDIOBOOKS_PATH": str(audiobooks)} | env
        return subprocess.run(command, env=env, check=True, capture_output=True, text=True).stdout

    compose("build")
    yield compose, books, audiobooks
    # Remove the container's files while it can still write them.
    compose("run", "--rm", "--no-deps", "lyarr", "sh", "-c", "rm -rf /audiobooks/*")
    compose("down", "-v")


def until(check, seconds=120):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if value := check():
                return value
        except requests.ConnectionError:
            pass
        time.sleep(0.5)
    raise AssertionError("timed out")


def up(compose, **env):
    compose("up", "-d", "--force-recreate", **env)
    until(lambda: requests.get(f"{URL}/api/health", timeout=5).ok)


def finish(pid):
    def settled():
        state = requests.get(f"{URL}/api/projects/{pid}", timeout=5).json()
        return state if state["status"] in ("ready", "done", "error") else None

    return until(settled, 600)


def analyze():
    reply = requests.post(f"{URL}/api/projects", json={"path": "sample.epub"}, timeout=30)
    reply.raise_for_status()
    return finish(reply.json()["id"])


@pytest.mark.parametrize("url", ["", "http://host.docker.internal:1"])
def test_without_ollama(stack, url):
    up(stack[0], LYARR_OLLAMA_URL=url)
    state = analyze()
    assert state["status"] == "ready" and state["method"] == "offline"
    assert ("not reachable" in state["notice"]) == bool(url)


@pytest.mark.parametrize("mode,method", [("ok", "Ollama (qwen3:8b)"), ("slow", "offline"), ("malformed", "offline")])
def test_with_ollama(stack, ollama_port, mode, method):
    FakeOllama.mode = mode
    up(stack[0], LYARR_OLLAMA_URL=f"http://host.docker.internal:{ollama_port}", LYARR_OLLAMA_TIMEOUT="2")
    state = analyze()
    assert state["status"] == "ready" and state["method"] == method, state


def test_compile_restart_and_mounts(stack):
    compose, books, audiobooks = stack
    up(compose, LYARR_OLLAMA_URL="")
    pid = analyze()["id"]
    body = {"voices": {}, "chapters": [1], "speed": 1, "format": "m4b"}
    requests.post(f"{URL}/api/projects/{pid}/compile", json=body, timeout=30).raise_for_status()
    done = finish(pid)
    assert done["status"] == "done", done["error"]
    assert done["output"].startswith("/audiobooks/") and list(audiobooks.rglob("*.m4b"))
    assert not (audiobooks / ".lyarr-staging").exists()
    with pytest.raises(subprocess.CalledProcessError):
        compose("exec", "-T", "lyarr", "touch", "/books/nope")

    up(compose, LYARR_OLLAMA_URL="")
    after = requests.get(f"{URL}/api/projects/{pid}", timeout=5).json()
    assert after["status"] == "done" and after["files"] == done["files"]
    assert requests.get(f"{URL}/api/projects/{pid}/files/metadata.json", timeout=5).ok

    requests.post(f"{URL}/api/projects/{pid}/compile", json=body | {"chapters": [1, 2, 3], "speed": 0.5},
                  timeout=30).raise_for_status()
    until(lambda: requests.get(f"{URL}/api/projects/{pid}", timeout=5).json()["status"] == "compiling")
    compose("kill")
    up(compose, LYARR_OLLAMA_URL="")
    interrupted = requests.get(f"{URL}/api/projects/{pid}", timeout=5).json()
    assert interrupted["status"] == "error" and "restart" in interrupted["error"]
    assert not (audiobooks / ".lyarr-staging").exists()


def test_docker_healthcheck(stack):
    compose = stack[0]
    up(compose, LYARR_OLLAMA_URL="")
    until(lambda: '"healthy"' in compose("ps", "--format", "json"))
