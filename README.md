<p align="center"><img src="https://raw.githubusercontent.com/Gaskin-Robbins/Lyarr/main/src/lyarr/static/harp.svg" alt="Lyarr harp" width="96"></p>

<h1 align="center">Lyarr</h1>

<p align="center">Turn the EPUBs in your Chaptarr library into full-cast audiobooks for Audiobookshelf.</p>

Lyarr reads an EPUB, finds the narrator and characters, and lists them by prominence (how many words each one voices). You can assign each character a [Piper](https://github.com/OHF-Voice/piper1-gpl) or [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) voice and compile them together. Piper is the default. Lyarr builds on [p0n1/epub_to_audiobook](https://github.com/p0n1/epub_to_audiobook) for EPUB parsing, Piper voices and M4B packaging.

See the [DeepWiki-style guide](docs/DEEPWIKI.md) for the architecture, the pipeline and a code map.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and `ffmpeg` on your PATH.

```sh
uv sync
LYARR_LIBRARY=/path/to/epubs LYARR_OUTPUT=/path/to/audiobooks uv run lyarr serve
```

Open <http://127.0.0.1:8756>, then choose a book (or upload one) and review the cast. Use the **TTS provider** filter to browse voices, choose one per character, and use **▶ Preview** before compiling. Switching the filter does not change saved voices.

Kokoro offers 28 American and British English voices. Piper is the choice for other languages. On first use, Piper downloads the selected voice from Hugging Face; Kokoro downloads the v1.0 ONNX model and voice bundle (~354 MB total) from GitHub Releases. Both reuse the downloaded files under `LYARR_DATA/voices`.

To try it without your own books, set `LYARR_LIBRARY=examples` and open the bundled sample.

There is also a command line:

```sh
uv run lyarr cast examples/sample.epub
uv run lyarr compile examples/sample.epub --provider kokoro --voice "Pip=en_US-kathleen-low"
```

`--provider` (`piper` or `kokoro`) sets the suggested voices for `cast` or `compile`; it overrides `LYARR_TTS_PROVIDER` for that command. Use `--voice` to override individual assignments (e.g. `--voice "Pip=kokoro:bm_george"`).

## Docker Compose

Use [`docker-compose.example.yml`](docker-compose.example.yml) as your Compose file, or copy its `lyarr` service and `lyarr-data` volume into an existing stack. Set these in the `.env` file beside the Compose file to the host folders that Chaptarr and Audiobookshelf already use:

```sh
BOOKS_PATH=/path/to/books
AUDIOBOOKS_PATH=/path/to/audiobooks
```

Then `docker compose -f docker-compose.example.yml up -d --build lyarr` (leave out `-f` if you renamed or merged the file) and open <http://localhost:8756>.

The container runs as uid 1000, so on a Linux host `AUDIOBOOKS_PATH` must exist and be writable by that user (`sudo chown 1000 /path/to/audiobooks`), and the books must be readable by it. The healthcheck (`/api/health`) reports unhealthy when `/data` or `/audiobooks` is not writable; it does not depend on Ollama.

Ollama running on a Linux host listens only on `127.0.0.1` by default, which containers cannot reach. Start it with `OLLAMA_HOST=0.0.0.0` (and firewall the port from your network), or set `LYARR_OLLAMA_URL` in `.env` to wherever it is reachable.

A job that is running when the container restarts is marked as failed; run it again. Finished jobs, uploads and voices are kept in `lyarr-data`.

Lyarr finds books by scanning `/books`, so anything Chaptarr or Book Bounty drops there appears after **Refresh**. It does not call the Chaptarr API. `/books` is mounted read-only; uploads, voice models and job state live in the `lyarr-data` volume.

### Optional NVIDIA acceleration for Kokoro

The default image runs both providers on CPU. To enable Kokoro on a supported NVIDIA GPU, install an NVIDIA driver compatible with CUDA 13 (R580 or newer on Linux) and configure the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) for Docker. Uncomment the NVIDIA device reservation in the Compose example and add to `.env`:

```sh
LYARR_DOCKER_GPU=1
LYARR_ONNX_PROVIDER=CUDAExecutionProvider
# Optional: also use Kokoro for suggested voices on newly analyzed books.
LYARR_TTS_PROVIDER=kokoro
```

Re-run the Compose build and start command above. The GPU image substitutes the CUDA-enabled ONNX Runtime and includes its CUDA and cuDNN libraries; Piper still runs on CPU. To go back to CPU, remove the GPU settings and comment out the device reservation, then rebuild.

## Output

```
/audiobooks/Author/Title/                      (or Author/Series/1 - Title/)
    Title.m4b          chapter markers and cover (or one tagged MP3 per chapter)
    cover.jpg
    metadata.json      title, authors, narrators, series, chapters
    desc.txt
    reader.txt
```

Audiobookshelf picks new folders up through its folder watcher or a library scan. To have Lyarr start the scan, set `LYARR_ABS_URL`, `LYARR_ABS_TOKEN` (an Audiobookshelf API key) and `LYARR_ABS_LIBRARY_ID`. Lyarr replaces only files it made and refuses to write into a folder that already holds other audio.

## Character detection

The default is offline and rule based: speech tags, pronouns, action beats and turn-taking. It works best on conventionally punctuated prose and will misattribute some lines. Lines it cannot place are listed as **Unattributed lines** so you can give them a voice too.

For better attribution, point Lyarr at [Ollama](https://ollama.com):

```sh
LYARR_OLLAMA_URL=http://localhost:11434 LYARR_OLLAMA_MODEL=qwen3:8b uv run lyarr serve
```

The model only labels numbered quotes and never rewrites book text. Names that do not occur in the book are ignored, and if Ollama is unreachable, too slow, answers with invalid JSON or the model is missing, Lyarr falls back to the offline result and says so.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `LYARR_DATA` | `~/.lyarr` | Job state, uploads, voice models |
| `LYARR_LIBRARY` | `$LYARR_DATA/books` | Folder scanned for EPUBs |
| `LYARR_OUTPUT` | `$LYARR_DATA/audiobooks` | Audiobookshelf library folder |
| `LYARR_TTS_PROVIDER` | `piper` | Provider for new suggested voices (`piper` or `kokoro`) |
| `LYARR_OLLAMA_URL` | unset (off) | Ollama server |
| `LYARR_OLLAMA_MODEL` | `qwen3:8b` | Ollama model |
| `LYARR_OLLAMA_TIMEOUT` | `900` | Seconds to wait for each Ollama answer |
| `LYARR_ABS_URL`, `LYARR_ABS_TOKEN`, `LYARR_ABS_LIBRARY_ID` | unset | Scan Audiobookshelf after compiling |

Lyarr has no authentication. `serve` listens on `127.0.0.1` unless you pass `--host`.

## Development

```sh
uv run pytest
uv run ruff check .
```

The tests use a fake synthesizer and a fake Ollama, so they need only `ffmpeg`. `LYARR_DOCKER_TEST=1 uv run pytest tests/test_docker.py` also builds the image and runs the Compose example; it needs Docker and downloads a voice from Hugging Face. `examples/make_sample_epub.py` regenerates the sample book. To also test against two full novels, download the [public-domain test books](THIRD_PARTY_NOTICES.md#public-domain-test-books) into one folder and run `LYARR_TEST_BOOKS=<folder> uv run pytest tests/test_public_domain_books.py`.

To include the browser tests, run `uv run --with playwright pytest` with Chrome or Chromium on your PATH.
Set `LYARR_TEST_CHROME` if the browser is installed at a different path.

## License

Lyarr's own source code is released under the [MIT License](LICENSE). Its dependencies keep their own licenses, and some are copyleft (EbookLib is AGPL-3.0-or-later, piper-tts is GPL-3.0-or-later), so read [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) before you redistribute an install or a container image.

Piper voice models are licensed separately from Lyarr, and several (including the default narrator) restrict commercial or other use. The [Kokoro model and voices](THIRD_PARTY_NOTICES.md#kokoro-voice-models) are distributed under Apache-2.0. Check the [Piper voice notes](THIRD_PARTY_NOTICES.md#piper-voice-models) before you share or sell Piper audio. Convert only books you have the right to use.
