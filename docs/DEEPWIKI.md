# Lyarr: DeepWiki-style guide

<details>
<summary>Relevant source files</summary>

- [README.md](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/README.md)
- [pyproject.toml](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/pyproject.toml)
- [src/lyarr/cli.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/cli.py)
- [src/lyarr/web.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/web.py)
- [src/lyarr/projects.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py)
- [src/lyarr/book.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/book.py)
- [src/lyarr/characters.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/characters.py)
- [src/lyarr/ollama.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/ollama.py)
- [src/lyarr/voices.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/voices.py)
- [src/lyarr/synth.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/synth.py)
- [src/lyarr/compile.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/compile.py)
- [src/lyarr/config.py](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/config.py)
- [src/lyarr/static/app.js](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/static/app.js)

</details>

Source links point to commit `132b185`, so their line numbers stay accurate as `main` moves on.

**Contents:** [Overview](#project-overview) · [Architecture](#system-architecture) · [Pipeline](#audiobook-generation-pipeline) · [EPUB parsing](#epub-parsing-and-metadata) · [Characters](#character-identification-and-attribution) · [Voices and synthesis](#voices-and-synthesis) · [Compiling](#compiling-and-publishing) · [Web app and CLI](#web-application-and-cli) · [Getting started](#getting-started) · [Configuration](#configuration-reference) · [Testing](#testing) · [Glossary](#glossary)

## Project overview

Lyarr is a Python application that turns an EPUB into a multi-voice audiobook laid out for [Audiobookshelf](https://github.com/advplyr/audiobookshelf). It finds the narrator and the characters, ranks them by how many words each one voices, lets you give each a [Piper](https://github.com/OHF-Voice/piper1-gpl) or [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) voice, and compiles an M4B with chapter markers or one MP3 per chapter. It builds on [p0n1/epub_to_audiobook](https://github.com/p0n1/epub_to_audiobook) for EPUB parsing, the Piper provider and M4B packaging.

Sources: [README.md:7-9](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/README.md#L7-L9), [pyproject.toml:11-21](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/pyproject.toml#L11-L21)

## System architecture

Two entry points, the web UI and the `lyarr` command, drive the same pipeline. The web server queues work for a single background thread and keeps one JSON state file per book. There is no database.

### Component architecture

```mermaid
flowchart TD
    subgraph UI[User interfaces]
        CLI["cli.py (lyarr serve / cast / compile)"]
        SPA["static/ (HTML, CSS, JS)"]
    end
    subgraph Server[Server and worker]
        WEB["web.py (FastAPI)"]
        PROJ["projects.py (queue, state)"]
    end
    subgraph Core[Pipeline]
        BOOK["book.py"]
        CHARS["characters.py"]
        OLL["ollama.py"]
        VOICES["voices.py"]
        SYNTH["synth.py"]
        COMP["compile.py"]
    end
    UP["epub_to_audiobook (parser, Piper provider, M4B packager)"]
    SPA -->|HTTP| WEB
    CLI -->|serve| WEB
    CLI -->|cast / compile| PROJ
    CLI --> COMP
    WEB --> PROJ
    PROJ --> BOOK
    PROJ --> CHARS
    PROJ -.optional.-> OLL
    PROJ --> VOICES
    PROJ --> COMP
    COMP --> SYNTH
    BOOK --> UP
    SYNTH --> UP
    COMP --> UP
```

Sources: [src/lyarr/cli.py:14-63](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/cli.py#L14-L63), [src/lyarr/web.py:45-175](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/web.py#L45-L175), [src/lyarr/projects.py:36-64](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py#L36-L64)

### Interface to code mapping

| You do | Web API | Code |
| --- | --- | --- |
| Pick or upload a book | `GET /api/library`, `POST /api/upload`, `POST /api/projects` | `library`, `upload`, `analyze` in `web.py` |
| Watch progress and review the cast | `GET /api/projects/{id}` | `Projects.get` |
| Audition a voice | `POST /api/voices/preview` | `MultiSynth.cached` |
| Compile | `POST /api/projects/{id}/compile` | `Projects.start_compile`, `compile_book` |
| Stop a job | `POST /api/projects/{id}/cancel` | `Projects.cancel` |
| Download the result | `GET /api/projects/{id}/files/{name}` | `download` in `web.py` |

Sources: [src/lyarr/web.py:77-172](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/web.py#L77-L172), [src/lyarr/projects.py:148-165](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py#L148-L165)

## Audiobook generation pipeline

```mermaid
sequenceDiagram
    participant U as You
    participant W as web.py
    participant P as Projects worker
    participant O as Ollama (optional)
    participant S as Piper or Kokoro
    U->>W: choose or upload an EPUB
    W->>P: queue analyze
    P->>P: load_book, split_book
    P-->>O: label numbered quotes
    P->>P: summarize, default_assignments
    U->>W: review cast, choose voices and chapters
    W->>P: queue compile
    loop each segment
        P->>S: synthesize or reuse cached WAV
    end
    P->>P: package and publish the book folder
    P-->>W: status done, file list
```

A project moves through `queued`, `analyzing`, `ready`, `queued`, `compiling` and `done`, or ends in `error` or `cancelled`. Jobs run one at a time. After a restart, any job that was queued or running is marked as an error so you can run it again, and leftover staging folders are cleared. Compiling is refused if the EPUB changed since it was analyzed.

Sources: [src/lyarr/projects.py:95-110](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py#L95-L110), [src/lyarr/projects.py:138-217](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py#L138-L217)

## EPUB parsing and metadata

`load_book` uses the upstream parser with footnote and URL removal, splits each chapter into paragraphs, and collects title, author, language, description, publisher, date, ISBN, series, subjects and cover. If the EPUB has no cover, a `cover.jpg`, `.jpeg`, `.png` or `.webp` beside it is used. A book with no readable text is rejected.

Sources: [src/lyarr/book.py:59-119](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/book.py#L59-L119)

## Character identification and attribution

### Offline rules

`split_book` first decides whether the book quotes with single or double marks, then finds names that appear next to speech verbs. For each quoted paragraph it tries these in order:

1. Carry over the speaker of a quote that stayed open from the previous paragraph.
2. A speech tag such as `said Mara`, or a pronoun that resolves to a recent name.
3. An action beat in the same paragraph or the narration immediately before it.
4. A character addressed by name in the previous turn of the exchange.
5. Alternation between the two most recent speakers.

Lyarr also looks backward through two-speaker exchanges to resolve unidentified opening turns. Anything left is **Unattributed lines**. `summarize` merges aliases that are unambiguous, then orders the cast by words voiced.

Sources: [src/lyarr/characters.py:86-115](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/characters.py#L86-L115), [src/lyarr/characters.py:235-308](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/characters.py#L235-L308), [src/lyarr/characters.py:334-407](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/characters.py#L334-L407)

### Optional Ollama refinement

With `LYARR_OLLAMA_URL` set, only unattributed quotes are numbered for Ollama to label, along with the known cast and up to three neighboring paragraphs on either side. Nearby quotes are grouped in passages of about 5,000 characters. The model never rewrites text or relabels attributed quotes. A name that does not occur in the book is discarded, and anything still unattributed uses the narrator's voice. If the server or model is unavailable, answers too slowly or with invalid JSON, the UI says so. After three failures in a row no further passages are sent.

Sources: [src/lyarr/ollama.py:17-59](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/ollama.py#L17-L59), [src/lyarr/ollama.py:102-165](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/ollama.py#L102-L165)

## Voices and synthesis

A voice ID is either a Piper model name such as `en_US-lessac-medium` (optionally with `#N` for a multi-speaker model) or a Kokoro voice such as `kokoro:af_heart`. Suggested voices come from the configured provider (Piper by default). The narrator gets the first recommended voice, characters get distinct voices matching their guessed gender where possible, and unattributed lines use the narrator's voice. Casts may mix providers.

`MultiSynth` routes by voice ID. `InProcessPiper` subclasses the upstream provider and keeps models loaded, instead of starting a process for every line. `KokoroSynth` loads the Kokoro model in ONNX Runtime using CPU or [optional NVIDIA CUDA acceleration](../README.md#optional-nvidia-acceleration-for-kokoro). Both produce 22,050 Hz mono PCM audio. Segments are cached by a hash of voice, speed and text.

Voice models download on first use and have their own licenses: see [Piper voice models](../THIRD_PARTY_NOTICES.md#piper-voice-models) and [Kokoro voice models](../THIRD_PARTY_NOTICES.md#kokoro-voice-models).

Sources: [src/lyarr/voices.py:24-35](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/voices.py#L24-L35), [src/lyarr/voices.py:72-88](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/voices.py#L72-L88), [src/lyarr/synth.py:18-68](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/synth.py#L18-L68)

## Compiling and publishing

`compile_book` turns each paragraph into runs of text that share a voice, synthesizes them, and joins them with short pauses into one WAV per chapter. It then packages an M4B or tagged MP3s and writes the Audiobookshelf sidecar files.

```
<output>/Author/Title/          (or Author/Series/1 - Title/)
    Title.m4b                   or 01 - Chapter.mp3, 02 - ...
    cover.jpg
    metadata.json
    desc.txt
    reader.txt
    .lyarr.json                 record of the files Lyarr made
```

The cover and `desc.txt` appear only when the EPUB provides them. The book is assembled in a staging folder and moved into place at the end, audio last. Lyarr replaces only the files it recorded and refuses to write into a folder that holds other audio. If the three `LYARR_ABS_*` settings are present, the web app then asks Audiobookshelf to scan the library.

Sources: [src/lyarr/compile.py:72-106](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/compile.py#L72-L106), [src/lyarr/compile.py:150-273](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/compile.py#L150-L273), [src/lyarr/projects.py:81-92](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/projects.py#L81-L92)

## Web application and CLI

The UI is plain HTML, CSS and JavaScript with no build step. It polls the project while a job is busy. The server opens only `.epub` files inside the library or upload folder and limits uploads to 200 MB. `GET /api/health` fails when the job worker has stopped or the data or output folder is not writable; Ollama does not affect it. The Docker healthcheck uses it. The app has **no authentication**, so keep it on localhost or a network you trust.

| Command | Purpose |
| --- | --- |
| `lyarr serve [--host H] [--port P]` | Run the web UI (default `127.0.0.1:8756`) |
| `lyarr cast BOOK.epub [--no-ollama]` | Print the cast and suggested voices as JSON |
| `lyarr compile BOOK.epub [--voice NAME=VOICE] [--format m4b\|mp3] [--speed N] [--no-ollama]` | Compile without the UI |

Sources: [src/lyarr/cli.py:14-40](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/cli.py#L14-L40), [src/lyarr/web.py:56-63](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/web.py#L56-L63), [src/lyarr/web.py:115-127](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/web.py#L115-L127), [src/lyarr/static/app.js:105-112](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/static/app.js#L105-L112)

## Getting started

You need [uv](https://docs.astral.sh/uv/) and `ffmpeg`.

```sh
uv sync
LYARR_LIBRARY=examples uv run lyarr serve
```

Open <http://127.0.0.1:8756> and choose the bundled sample. For Docker, set `BOOKS_PATH` and `AUDIOBOOKS_PATH` in `.env` and run `docker compose -f docker-compose.example.yml up -d --build lyarr`. The image runs as an unprivileged user (uid 1000), so on Linux the audiobooks folder must be writable by it.

Sources: [README.md:13-21](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/README.md#L13-L21), [Dockerfile:8-22](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/Dockerfile#L8-L22)

## Configuration reference

| Variable | Default | Meaning |
| --- | --- | --- |
| `LYARR_DATA` | `~/.lyarr` (`/data` in Docker) | Job state, uploads, voice models |
| `LYARR_LIBRARY` | `$LYARR_DATA/books` (`/books` in Docker) | Folder scanned for EPUBs |
| `LYARR_OUTPUT` | `$LYARR_DATA/audiobooks` (`/audiobooks` in Docker) | Audiobookshelf library folder |
| `LYARR_TTS_PROVIDER` | `piper` | Provider for new suggested voices (`piper` or `kokoro`) |
| `LYARR_OLLAMA_URL` | unset (off); the Compose example sets the host's Ollama | Ollama server |
| `LYARR_OLLAMA_MODEL` | `qwen3:8b` | Ollama model |
| `LYARR_OLLAMA_TIMEOUT` | `900` | Seconds to wait for each Ollama answer |
| `LYARR_ABS_URL`, `LYARR_ABS_TOKEN`, `LYARR_ABS_LIBRARY_ID` | unset | Audiobookshelf scan after compiling |

Sources: [src/lyarr/config.py:8-39](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/src/lyarr/config.py#L8-L39), [Dockerfile:8](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/Dockerfile#L8)

## Testing

```sh
uv run pytest
uv run ruff check .
```

The tests replace Piper and Ollama with fakes, so they need only `ffmpeg`. They cover attribution, ingestion, synthesis, compiling, recovery, the Ollama fallback and the web API. `LYARR_DOCKER_TEST=1 uv run pytest tests/test_docker.py` also builds the image and runs the Compose example; it needs Docker and downloads a voice.

Sources: [tests/conftest.py:13-32](https://github.com/Gaskin-Robbins/Lyarr/blob/132b185a014efa3ebe308a4a2d767623b1643a0c/tests/conftest.py#L13-L32)

## Glossary

| Term | Meaning |
| --- | --- |
| Cast | The narrator, characters and unattributed lines, ranked by words voiced |
| Project | One book's saved analysis, voice choices and job status |
| Segment | A run of text synthesized with one voice |
| Prominence | A speaker's share of all the words in the book |

## License

Lyarr is [MIT licensed](../LICENSE). Dependencies, voice models and books have their own terms: see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
