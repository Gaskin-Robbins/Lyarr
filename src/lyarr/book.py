"""Read an EPUB with epub_to_audiobook's parser and collect Audiobookshelf metadata."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from audiobook_generator.book_parsers.base_book_parser import get_book_parser
from audiobook_generator.config.general_config import GeneralConfig
from bs4 import BeautifulSoup
from ebooklib.exceptions import EpubException
from lxml.etree import XMLSyntaxError

COVER_MIMES = {
    "cover.jpg": "image/jpeg",
    "cover.jpeg": "image/jpeg",
    "cover.png": "image/png",
    "cover.webp": "image/webp",
}


def normalize_cover_mime(mime: str) -> str:
    mime = mime.lower()
    return "image/jpeg" if mime == "image/jpg" else mime


@dataclass
class Chapter:
    idx: int
    title: str
    paragraphs: list[str]


@dataclass
class Book:
    title: str
    author: str
    language: str = "en"
    description: str = ""
    publisher: str = ""
    published: str = ""
    isbn: str = ""
    series: str = ""
    series_index: str = ""
    genres: list[str] = field(default_factory=list)
    cover: bytes | None = None
    cover_mime: str = ""
    chapters: list[Chapter] = field(default_factory=list)


def _metadata(epub_book, namespace, name):
    try:
        return epub_book.get_metadata(namespace, name)
    except KeyError:
        return []


def _values(epub_book, name):
    return [value.strip() for value, _ in _metadata(epub_book, "DC", name) if value and value.strip()]


def _series(epub_book):
    metas = _metadata(epub_book, "OPF", "meta") + [
        (value, {**attrs, "name": name})
        for name in ("calibre:series", "calibre:series_index")
        for value, attrs in _metadata(epub_book, "OPF", name)
    ]
    entries = [(attrs.get("name") or attrs.get("property"), (attrs.get("content") or value or "").strip(), attrs)
               for value, attrs in metas]

    def refined(prop):
        return {attrs.get("refines"): content for key, content, attrs in entries if key == prop}

    types, positions = refined("collection-type"), refined("group-position")
    collections: dict[str, str] = {}
    calibre: dict[str, str] = {}
    for key, content, attrs in entries:
        if not content:
            continue
        ref = f"#{attrs['id']}" if "id" in attrs else None
        if key in ("calibre:series", "calibre:series_index"):
            calibre.setdefault(key, content)
        # A "set" collection is a reading list such as "100 Greatest Novels", not a series.
        elif key == "belongs-to-collection" and types.get(ref) != "set":
            collections.setdefault(content, positions.get(ref) or positions.get(None, ""))
    series = calibre.get("calibre:series") or next(iter(collections), "")
    index = calibre.get("calibre:series_index") if "calibre:series" in calibre else ""
    index = index or collections.get(series, "")
    return series, re.sub(r"\.0+$", "", index)


@lru_cache(maxsize=2048)
def _read_identity(path: Path, modified: int, size: int) -> tuple[str, str]:
    try:
        with ZipFile(path) as epub:
            def xml(name):
                with epub.open(name) as member:
                    data = member.read(1024 * 1024 + 1)
                if len(data) > 1024 * 1024:
                    raise ValueError("EPUB metadata is too large")
                return ElementTree.fromstring(data)

            container = xml("META-INF/container.xml")
            rootfile = container.find(".//{*}rootfile")
            if rootfile is not None:
                package = xml(rootfile.attrib["full-path"])
                metadata = package.find("{*}metadata")
                if metadata is not None:
                    dc = "{http://purl.org/dc/elements/1.1/}"
                    return tuple((metadata.findtext(dc + field) or "").strip() for field in ("title", "creator"))
    except (OSError, BadZipFile, KeyError, ValueError, RuntimeError, EOFError, ZlibError, ElementTree.ParseError):
        pass
    return "", ""


def book_identity(path: Path) -> tuple[str, str]:
    try:
        stat = path.stat()
    except OSError:
        return "", ""
    return _read_identity(path, stat.st_mtime_ns, stat.st_size)


def load_book(path: Path | str) -> Book:
    try:
        return _load_book(Path(path))
    except (EpubException, BadZipFile, XMLSyntaxError) as exc:
        raise ValueError("Could not read this EPUB. The file may be damaged; try another copy.") from exc


def _load_book(path: Path) -> Book:
    parser = get_book_parser(GeneralConfig(
        input_file=str(path), tts="piper", title_mode="auto", newline_mode="double", chapter_start=1,
        chapter_end=-1, footnote_mode="remove", remove_urls=True, remove_endnotes=False,
        remove_reference_numbers=False,
    ))
    epub_book = parser.get_book()
    chapters = []
    for number, parsed in enumerate(parser.get_parsed_chapters(". "), 1):
        paragraphs = getattr(parsed.text, "paragraphs", None) or parsed.text.split("\n\n")
        paragraphs = [" ".join(p.split()) for p in paragraphs if p.strip()]
        chapters.append(Chapter(number, parsed.display_title.replace("_", " ").strip() or f"Chapter {number}",
                                paragraphs))
    if not chapters:
        raise ValueError("The EPUB has no readable text")

    description = " ".join(_values(epub_book, "description"))
    if "<" in description:
        description = BeautifulSoup(description, "html.parser").get_text(" ", strip=True)
    identifiers = _values(epub_book, "identifier")
    isbn = next((m[0] for i in identifiers if (m := re.search(r"97[89]\d{10}", i.replace("-", "")))), "")
    series, series_index = _series(epub_book)
    published = next(iter(_values(epub_book, "date")), "")
    if re.match(r"^\d{4}-\d{2}-\d{2}", published):
        published = published[:10]

    cover = parser.get_book_cover()
    data, mime = (cover.data, normalize_cover_mime(cover.mime)) if cover else (None, "")
    if not data:
        siblings = {p.name.lower(): p for p in sorted(path.parent.iterdir()) if p.is_file()}
        for name, sidecar_mime in COVER_MIMES.items():
            if name in siblings:
                data, mime = siblings[name].read_bytes(), sidecar_mime
                break

    return Book(
        title=parser.get_book_title().strip(), author=parser.get_book_author().strip(),
        language=(parser.get_book_language() or "en").strip(), description=description,
        publisher=next(iter(_values(epub_book, "publisher")), ""),
        published=published, isbn=isbn, series=series,
        series_index=series_index, genres=_values(epub_book, "subject"), cover=data, cover_mime=mime,
        chapters=chapters,
    )
