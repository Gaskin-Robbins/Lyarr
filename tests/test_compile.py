import json
import subprocess

import pytest
from conftest import SAMPLE

from lyarr.compile import Cancelled, book_folder, compile_book, plan_segments, safe_name
from lyarr.projects import analyze
from lyarr.synth import PiperSynth
from lyarr.voices import default_assignments, parse_voice


@pytest.fixture
def analyzed(settings):
    from lyarr.book import load_book

    result = analyze(SAMPLE, settings, False)
    return load_book(SAMPLE), {int(k): v for k, v in result["paragraphs"].items()}, result


def build(settings, analyzed, tmp_path, **options):
    book, paragraphs, result = analyzed
    synth = PiperSynth(settings.voices_dir, book.language)
    return compile_book(book, paragraphs, result["voices"], synth, settings.output, tmp_path / "cache", **options)


def chapters_in(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return [c["tags"]["title"] for c in json.loads(out)["chapters"]]


def test_m4b_folder_is_ready_for_audiobookshelf(settings, analyzed, tmp_path, fake_piper):
    target = build(settings, analyzed, tmp_path)
    assert target.relative_to(settings.output).parts == (
        "Lyarr Samples", "Saltmarsh Stories", "1 - The Lantern at Saltmarsh")
    assert chapters_in(target / "The Lantern at Saltmarsh.m4b") == ["The Lantern", "The Point", "The Bell"]
    metadata = json.loads((target / "metadata.json").read_text())
    assert metadata["title"] == "The Lantern at Saltmarsh"
    assert metadata["authors"] == ["Lyarr Samples"]
    assert metadata["series"] == ["Saltmarsh Stories #1"]
    assert metadata["narrators"][0] == "Lessac (en-US)"
    assert len(metadata["narrators"]) == 5
    assert (target / "cover.jpg").is_file() and (target / "desc.txt").is_file()
    assert not (settings.output / ".lyarr-staging").exists()
    assert len({voice for voice, _ in fake_piper}) == 5


def test_recompiling_as_mp3_replaces_only_lyarr_files(settings, analyzed, tmp_path, fake_piper):
    target = build(settings, analyzed, tmp_path)
    (target / "notes.txt").write_text("mine")
    build(settings, analyzed, tmp_path, audio_format="mp3", chapters=[1, 2])
    assert sorted(p.name for p in target.glob("*.mp3")) == ["01 - The Lantern.mp3", "02 - The Point.mp3"]
    assert not list(target.glob("*.m4b"))
    assert (target / "notes.txt").read_text() == "mine"


def test_audio_lyarr_did_not_make_is_never_overwritten(settings, analyzed, tmp_path, fake_piper):
    target = book_folder(settings.output, analyzed[0])
    target.mkdir(parents=True)
    (target / "bought.m4b").write_bytes(b"original")
    with pytest.raises(FileExistsError):
        build(settings, analyzed, tmp_path)
    assert [p.name for p in target.iterdir()] == ["bought.m4b"]


def test_cancel_leaves_no_output(settings, analyzed, tmp_path, fake_piper):
    with pytest.raises(Cancelled):
        build(settings, analyzed, tmp_path, cancelled=lambda: True)
    assert not book_folder(settings.output, analyzed[0]).exists()
    assert not (settings.output / ".lyarr-staging").exists()


def test_segments_merge_by_voice_and_fall_back_to_narrator():
    paragraphs = [{"speaker": "Nobody", "spans": [(False, "He said,"), (True, "“No.”"), (False, "…")]}]
    assert plan_segments(paragraphs, {"narrator": "a"}) == [("a", "He said, “No.”", True)]


@pytest.mark.parametrize("value,expected", [
    ("A: B / C?", "A B C"), ("..", "Unknown"), ("CON", "_CON"), ("Trailing. ", "Trailing"),
])
def test_safe_name_is_windows_safe(value, expected):
    assert safe_name(value) == expected


@pytest.mark.parametrize("voice", ["", "../x", "en_US-nobody-medium", "en_US-lessac-medium#4"])
def test_invalid_voices_are_rejected(voice):
    with pytest.raises(ValueError):
        parse_voice(voice)


def test_suggested_voices_are_distinct_and_match_gender():
    cast = [{"id": "narrator", "gender": ""}, {"id": "A", "gender": "male"}, {"id": "B", "gender": "female"}]
    voices = default_assignments(cast, "en-US")
    assert len({voices["narrator"], voices["A"], voices["B"]}) == 3
    assert voices["A"] == "en_US-ryan-medium"
