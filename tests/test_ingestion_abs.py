import hashlib
import json
import shutil
import subprocess
import time
from dataclasses import replace
from html import escape
from pathlib import Path

import pytest
from ebooklib import epub
from fastapi.testclient import TestClient
from mutagen.id3 import ID3

from lyarr.book import load_book
from lyarr.compile import compile_book
from lyarr.projects import analyze
from lyarr.synth import PiperSynth
from lyarr.web import create_app


def write_epub(path, *, title="Harbor Lights", author="M. North", series="", paragraphs=None,
               cover=None, description="", published=""):
    book = epub.EpubBook()
    book.set_identifier("urn:isbn:978-1-4028-9462-6")
    book.set_title(title)
    book.add_author(author)
    book.set_language("en-US")
    book.add_metadata("DC", "publisher", "Beacon Press")
    book.add_metadata("DC", "subject", "Mystery")
    book.add_metadata("DC", "subject", "Adventure")
    if description:
        book.add_metadata("DC", "description", description)
    if published:
        book.add_metadata("DC", "date", published)
    if series:
        book.add_metadata("OPF", "meta", "", {"name": "calibre:series", "content": series})
        book.add_metadata("OPF", "meta", "", {"name": "calibre:series_index", "content": "2.0"})
    if cover:
        image, mime = cover
        book.set_cover(image.name, image.read_bytes(), create_page=False)
        book.get_item_with_id("cover-img").media_type = mime
    documents = []
    paragraphs = paragraphs or [("The Crossing", "The small boat crossed the harbor before dawn.")]
    for number, (heading, paragraph) in enumerate(paragraphs, 1):
        document = epub.EpubHtml(title=heading, file_name=f"chapter{number}.xhtml", lang="en-US")
        document.content = f"<h1>{escape(heading)}</h1><p>{escape(paragraph)}</p>"
        book.add_item(document)
        documents.append(document)
    book.toc = documents
    book.spine = documents
    book.add_item(epub.EpubNav())
    book.add_item(epub.EpubNcx())
    path.parent.mkdir(parents=True, exist_ok=True)
    epub.write_epub(str(path), book)
    return path


@pytest.mark.parametrize("calibre,expected", [
    ({"series": "Saga"}, ("Saga", "3")),
    ({"series": "Saga", "series_index": ""}, ("Saga", "3")),
    ({"series": "Saga", "series_index": "4.0"}, ("Saga", "4")),
    ({"series": "Other"}, ("Other", "")),
    ({"series": "", "series_index": "9"}, ("Saga", "3")),
])
def test_calibre_series_tags_complement_the_epub3_series(tmp_path, calibre, expected):
    path = write_epub(tmp_path / "book.epub")
    book = epub.read_epub(str(path))
    for title, number, ident in (("Reading list", "", "list"), ("Saga", "3", "saga")):
        book.add_metadata("OPF", "meta", title, {"property": "belongs-to-collection", "id": ident})
        kind = "series" if number else "set"
        book.add_metadata("OPF", "meta", kind, {"property": "collection-type", "refines": f"#{ident}"})
        if number:
            book.add_metadata("OPF", "meta", number, {"property": "group-position", "refines": f"#{ident}"})
    for name, content in calibre.items():
        book.add_metadata("OPF", "meta", "", {"name": f"calibre:{name}", "content": content})
    epub.write_epub(str(path), book)
    loaded = load_book(path)
    assert (loaded.series, loaded.series_index) == expected


@pytest.fixture(scope="module")
def cover_images(tmp_path_factory):
    root = tmp_path_factory.mktemp("covers")
    images = {}
    for suffix in ("jpg", "png", "webp"):
        path = root / f"image.{suffix}"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=32x32",
             "-frames:v", "1", "-threads", "1", str(path)],
            capture_output=True, check=True,
        )
        images[suffix] = path
    return images


def wait_for(client, pid, status):
    for _ in range(200):
        state = client.get(f"/api/projects/{pid}").json()
        if state["status"] in (status, "error"):
            assert state["status"] == status, state.get("error")
            return state
        time.sleep(0.05)
    pytest.fail(f"Project {pid} never reached {status}")


def queue_analysis(client, path):
    response = client.post("/api/projects", json={"path": path, "use_ollama": False})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def queue_compile(client, pid, audio_format="m4b"):
    response = client.post(f"/api/projects/{pid}/compile", json={
        "voices": {}, "chapters": [1], "format": audio_format,
    })
    assert response.status_code == 200, response.text


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def has_attached_cover(probe_data, codec):
    return any(stream["codec_name"] == codec and stream["disposition"]["attached_pic"] == 1
               for stream in probe_data["streams"])


@pytest.mark.parametrize("symlinked", [False, True])
def test_library_imports_nested_chaptarr_and_new_bounty_drops(settings, tmp_path, symlinked):
    settings.library.mkdir()
    if symlinked:
        alias = tmp_path / "library-link"
        alias.symlink_to(settings.library, target_is_directory=True)
        settings = replace(settings, library=alias)
    nested = "Chloé & Co./Les Échos #2/Harbor Lights/Échos #2 & 50%.EPUB"
    write_epub(settings.library / nested, title="Les Échos: #2 & 50%?", author="Chloé & Co.", series="Les Échos")
    write_epub(settings.library / ".staging" / "unfinished.epub")
    (settings.library / "notes.txt").touch()
    with TestClient(create_app(settings)) as client:
        assert [entry["path"] for entry in client.get("/api/library").json()] == [nested]
        bounty = "Book Bounty #12 & 50%.epub"
        write_epub(settings.library / bounty, title="Bounty Drop")
        entries = {entry["path"]: entry for entry in client.get("/api/library").json()}
        assert set(entries) == {nested, bounty}
        assert entries[nested]["folder"] == "Chloé & Co./Les Échos #2/Harbor Lights"
        assert entries[bounty]["folder"] == "."
        for path, title in [(nested, "Les Échos: #2 & 50%?"), (bounty, "Bounty Drop")]:
            pid = queue_analysis(client, path)
            assert pid == entries[path]["id"]
            assert wait_for(client, pid, "ready")["book"]["title"] == title


def test_reanalyze_uploaded_book_through_symlinked_data_root(settings, tmp_path):
    settings.data.mkdir()
    alias = tmp_path / "data-link"
    alias.symlink_to(settings.data, target_is_directory=True)
    source = write_epub(tmp_path / "Échos #2 & 50%.epub")
    with TestClient(create_app(replace(settings, data=alias))) as client, source.open("rb") as file:
        response = client.post("/api/upload?use_ollama=false", files={"file": (source.name, file)})
        assert response.status_code == 200, response.text
        pid = response.json()["id"]
        wait_for(client, pid, "ready")
        entry, = client.get("/api/library").json()
        assert entry["folder"] == "Uploads"
        assert entry["name"] == source.stem
        assert queue_analysis(client, entry["path"]) == pid
        assert wait_for(client, pid, "ready")["book"]["title"] == "Harbor Lights"
        assert client.delete(f"/api/projects/{pid}").status_code == 204
        assert client.get("/api/library").json() == []


@pytest.mark.parametrize(("suffix", "source_mime", "expected_mime"), [
    ("jpg", "image/jpeg", "image/jpeg"),
    ("jpg", "image/jpg", "image/jpeg"),
    ("jpg", "image/JPG", "image/jpeg"),
    ("png", "image/png", "image/png"),
    ("webp", "image/webp", "image/webp"),
])
def test_extracts_embedded_cover_before_sidecar(tmp_path, cover_images, suffix, source_mime, expected_mime):
    source = write_epub(tmp_path / "book.epub", cover=(cover_images[suffix], source_mime))
    (tmp_path / "cover.jpg").write_bytes(b"sidecar")
    book = load_book(source)
    assert book.cover == cover_images[suffix].read_bytes()
    assert book.cover_mime == expected_mime


@pytest.mark.parametrize(("name", "suffix", "mime"), [
    ("COVER.JPG", "jpg", "image/jpeg"),
    ("Cover.JpEg", "jpg", "image/jpeg"),
    ("cover.PNG", "png", "image/png"),
    ("CoVeR.WeBp", "webp", "image/webp"),
])
def test_extracts_sibling_cover(tmp_path, cover_images, name, suffix, mime):
    source = write_epub(tmp_path / "book.epub")
    (tmp_path / "cover.gif").touch()
    shutil.copyfile(cover_images[suffix], tmp_path / name)
    book = load_book(source)
    assert book.cover == cover_images[suffix].read_bytes()
    assert book.cover_mime == mime


def test_epub_without_cover_ignores_unrecognized_names_and_directories(tmp_path):
    source = write_epub(tmp_path / "book.epub")
    (tmp_path / "cover.png").mkdir()
    (tmp_path / "back-cover.jpg").touch()
    book = load_book(source)
    assert book.cover is None
    assert book.cover_mime == ""


def test_special_character_export_preserves_audiobookshelf_metadata(settings, cover_images, fake_piper):
    title = "L’été: #7? & 50% " + "é" * 80
    series = "Les Échos: #1? & 50%"
    chapter = "a" * 78 + ". Après: #7 & 50%?"
    second_chapter = "Finale; #8 = oui & non?"
    source = write_epub(
        settings.library / "Author" / "Les Échos" / "Book Seven" / "Été #7 & 50%.epub",
        title=title, author="NUL", series=series, description="A <b>coastal</b> tale & its sequel.",
        published="May 2025", cover=(cover_images["jpg"], "image/jpeg"),
        paragraphs=[(chapter, "A new adventure began."), (second_chapter, "They steered toward home.")],
    )
    book = load_book(source)
    book.cover_mime = "IMAGE/JPG"
    result = analyze(source, settings, False)
    paragraphs = {int(key): value for key, value in result["paragraphs"].items()}
    synth = PiperSynth(settings.voices_dir, book.language)
    target = compile_book(book, paragraphs, result["voices"], synth, settings.output, settings.data / "cache")
    assert target.parent.relative_to(settings.output).parts == ("_NUL", "Les Échos #1 & 50%")
    assert target.name.startswith("2 - L’été #7 & 50% ")
    assert len(target.name.encode()) in (149, 150)
    m4b, = target.glob("*.m4b")
    assert m4b.stem.startswith("L’été #7 & 50% ")
    assert len(m4b.stem.encode()) in (149, 150)
    container = probe(m4b)
    assert {k: container["format"]["tags"][k] for k in ("title", "artist", "album")} == {
        "title": title, "artist": "NUL", "album": title,
    }
    assert has_attached_cover(container, "mjpeg")
    assert [entry["tags"]["title"] for entry in container["chapters"]] == [chapter, second_chapter]
    metadata = json.loads((target / "metadata.json").read_text(encoding="utf-8"))
    chapters = metadata.pop("chapters")
    assert metadata == {
        "title": title, "subtitle": None, "authors": ["NUL"], "narrators": ["Lessac (en-US)"],
        "series": [series + " #2"], "genres": ["Mystery", "Adventure"], "publishedYear": "2025",
        "publishedDate": "May 2025", "publisher": "Beacon Press", "description": "A coastal tale & its sequel.",
        "isbn": "9781402894626", "asin": None, "language": "en-US", "explicit": False, "abridged": False, "tags": [],
    }
    for index, (sidecar, embedded) in enumerate(zip(chapters, container["chapters"], strict=True)):
        assert sidecar["id"] == index
        assert sidecar["title"] == embedded["tags"]["title"]
        assert sidecar["start"] == pytest.approx(float(embedded["start_time"]), abs=0.002)
        assert sidecar["end"] == pytest.approx(float(embedded["end_time"]), abs=0.002)
    assert (target / "reader.txt").read_text(encoding="utf-8") == "Lessac (en-US)"
    assert (target / "desc.txt").read_text(encoding="utf-8") == "A coastal tale & its sequel."
    assert (target / "cover.jpg").read_bytes() == cover_images["jpg"].read_bytes()

    assert compile_book(book, paragraphs, result["voices"], synth, settings.output, settings.data / "cache",
                        audio_format="mp3", chapters=[1]) == target
    mp3, = target.glob("*.mp3")
    assert mp3.name == f"01 - {'a' * 78}.mp3"
    assert not m4b.exists()
    container = probe(mp3)
    assert {k: container["format"]["tags"][k] for k in ("title", "artist", "album", "track")} == {
        "title": chapter, "artist": "NUL", "album": title, "track": "1",
    }
    assert has_attached_cover(container, "mjpeg")
    assert ID3(mp3).getall("APIC")[0].mime == "image/jpeg"


@pytest.mark.parametrize(("published", "expected_date"), [
    ("  January 2025  ", "January 2025"),
    ("2025年5月", "2025年5月"),
    ("2025-05-01T10:15:00Z", "2025-05-01"),
])
def test_publication_dates_in_export_metadata(settings, fake_piper, published, expected_date):
    source = write_epub(settings.library / "book.epub", published=published)
    book = load_book(source)
    result = analyze(source, settings, False)
    target = compile_book(book, {int(key): value for key, value in result["paragraphs"].items()},
                          result["voices"], PiperSynth(settings.voices_dir, book.language),
                          settings.output, settings.data / "cache")
    metadata = json.loads((target / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["publishedDate"] == expected_date
    assert metadata["publishedYear"] == "2025"


def test_export_metadata_does_not_invent_author_or_parse_partial_year(settings, fake_piper):
    source = write_epub(settings.library / "book.epub")
    book = replace(load_book(source), author="", published="12345")
    result = analyze(source, settings, False)
    target = compile_book(book, {int(key): value for key, value in result["paragraphs"].items()},
                          result["voices"], PiperSynth(settings.voices_dir, book.language),
                          settings.output, settings.data / "cache")
    metadata = json.loads((target / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["authors"] == []
    assert metadata["publishedYear"] is None
    assert metadata["publishedDate"] == "12345"
    assert not list(target.glob("cover.*"))
    assert not (target / "desc.txt").exists()


def test_project_without_source_hash_can_still_compile(settings, fake_piper):
    source = write_epub(settings.library / "book.epub")
    with TestClient(create_app(settings)) as client:
        pid = queue_analysis(client, source.name)
        wait_for(client, pid, "ready")
        state_file = settings.data / "projects" / pid / "state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        del state["source_sha256"]
        state_file.write_text(json.dumps(state), encoding="utf-8")
        queue_compile(client, pid)
        assert Path(wait_for(client, pid, "done")["output"]).is_dir()


def test_updated_epub_requires_reanalysis_and_reexport_cleans_stale_files(settings, cover_images, fake_piper):
    source = write_epub(
        settings.library / "Chaptarr" / "Harbor Lights.epub",
        cover=(cover_images["jpg"], "image/jpeg"), description="Original description.",
    )
    relative = source.relative_to(settings.library).as_posix()
    with TestClient(create_app(settings)) as client:
        pid = queue_analysis(client, relative)
        original = wait_for(client, pid, "ready")
        assert original["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        queue_compile(client, pid)
        target = Path(wait_for(client, pid, "done")["output"])
        old_audio, = target.glob("*.m4b")
        assert (target / "cover.jpg").is_file()
        assert (target / "desc.txt").read_text(encoding="utf-8") == "Original description."
        unrelated = target / "notes.txt"
        unrelated.write_text("keep me", encoding="utf-8")

        replacement_text = "The replacement edition tells an entirely different story."
        replacement = write_epub(
            source.with_suffix(".new.epub"), paragraphs=[("The Crossing", replacement_text)],
            cover=(cover_images["png"], "image/png"),
        )
        replacement.replace(source)
        fake_piper.clear()
        queue_compile(client, pid, "mp3")
        error = wait_for(client, pid, "error")
        assert error["error"] == "The EPUB changed since it was analyzed. Analyze it again."
        assert old_audio.is_file()
        assert not fake_piper

        assert queue_analysis(client, relative) == pid
        updated = wait_for(client, pid, "ready")
        assert [c["title"] for c in updated["chapters"]] == [c["title"] for c in original["chapters"]]
        assert updated["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest() != original["source_sha256"]
        queue_compile(client, pid, "mp3")
        assert Path(wait_for(client, pid, "done")["output"]) == target
        assert replacement_text in [text for _, text in fake_piper]
        assert not old_audio.exists()
        assert not (target / "cover.jpg").exists()
        assert not (target / "desc.txt").exists()
        assert (target / "cover.png").read_bytes() == cover_images["png"].read_bytes()
        assert unrelated.read_text(encoding="utf-8") == "keep me"
        mp3, = target.glob("*.mp3")
        assert has_attached_cover(probe(mp3), "png")

        foreign = target / "Purchased.M4B"
        foreign.write_bytes(b"foreign audio")
        previous_files = {path.name: path.read_bytes() for path in target.iterdir()}
        queue_compile(client, pid)
        assert "not overwriting" in wait_for(client, pid, "error")["error"]
        assert {path.name: path.read_bytes() for path in target.iterdir()} == previous_files
