import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .book import book_identity
from .compile import safe_name
from .config import Settings
from .projects import Projects, project_id
from .synth import MultiSynth
from .voices import PROVIDERS, list_voices

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 200 * 1024 * 1024
Speed = Annotated[float, Field(ge=0.5, le=2)]


class AnalyzeRequest(BaseModel):
    path: str
    use_ollama: bool = True


class VoicesRequest(BaseModel):
    voices: dict[str, str]


class CompileRequest(VoicesRequest):
    chapters: list[int]
    speed: Speed = 1.0
    format: str = Field("m4b", pattern="^(m4b|mp3)$")


class PreviewRequest(BaseModel):
    voice: str
    text: str = Field(min_length=1, max_length=400)
    speed: Speed = 1.0
    language: str = "en-US"


def _public(state: dict) -> dict:
    public = {k: v for k, v in state.items() if k not in ("paragraphs", "files")}
    if state.get("output"):
        files = state.get("files", [])
        public["files"] = [name for name in files if (Path(state["output"]) / name).is_file()]
        public["missing_files"] = len(files) - len(public["files"])
    return public


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.library.mkdir(parents=True, exist_ok=True)
    uploads = settings.data / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    # An unusable output folder is reported by /api/health instead of stopping the server.
    with contextlib.suppress(OSError):
        settings.output.mkdir(parents=True, exist_ok=True)
    projects = Projects(settings)
    app = FastAPI(title="Lyarr")

    def is_library_path(path: Path) -> bool:
        return any(path.is_relative_to(root.resolve()) for root in (settings.library, uploads))

    def source_path(value: str) -> Path:
        """Only EPUBs inside the library or the upload folder may be opened."""
        path = (settings.library / value).resolve()
        if not is_library_path(path):
            raise HTTPException(400, "Path is outside the library")
        if path.suffix.lower() != ".epub" or not path.is_file():
            raise HTTPException(404, "EPUB not found")
        return path

    def state_of(pid: str) -> dict:
        try:
            return projects.get(pid)
        except KeyError:
            raise HTTPException(404, "Unknown book") from None

    def run(action, *args):
        try:
            return _public(action(*args))
        except KeyError:
            raise HTTPException(404, "Unknown book") from None
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409 if isinstance(exc, RuntimeError) else 400, str(exc)) from None

    @app.get("/api/config")
    def config():
        return {
            "library": str(settings.library), "output": str(settings.output),
            "ollama": {"enabled": bool(settings.ollama_url), "model": settings.ollama_model},
            "tts": {"default_provider": settings.tts_provider, "providers": list(PROVIDERS)},
        }

    @app.get("/api/health")
    def health():
        """Ollama is optional, so it does not affect health."""
        if not projects.worker.is_alive():
            raise HTTPException(503, "The job worker has stopped")
        for folder in (settings.data, settings.output):
            if not (folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)):
                raise HTTPException(503, f"{folder} is not a writable folder")
        return {"ok": True}

    @app.get("/api/library")
    def library():
        statuses = {s["id"]: s["status"] for s in projects.all()}
        books = []
        for root in (settings.library, uploads):
            for path in sorted(root.rglob("*")):
                relative = path.relative_to(root)
                hidden = any(p.startswith(".") for p in relative.parts)
                if path.suffix.lower() != ".epub" or hidden or not os.path.isfile(path):
                    continue
                resolved = path.resolve()
                if not is_library_path(resolved):
                    continue
                pid = project_id(path)
                uploaded = root == uploads
                title, author = book_identity(resolved)
                books.append({"path": str(path) if uploaded else relative.as_posix(), "name": path.stem, "id": pid,
                              "folder": "Uploads" if uploaded else relative.parent.as_posix(),
                              "title": title, "author": author, "status": statuses.get(pid, ""),
                              "uploaded": uploaded})
        return books

    @app.post("/api/projects")
    def analyze(request: AnalyzeRequest):
        return run(projects.start_analysis, source_path(request.path), request.use_ollama)

    @app.post("/api/upload")
    def upload(file: UploadFile, use_ollama: bool = True):
        name = Path(file.filename or "").name
        if not name.lower().endswith(".epub"):
            raise HTTPException(400, "Choose an .epub file")
        if (file.size or 0) > MAX_UPLOAD:
            raise HTTPException(413, "EPUB is larger than 200 MB")
        target = uploads / safe_name(name[:-5], "book")
        target = target.with_name(target.name + ".epub")
        with tempfile.NamedTemporaryFile(dir=uploads, delete=False) as partial:
            shutil.copyfileobj(file.file, partial)
        Path(partial.name).replace(target)
        return run(projects.start_analysis, target, use_ollama)

    @app.get("/api/projects/{pid}")
    def project(pid: str):
        return _public(state_of(pid))

    @app.patch("/api/projects/{pid}/voices")
    def save_voices(pid: str, request: VoicesRequest):
        return run(projects.save_voices, pid, request.voices)

    @app.delete("/api/projects/{pid}", status_code=204)
    def remove_upload(pid: str):
        try:
            projects.remove_upload(pid, uploads.resolve())
        except KeyError:
            raise HTTPException(404, "Unknown book") from None
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409 if isinstance(exc, RuntimeError) else 400, str(exc)) from None
        return Response(status_code=204)

    @app.get("/api/projects")
    def all_projects():
        return [{k: s.get(k) for k in ("id", "name", "status")} | {"title": s.get("book", {}).get("title")}
                for s in projects.all()]

    @app.get("/api/voices")
    def voices(language: str = "en-US", provider: str | None = None):
        try:
            return list_voices(language, provider)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/voices/preview")
    def preview(request: PreviewRequest):
        synth = MultiSynth(settings.voices_dir, request.language)
        try:
            path = synth.cached(request.text, request.voice, request.speed, settings.data / "previews")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except OSError as exc:
            raise HTTPException(502, f"Could not prepare the voice: {type(exc).__name__}") from None
        return Response(path.read_bytes(), media_type="audio/wav")

    @app.post("/api/projects/{pid}/compile")
    def compile_project(pid: str, request: CompileRequest):
        state_of(pid)
        return run(projects.start_compile, pid, request.voices, request.chapters, request.speed, request.format)

    @app.post("/api/projects/{pid}/cancel")
    def cancel(pid: str):
        state_of(pid)
        projects.cancel(pid)
        return {"ok": True}

    @app.get("/api/projects/{pid}/files/{name}")
    def download(pid: str, name: str):
        state = state_of(pid)
        if name not in state.get("files", []) or not state.get("output"):
            raise HTTPException(404, "File not found")
        path = Path(state["output"]) / name
        if not path.is_file():
            raise HTTPException(404, "File not found")
        return FileResponse(path, filename=name)

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app
