"""Turn attributed chapters into an Audiobookshelf book folder."""

import contextlib
import json
import os
import re
import shutil
import tempfile
import wave
from collections.abc import Iterator
from pathlib import Path

from audiobook_generator.core.audio_io import export_pcm_file_to_audio
from audiobook_generator.core.audio_packager import package_m4b
from audiobook_generator.core.audio_tags import AudioTags
from audiobook_generator.core.cover_image import CoverImage
from audiobook_generator.utils.utils import set_audio_tags

from .book import Book, normalize_cover_mime
from .characters import NARRATOR, UNKNOWN
from .synth import SAMPLE_RATE, Synthesizer
from .voices import parse_voice, voice_label

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

MARKER = ".lyarr.json"
STAGING = ".lyarr-staging"
AUDIO_SUFFIXES = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac"}
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


_ROMAN = r"(?=[IVXL])(?:XL|L?X{0,3})(?:IX|IV|V?I{0,3})"
_UNITS = ["", "First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth",
          "Eleventh", "Twelfth", "Thirteenth", "Fourteenth", "Fifteenth", "Sixteenth", "Seventeenth", "Eighteenth",
          "Nineteenth", "Twentieth"]
_NUMBERED = {"Act", "Book", "Chapter", "Part", "Scene", "Volume"}


class Cancelled(Exception):
    pass


def _number(roman: str) -> int:
    values = [{"I": 1, "V": 5, "X": 10, "L": 50}[c] for c in roman]
    return sum(-v if v < following else v for v, following in zip(values, values[1:] + [0], strict=True))


def _regnal(match: re.Match) -> str:
    name, number = match[1], _number(match[2])
    if name in _NUMBERED:
        return f"{name} {number}"
    return f"{name} the {_UNITS[number]}" if number < len(_UNITS) else match[0]


def speakable(text: str, french: bool = False) -> str:
    """Spell out what espeak misreads in English: "XIV" comes out as "roman fourteen" and "M." as "em"."""
    if match := re.fullmatch(rf"({_ROMAN})\.?", text):
        return str(_number(match[1]))
    text = re.sub(rf"\b([A-Z][a-z]+) (?=[IVXL]{{2}})({_ROMAN})(?<=[IVXL])\b", _regnal, text)
    if french:
        text = re.sub(r"\bMM\.", "Messieurs", text)
        text = re.sub(r"\bM\.(?= (?:de |d’)?[A-ZÀ-Þ])", "Monsieur", text)
    return text


def _lock(folder: Path, *, wait: bool) -> int | None:
    """Lock a staging folder until the descriptor is closed or the process dies. None when it cannot be locked."""
    if fcntl is None:
        return None
    try:
        descriptor = os.open(folder, os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        return None
    return descriptor


def clear_stale_staging(output_root: Path) -> None:
    """Remove what killed compiles left behind, keeping the folders of compiles that are still running."""
    staging_root = output_root / STAGING
    with contextlib.suppress(OSError):
        for work in list(staging_root.iterdir()):
            if (lock := _lock(work, wait=False)) is None:
                continue
            try:
                with contextlib.suppress(OSError):
                    # An empty folder may belong to a compile that has not locked it yet.
                    if any(work.iterdir()):
                        shutil.rmtree(work, ignore_errors=True)
            finally:
                os.close(lock)
        staging_root.rmdir()


def safe_name(value: str, fallback: str = "Unknown") -> str:
    """A path component that is valid on Windows bind mounts as well as Linux."""
    name = " ".join(_UNSAFE.sub(" ", value).split()).strip(" .")
    name = name.encode("utf-8")[:150].decode("utf-8", "ignore").strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = f"_{name}"
    return name or fallback


def book_folder(root: Path, book: Book) -> Path:
    """Audiobookshelf layout: Author/Title, or Author/Series/N - Title."""
    folder = root / safe_name(book.author)
    title = safe_name(book.title, "Untitled")
    if not book.series:
        return folder / title
    prefix = f"{book.series_index} - " if book.series_index else ""
    return folder / safe_name(book.series) / safe_name(prefix + title)


def plan_segments(paragraphs: list[dict], voices: dict[str, str]) -> list[tuple[str, str, bool]]:
    """(voice, text, starts_paragraph) runs for one chapter, merging neighbours that share a voice."""
    segments = []
    for paragraph in paragraphs:
        starts = True
        for quote, text in paragraph["spans"]:
            if not re.search(r"\w", text):
                continue
            speaker = paragraph["speaker"] if quote else NARRATOR
            voice = voices.get(speaker) or voices.get(UNKNOWN) or voices[NARRATOR]
            if not starts and segments[-1][0] == voice:
                segments[-1] = (voice, f"{segments[-1][1]} {text}", segments[-1][2])
            else:
                segments.append((voice, text, starts))
            starts = False
    return segments


def _silence(seconds: float) -> bytes:
    return b"\0\0" * int(SAMPLE_RATE * seconds)


def _wav_chunks(source: wave.Wave_read) -> Iterator[bytes]:
    return iter(lambda: source.readframes(65536), b"")


def _write_chapter(path: Path, parts: list[tuple[Path, bool]]) -> float:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(SAMPLE_RATE)
        output.writeframes(_silence(0.6))
        for index, (part, starts_paragraph) in enumerate(parts):
            if index:
                output.writeframes(_silence(0.4 if starts_paragraph else 0.12))
            with wave.open(str(part), "rb") as source:
                for chunk in _wav_chunks(source):
                    output.writeframesraw(chunk)
        output.writeframes(_silence(0.9))
        return output.getnframes() / SAMPLE_RATE


def _metadata(book: Book, narrators: list[str], chapters: list[dict]) -> dict:
    series = [f"{book.series} #{book.series_index}" if book.series_index else book.series] if book.series else []
    year = re.search(r"(?<!\d)\d{4}(?!\d)", book.published)
    return {
        "tags": [], "chapters": chapters, "title": book.title, "subtitle": None,
        "authors": [book.author] if book.author else [],
        "narrators": narrators, "series": series, "genres": book.genres,
        "publishedYear": year[0] if year else None, "publishedDate": book.published or None,
        "publisher": book.publisher or None, "description": book.description or None, "isbn": book.isbn or None,
        "asin": None, "language": book.language, "explicit": False, "abridged": False,
    }


def _owned(path: Path, names: set[str], target: Path) -> bool:
    return path.name in names or any(new.exists() and path.samefile(new) for new in (target / n for n in names))


def _publish(staged: Path, target: Path) -> None:
    marker = target / MARKER
    previous = json.loads(marker.read_text()) if marker.is_file() else {"files": []}
    ours = set(previous["files"])
    if target.is_dir():
        foreign = [
            p.name for p in target.iterdir() if p.suffix.lower() in AUDIO_SUFFIXES and not _owned(p, ours, target)
        ]
        if foreign:
            raise FileExistsError(f"{target} already holds audio not made by Lyarr ({foreign[0]}); not overwriting")
    target.mkdir(parents=True, exist_ok=True)
    names = {p.name for p in staged.iterdir()}
    if ours != names:
        partial = marker.with_suffix(".partial")
        partial.write_text(json.dumps({**previous, "files": sorted(ours | names)}))
        partial.replace(marker)
    # Audio goes last so a watching Audiobookshelf sees the metadata first.
    for path in sorted(staged.iterdir(), key=lambda p: (p.suffix.lower() in AUDIO_SUFFIXES, p.name)):
        if path.name != MARKER:
            path.replace(target / path.name)
    for name in ours - names:
        old = target / Path(name).name
        if old.exists() and not _owned(old, names, target):
            old.unlink(missing_ok=True)
    (staged / MARKER).replace(marker)


def compile_book(
    book: Book, paragraphs: dict[int, list[dict]], voices: dict[str, str], synth: Synthesizer, output_root: Path,
    cache: Path, *, chapters: list[int] | None = None, speed: float = 1.0, audio_format: str = "m4b",
    progress=lambda done, total, message: None, cancelled=lambda: False,
) -> Path:
    if audio_format not in ("m4b", "mp3"):
        raise ValueError("Format must be m4b or mp3")
    if not 0.5 <= speed <= 2:
        raise ValueError("Speed must be between 0.5 and 2")
    for voice in voices.values():
        parse_voice(voice)
    selected = [c for c in book.chapters if chapters is None or c.idx in chapters]
    plans = [(c, plan_segments(paragraphs[c.idx], voices)) for c in selected]
    plans = [(c, plan) for c, plan in plans if plan]
    if not plans:
        raise ValueError("Select at least one chapter with text")
    english = book.language.lower().startswith("en")
    french = any("Monsieur" in p for c in book.chapters for p in c.paragraphs)
    total = sum(len(plan) for _, plan in plans)
    done = 0

    target = book_folder(output_root, book)
    output_root.mkdir(parents=True, exist_ok=True)
    staging_root = output_root / STAGING
    staging_root.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=staging_root))
    lock = _lock(work, wait=True)  # before anything is written, see clear_stale_staging
    try:
        staged = work / "book"
        staged.mkdir()
        audio, markers, start = [], [], 0.0
        used_voices: list[str] = []
        for number, (chapter, plan) in enumerate(plans, 1):
            parts = []
            for voice, text, starts_paragraph in plan:
                if cancelled():
                    raise Cancelled
                progress(done, total, f"Chapter {number}/{len(plans)}: {chapter.title}")
                if english:
                    text = speakable(text, french)
                parts.append((synth.cached(text, voice, speed, cache), starts_paragraph))
                used_voices.append(voice)
                done += 1
            wav = work / f"{number:04d}.wav"
            duration = _write_chapter(wav, parts)
            audio.append((number, chapter.title, str(wav)))
            markers.append({"id": number - 1, "start": round(start, 3), "end": round(start + duration, 3),
                            "title": chapter.title})
            start += duration

        if cancelled():
            raise Cancelled
        progress(total, total, "Packaging for Audiobookshelf")
        title = safe_name(book.title, "Untitled")
        cover = None
        cover_mime = normalize_cover_mime(book.cover_mime)
        if book.cover:
            suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(cover_mime)
            if suffix:
                cover = staged / f"cover{suffix}"
                cover.write_bytes(book.cover)
        narrators = [voice_label(voices[NARRATOR])]
        narrators += sorted({voice_label(v) for v in used_voices} - set(narrators))
        if audio_format == "m4b":
            package_m4b(audio, str(staged / f"{title}.m4b"), book.title, book.author,
                        cover_path=str(cover) if cover else None)
        else:
            width = max(2, len(str(len(audio))))
            for number, chapter_title, wav in audio:
                if cancelled():
                    raise Cancelled
                chapter_name = safe_name(chapter_title, "Chapter")[:80].rstrip(" .") or "Chapter"
                mp3 = staged / f"{number:0{width}d} - {chapter_name}.mp3"
                pcm = work / "chapter.pcm"
                with wave.open(wav, "rb") as source, pcm.open("wb") as output:
                    for chunk in _wav_chunks(source):
                        output.write(chunk)
                export_pcm_file_to_audio(str(pcm), str(mp3), "mp3", SAMPLE_RATE, 2, 1)
                set_audio_tags(str(mp3), AudioTags(
                    title=chapter_title, author=book.author, book_title=book.title, idx=number,
                    cover=CoverImage(book.cover, cover_mime) if cover else None))

        (staged / "metadata.json").write_text(
            json.dumps(_metadata(book, narrators, markers), indent=2, ensure_ascii=False), encoding="utf-8")
        (staged / "reader.txt").write_text(", ".join(narrators), encoding="utf-8")
        if book.description:
            (staged / "desc.txt").write_text(book.description, encoding="utf-8")
        files = sorted([p.name for p in staged.iterdir()] + [MARKER])
        (staged / MARKER).write_text(json.dumps({"files": files, "voices": voices, "speed": speed}, indent=2))
        if cancelled():
            raise Cancelled
        _publish(staged, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if lock is not None:
            os.close(lock)
        try:
            staging_root.rmdir()
        except OSError:
            pass
    return target
