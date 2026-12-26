"""Per-book state and the single background worker that analyzes and compiles."""

import hashlib
import json
import logging
import queue
import shutil
import threading
from dataclasses import asdict
from pathlib import Path

import requests

from . import ollama
from .book import load_book
from .characters import NARRATOR, split_book, summarize
from .compile import Cancelled, clear_stale_staging, compile_book
from .config import Settings
from .synth import MultiSynth
from .voices import default_assignments, list_voices, parse_voice

logger = logging.getLogger(__name__)

BUSY = ("queued", "analyzing", "compiling")


def project_id(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]


def _source_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def analyze(
    source: Path, settings: Settings, use_ollama: bool, progress=lambda done, total, message: None,
    *, provider: str | None = None,
) -> dict:
    progress(0, 1, "Reading EPUB")
    source_sha256 = _source_sha256(source)
    book = load_book(source)
    progress(0, 1, "Identifying characters")
    attributed, genders = split_book(book.chapters)
    notice, method = "", "offline"
    if use_ollama and settings.ollama_url:
        answers = []
        notice = ollama.refine(
            attributed, genders, settings.ollama_url, settings.ollama_model,
            lambda done, total: progress(done, total, f"Ollama attribution, passage {done + 1}/{total}"),
            timeout=settings.ollama_timeout, answered=lambda: answers.append(True),
        )
        if answers:
            method = f"Ollama ({settings.ollama_model})"
    cast = summarize(attributed, genders)
    metadata = asdict(book)
    del metadata["cover"], metadata["chapters"]
    return {
        "book": metadata, "cast": cast, "method": method, "notice": notice, "source_sha256": source_sha256,
        "chapters": [{"idx": c.idx, "title": c.title, "words": sum(len(p.split()) for p in c.paragraphs)}
                     for c in book.chapters],
        "paragraphs": {
            str(chapter.idx): [{"speaker": p.speaker, "spans": p.spans} for p in paragraphs]
            for chapter, paragraphs in zip(book.chapters, attributed, strict=True)
        },
        "voices": default_assignments(cast, book.language, provider or settings.tts_provider),
    }


def _read_state(path: Path) -> dict | None:
    """None when the file is missing or was damaged, for example by a power cut."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        state = None
    if isinstance(state, dict) and "id" in state and "status" in state:
        return state
    logger.warning("Ignoring damaged job state %s", path)
    return None


def trigger_scan(settings: Settings) -> str:
    if not (settings.abs_url and settings.abs_token and settings.abs_library_id):
        return ""
    try:
        requests.post(
            f"{settings.abs_url}/api/libraries/{settings.abs_library_id}/scan",
            headers={"Authorization": f"Bearer {settings.abs_token}"}, timeout=15,
        ).raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Audiobookshelf scan request failed: %s", type(exc).__name__)
        return "The Audiobookshelf scan request failed; scan the library manually."
    return "Audiobookshelf library scan started."


class Projects:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data / "projects"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.queue: queue.Queue = queue.Queue()
        self.cancelled: set[str] = set()
        # Left behind when the container is stopped during a compile.
        clear_stale_staging(settings.output)
        for state in self.all():
            if state["status"] in BUSY:
                self.update(state["id"], status="error", error="Interrupted by a restart. Run it again.")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def _path(self, pid: str) -> Path:
        if not pid.isalnum():
            raise KeyError(pid)
        return self.root / pid / "state.json"

    def get(self, pid: str) -> dict:
        with self.lock:
            state = _read_state(self._path(pid))
            if state is None:
                raise KeyError(pid)
            return state

    def all(self) -> list[dict]:
        with self.lock:
            return [s for p in sorted(self.root.glob("*/state.json")) if (s := _read_state(p))]

    def update(self, pid: str, **changes) -> dict:
        with self.lock:
            path = self._path(pid)
            state = _read_state(path) or {"id": pid}
            state.update(changes)
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".partial")
            partial.write_text(json.dumps(state), encoding="utf-8")
            partial.replace(path)
            return state

    def _enqueue(self, pid: str, job: tuple, **changes) -> dict:
        with self.lock:
            current = _read_state(self._path(pid))
            if current and current["status"] in BUSY:
                raise RuntimeError("This book is already being processed")
            self.cancelled.discard(pid)
            state = self.update(pid, status="queued", error="", done=0, total=0, message="Waiting", **changes)
            self.queue.put((pid, *job))
            return state

    def start_analysis(self, source: Path, use_ollama: bool) -> dict:
        source = source.resolve()
        return self._enqueue(project_id(source), ("analyze", use_ollama), source=str(source), name=source.stem,
                             output="", cast=None, paragraphs=None)

    def save_voices(self, pid: str, voices: dict[str, str]) -> dict:
        with self.lock:
            state = self.get(pid)
            if state["status"] in BUSY:
                raise RuntimeError("This book is already being processed")
            if not state.get("cast"):
                raise RuntimeError("Analyze the book first")
            if not voices:
                return state
            if voices.keys() - {character["id"] for character in state["cast"]}:
                raise ValueError("Choose a voice for a character in this cast")
            for voice in voices.values():
                parse_voice(voice)
            return self.update(pid, voices=state["voices"] | voices)

    def remove_upload(self, pid: str, uploads: Path) -> None:
        with self.lock:
            state = self.get(pid)
            source = Path(state["source"])
            if source.parent != uploads:
                raise ValueError("Only uploaded EPUBs can be removed here")
            if state["status"] in BUSY:
                raise RuntimeError("Wait for processing to finish before removing this upload")
            source.unlink(missing_ok=True)
            shutil.rmtree(self._path(pid).parent)
            self.cancelled.discard(pid)

    def start_compile(self, pid: str, voices: dict, chapters: list[int], speed: float, audio_format: str) -> dict:
        if not chapters:
            raise ValueError("Select at least one chapter.")
        with self.lock:
            state = self.get(pid)
            if not state.get("cast"):
                raise RuntimeError("Analyze the book first")
            voices = {**state["voices"], **voices}
            for voice in voices.values():
                parse_voice(voice)
            return self._enqueue(pid, ("compile", chapters, speed, audio_format), voices=voices, output="")

    def cancel(self, pid: str) -> None:
        with self.lock:
            if self.get(pid)["status"] in BUSY:
                self.cancelled.add(pid)

    def _work(self) -> None:
        while True:
            pid, kind, *args = self.queue.get()
            try:
                self._run(pid, kind, *args)
            except Exception:
                logger.exception("Could not record the outcome of job %s", kind)

    def _run(self, pid: str, kind: str, *args) -> None:
        try:
            if pid in self.cancelled:
                raise Cancelled
            if kind == "analyze":
                self._analyze(pid, *args)
            else:
                self._compile(pid, *args)
        except Cancelled:
            self.update(pid, status="cancelled", message="Cancelled")
        except Exception as exc:
            logger.exception("Job %s failed", kind)
            self.update(pid, status="error", error=str(exc) or type(exc).__name__)

    def _progress(self, pid: str, done: int, total: int, message: str) -> None:
        if pid in self.cancelled:
            raise Cancelled
        self.update(pid, done=done, total=total, message=message)

    def _analyze(self, pid: str, use_ollama: bool) -> None:
        state = self.update(pid, status="analyzing")
        result = analyze(Path(state["source"]), self.settings, use_ollama,
                         lambda *a: self._progress(pid, *a))
        cast_ids = {c["id"] for c in result["cast"]} | {NARRATOR}
        available = {voice["id"] for voice in list_voices(result["book"]["language"])}
        result["voices"].update({
            character_id: voice for character_id, voice in state.get("voices", {}).items()
            if character_id in cast_ids and voice.partition("#")[0] in available
        })
        self.update(pid, status="ready", message="Review the cast and choose voices", **result)

    def _compile(self, pid: str, chapters: list[int], speed: float, audio_format: str) -> None:
        state = self.update(pid, status="compiling")
        source = Path(state["source"])
        if "source_sha256" in state and state["source_sha256"] != _source_sha256(source):
            raise ValueError("The EPUB changed since it was analyzed. Analyze it again.")
        book = load_book(source)
        if [c.title for c in book.chapters] != [c["title"] for c in state["chapters"]]:
            raise ValueError("The EPUB changed since it was analyzed. Analyze it again.")
        cache = self._path(pid).parent / "segments"
        target = compile_book(
            book, {int(k): v for k, v in state["paragraphs"].items()}, state["voices"],
            MultiSynth(self.settings.voices_dir, book.language), self.settings.output, cache,
            chapters=chapters, speed=speed, audio_format=audio_format,
            progress=lambda *a: self.update(pid, done=a[0], total=a[1], message=a[2]),
            cancelled=lambda: pid in self.cancelled,
        )
        shutil.rmtree(cache, ignore_errors=True)
        note = trigger_scan(self.settings)
        self.update(pid, status="done", output=str(target), message=f"Audiobook ready. {note}".strip(),
                    files=sorted(p.name for p in target.iterdir() if not p.name.startswith(".")))
