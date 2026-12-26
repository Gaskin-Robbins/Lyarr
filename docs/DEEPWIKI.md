# Lyarr: DeepWiki-style guide

<details>
<summary>Relevant source files</summary>

- [README.md](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/README.md)
- [pyproject.toml](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/pyproject.toml)
- [src/lyarr/cli.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/cli.py)
- [src/lyarr/web.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/web.py)
- [src/lyarr/projects.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py)
- [src/lyarr/book.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/book.py)
- [src/lyarr/characters.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/characters.py)
- [src/lyarr/ollama.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/ollama.py)
- [src/lyarr/voices.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/voices.py)
- [src/lyarr/synth.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/synth.py)
- [src/lyarr/compile.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/compile.py)
- [src/lyarr/config.py](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/config.py)
- [src/lyarr/static/app.js](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/static/app.js)

</details>

Source links point to commit `9fcd3a1`, so their line numbers stay accurate as `main` moves on.

**Contents:** [Overview](#project-overview) · [Architecture](#system-architecture) · [Pipeline](#audiobook-generation-pipeline) · [EPUB parsing](#epub-parsing-and-metadata) · [Characters](#character-identification-and-attribution) · [Voices and synthesis](#voices-and-synthesis) · [Compiling](#compiling-and-publishing) · [Web app and CLI](#web-application-and-cli) · [Getting started](#getting-started) · [Configuration](#configuration-reference) · [Testing](#testing) · [Glossary](#glossary)

## Project overview

Lyarr is a Python application that turns an EPUB into a multi-voice audiobook laid out for [Audiobookshelf](https://github.com/advplyr/audiobookshelf). It finds the narrator and the characters, ranks them by how many words each one voices, lets you give each a [Piper](https://github.com/OHF-Voice/piper1-gpl) voice, and compiles an M4B with chapter markers or one MP3 per chapter. It builds on [p0n1/epub_to_audiobook](https://github.com/p0n1/epub_to_audiobook) for EPUB parsing, the Piper provider and M4B packaging.

Sources: [README.md:7-9](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/README.md#L7-L9), [pyproject.toml:11-21](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/pyproject.toml#L11-L21)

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

Sources: [src/lyarr/cli.py:14-61](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/cli.py#L14-L61), [src/lyarr/web.py:43-160](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/web.py#L43-L160), [src/lyarr/projects.py:31-56](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py#L31-L56)

### Interface to code mapping

| You do | Web API | Code |
| --- | --- | --- |
| Pick or upload a book | `GET /api/library`, `POST /api/upload`, `POST /api/projects` | `library`, `upload`, `analyze` in `web.py` |
| Watch progress and review the cast | `GET /api/projects/{id}` | `Projects.get` |
| Audition a voice | `POST /api/voices/preview` | `PiperSynth.cached` |
| Compile | `POST /api/projects/{id}/compile` | `Projects.start_compile`, `compile_book` |
| Stop a job | `POST /api/projects/{id}/cancel` | `Projects.cancel` |
| Download the result | `GET /api/projects/{id}/files/{name}` | `download` in `web.py` |

Sources: [src/lyarr/web.py:72-157](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/web.py#L72-L157), [src/lyarr/projects.py:123-140](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py#L123-L140)

## Audiobook generation pipeline

```mermaid
sequenceDiagram
    participant U as You
    participant W as web.py
    participant P as Projects worker
    participant O as Ollama (optional)
    participant S as Piper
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

A project moves through `queued`, `analyzing`, `ready`, `queued`, `compiling` and `done`, or ends in `error` or `cancelled`. Jobs run one at a time. After a restart, any job that was queued or running is marked as an error so you can run it again.

Sources: [src/lyarr/projects.py:73-85](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py#L73-L85), [src/lyarr/projects.py:113-183](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py#L113-L183)

## EPUB parsing and metadata

`load_book` uses the upstream parser with footnote and URL removal, splits each chapter into paragraphs, and collects title, author, language, description, publisher, date, ISBN, series, subjects and cover. If the EPUB has no cover, a `cover.jpg` beside it is used. A book with no readable text is rejected.

Sources: [src/lyarr/book.py:47-102](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/book.py#L47-L102)

## Character identification and attribution

### Offline rules

`split_book` first decides whether the book quotes with single or double marks, then finds names that appear next to speech verbs. For each quoted paragraph it tries these in order:

1. Carry over the speaker of a quote that stayed open from the previous paragraph.
2. A speech tag such as `said Mara`, or a pronoun that resolves to a recent name.
3. An action beat that starts the paragraph.
4. Alternation between the two most recent speakers.

Anything left is **Unattributed lines**. `summarize` merges aliases that are unambiguous, then orders the cast by words voiced.

Sources: [src/lyarr/characters.py:76-105](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/characters.py#L76-L105), [src/lyarr/characters.py:215-285](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/characters.py#L215-L285), [src/lyarr/characters.py:306-367](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/characters.py#L306-L367)

### Optional Ollama refinement

With `LYARR_OLLAMA_URL` set, the book is sent to your Ollama server in passages of about 5,000 characters. The model only labels numbered quotes; it never rewrites text. A name that does not occur in the book is discarded. If the server or model is unavailable, or three passages in a row fail, the offline guesses stand and the UI says so.

Sources: [src/lyarr/ollama.py:17-58](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/ollama.py#L17-L58), [src/lyarr/ollama.py:101-148](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/ollama.py#L101-L148)

## Voices and synthesis

A voice ID is a Piper model name such as `en_US-lessac-medium`, with `#N` added to pick a speaker of a multi-speaker model. The narrator gets the first recommended voice for the book's language, characters get distinct voices matching their guessed gender where possible, and unattributed lines use the narrator's voice.

`InProcessPiper` subclasses the upstream provider and keeps models loaded, instead of starting a process for every line. Calls into Piper are serialized because espeak-ng phonemization is not thread safe. Segments are cached by a hash of voice, speed and text.

Voice models download on first use and have their own licenses: see [Piper voice models](../THIRD_PARTY_NOTICES.md#piper-voice-models).

Sources: [src/lyarr/voices.py:24-35](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/voices.py#L24-L35), [src/lyarr/voices.py:72-88](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/voices.py#L72-L88), [src/lyarr/synth.py:18-64](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/synth.py#L18-L64)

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

Sources: [src/lyarr/compile.py:30-64](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/compile.py#L30-L64), [src/lyarr/compile.py:97-197](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/compile.py#L97-L197), [src/lyarr/projects.py:59-70](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/projects.py#L59-L70)

## Web application and CLI

The UI is plain HTML, CSS and JavaScript with no build step. It polls the project while a job is busy. The server opens only `.epub` files inside the library or upload folder and limits uploads to 200 MB. It has **no authentication**, so keep it on localhost or a network you trust.

| Command | Purpose |
| --- | --- |
| `lyarr serve [--host H] [--port P]` | Run the web UI (default `127.0.0.1:8756`) |
| `lyarr cast BOOK.epub [--no-ollama]` | Print the cast and suggested voices as JSON |
| `lyarr compile BOOK.epub [--voice NAME=VOICE] [--format m4b\|mp3] [--no-ollama]` | Compile without the UI |

Sources: [src/lyarr/cli.py:14-39](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/cli.py#L14-L39), [src/lyarr/web.py:51-58](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/web.py#L51-L58), [src/lyarr/web.py:100-112](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/web.py#L100-L112), [src/lyarr/static/app.js:105-112](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/static/app.js#L105-L112)

## Getting started

You need [uv](https://docs.astral.sh/uv/) and `ffmpeg`.

```sh
uv sync
LYARR_LIBRARY=examples uv run lyarr serve
```

Open <http://127.0.0.1:8756> and choose the bundled sample. For Docker, set `BOOKS_PATH` and `AUDIOBOOKS_PATH` in `.env` and run `docker compose -f docker-compose.example.yml up -d --build lyarr`. The image runs as an unprivileged user (uid 1000), so on Linux the audiobooks folder must be writable by it.

Sources: [README.md:13-21](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/README.md#L13-L21), [Dockerfile:8-21](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/Dockerfile#L8-L21)

## Configuration reference

| Variable | Default | Meaning |
| --- | --- | --- |
| `LYARR_DATA` | `~/.lyarr` (`/data` in Docker) | Job state, uploads, voice models |
| `LYARR_LIBRARY` | `$LYARR_DATA/books` (`/books` in Docker) | Folder scanned for EPUBs |
| `LYARR_OUTPUT` | `$LYARR_DATA/audiobooks` (`/audiobooks` in Docker) | Audiobookshelf library folder |
| `LYARR_OLLAMA_URL` | unset (off); the Compose example sets the host's Ollama | Ollama server |
| `LYARR_OLLAMA_MODEL` | `qwen3:8b` | Ollama model |
| `LYARR_ABS_URL`, `LYARR_ABS_TOKEN`, `LYARR_ABS_LIBRARY_ID` | unset | Audiobookshelf scan after compiling |

Sources: [src/lyarr/config.py:7-33](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/src/lyarr/config.py#L7-L33), [Dockerfile:9](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/Dockerfile#L9)

## Testing

```sh
uv run pytest
uv run ruff check .
```

The tests replace Piper and Ollama with fakes, so they need only `ffmpeg`. They cover attribution, compiling, the Ollama fallback and the web API.

Sources: [tests/conftest.py:13-32](https://github.com/Gaskin-Robbins/Lyarr/blob/9fcd3a1cb8181b409f35592562ac7f4445855198/tests/conftest.py#L13-L32)

## Glossary

| Term | Meaning |
| --- | --- |
| Cast | The narrator, characters and unattributed lines, ranked by words voiced |
| Project | One book's saved analysis, voice choices and job status |
| Segment | A run of text synthesized with one voice |
| Prominence | A speaker's share of all the words in the book |

## License

Lyarr is [MIT licensed](../LICENSE). Dependencies, voice models and books have their own terms: see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
