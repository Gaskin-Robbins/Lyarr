import argparse
import json
import logging
import tempfile
from pathlib import Path

from .book import load_book
from .compile import compile_book
from .config import Settings
from .projects import analyze
from .synth import MultiSynth
from .voices import PROVIDERS


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lyarr", description="EPUB to multi-voice Audiobookshelf audiobooks")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the review and compile web UI")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8756)
    cast = commands.add_parser("cast", help="print the characters of an EPUB by prominence")
    build = commands.add_parser("compile", help="compile without the UI, using suggested voices unless overridden")
    for command in (cast, build):
        command.add_argument("epub", type=Path)
        command.add_argument("--no-ollama", action="store_true")
        command.add_argument("--provider", choices=PROVIDERS, help="provider for suggested voices")
    build.add_argument("--voice", action="append", default=[], metavar="CHARACTER=VOICE")
    build.add_argument("--format", choices=("m4b", "mp3"), default="m4b")
    build.add_argument("--speed", type=float, default=1.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()

    if args.command == "serve":
        import uvicorn

        from .web import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0

    result = analyze(args.epub, settings, not args.no_ollama, provider=args.provider)
    if result["notice"]:
        logging.warning(result["notice"])
    if args.command == "cast":
        print(json.dumps([{k: c[k] for k in ("name", "gender", "words", "lines", "share")}
                          | {"suggested_voice": result["voices"][c["id"]]} for c in result["cast"]], indent=2))
        return 0

    voices = result["voices"]
    ids = {c["name"].lower(): c["id"] for c in result["cast"]}
    for item in args.voice:
        name, _, voice = item.partition("=")
        if name.lower() not in ids:
            parser.error(f"Unknown character {name!r}. Characters: {', '.join(c['name'] for c in result['cast'])}")
        voices[ids[name.lower()]] = voice
    book = load_book(args.epub)
    with tempfile.TemporaryDirectory() as cache:
        target = compile_book(
            book, {int(k): v for k, v in result["paragraphs"].items()}, voices,
            MultiSynth(settings.voices_dir, book.language), settings.output, Path(cache),
            speed=args.speed, audio_format=args.format,
        )
    print(target)
    return 0
