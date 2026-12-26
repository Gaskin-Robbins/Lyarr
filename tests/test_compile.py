import json
import subprocess
import wave
from pathlib import Path

import pytest
from conftest import SAMPLE

from lyarr import cli
from lyarr import compile as compilation
from lyarr.book import Book, Chapter
from lyarr.compile import MARKER, Cancelled, book_folder, compile_book, plan_segments, safe_name, speakable
from lyarr.projects import analyze
from lyarr.synth import SAMPLE_RATE, InProcessPiper, PiperSynth
from lyarr.voices import default_assignments, parse_voice


@pytest.fixture
def analyzed(settings):
    from lyarr.book import load_book

    result = analyze(SAMPLE, settings, False)
    return load_book(SAMPLE), {int(k): v for k, v in result["paragraphs"].items()}, result


@pytest.fixture
def five_segments():
    book = Book("Trial", "Author", chapters=[Chapter(1, "First", []), Chapter(2, "Last", [])])
    paragraphs = {
        1: [{"speaker": "narrator", "spans": [(False, f"Segment {n}.")]} for n in range(1, 4)],
        2: [{"speaker": "narrator", "spans": [(False, f"Segment {n}.")]} for n in range(4, 6)],
    }
    return book, paragraphs, {"voices": {"narrator": "en_US-kathleen-low"}}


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
    for track, chapter in enumerate(("The Lantern", "The Point"), 1):
        mp3 = target / f"{track:02d} - {chapter}.mp3"
        out = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(mp3)],
                             capture_output=True, text=True, check=True).stdout
        audio = json.loads(out)
        assert any(stream["codec_name"] == "mp3" for stream in audio["streams"])
        tags = audio["format"]["tags"]
        assert (tags["title"], tags["artist"], tags["album"], tags["track"]) == (
            chapter, "Lyarr Samples", "The Lantern at Saltmarsh", str(track))

    build(settings, analyzed, tmp_path, audio_format="m4b")
    assert not list(target.glob("*.mp3"))
    assert chapters_in(target / "The Lantern at Saltmarsh.m4b") == ["The Lantern", "The Point", "The Bell"]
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


@pytest.mark.parametrize("speed", [0.49, 2.01])
def test_compile_rejects_speed_outside_range(settings, five_segments, tmp_path, fake_piper, speed):
    with pytest.raises(ValueError, match="Speed must be between 0.5 and 2"):
        build(settings, five_segments, tmp_path, speed=speed)
    assert not fake_piper


@pytest.mark.parametrize("args,speed", [([], 1.0), (["--speed", "1.5"], 1.5)])
def test_cli_forwards_compile_speed(settings, monkeypatch, args, speed):
    monkeypatch.setenv("LYARR_DATA", str(settings.data))

    def compile_options(*positional, **options):
        assert options == {"speed": speed, "audio_format": "mp3"}
        return settings.output

    monkeypatch.setattr(cli, "compile_book", compile_options)
    assert cli.main(["compile", str(SAMPLE), "--no-ollama", "--format", "mp3", *args]) == 0


def test_failed_compile_reuses_completed_segments(settings, five_segments, tmp_path, monkeypatch):
    calls = []
    fail = True

    def render(_provider, text, path, tags):
        calls.append(text)
        if fail and text == "Segment 3.":
            Path(path).write_bytes(b"interrupted")
            raise OSError("segment failed")
        with wave.open(path, "wb") as wav:
            wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0\0" * 100)

    monkeypatch.setattr(InProcessPiper, "text_to_speech", render)
    with pytest.raises(OSError, match="segment failed"):
        build(settings, five_segments, tmp_path)
    cache = tmp_path / "cache"
    assert calls == ["Segment 1.", "Segment 2.", "Segment 3."]
    assert len(list(cache.glob("*.wav"))) == 2
    assert not list(cache.glob("*.partial.wav"))
    assert not book_folder(settings.output, five_segments[0]).exists()
    assert not (settings.output / ".lyarr-staging").exists()

    fail = False
    calls.clear()
    target = build(settings, five_segments, tmp_path)
    assert calls == ["Segment 3.", "Segment 4.", "Segment 5."]
    assert len(list(cache.glob("*.wav"))) == 5
    assert chapters_in(target / "Trial.m4b") == ["First", "Last"]


@pytest.mark.parametrize("after_segments", [2, 5])
def test_cancel_after_segment_prevents_packaging(settings, five_segments, tmp_path, fake_piper, after_segments):
    messages = []
    with pytest.raises(Cancelled):
        build(settings, five_segments, tmp_path, cancelled=lambda: len(fake_piper) >= after_segments,
              progress=lambda done, total, message: messages.append(message))
    assert len(fake_piper) == after_segments
    assert "Packaging for Audiobookshelf" not in messages
    assert not book_folder(settings.output, five_segments[0]).exists()


@pytest.mark.parametrize("fmt,encoder", [("m4b", "package_m4b"), ("mp3", "export_pcm_file_to_audio")])
def test_cancel_during_packaging_prevents_publish(settings, five_segments, tmp_path, fake_piper, monkeypatch,
                                                  fmt, encoder):
    encodes = []
    encode = getattr(compilation, encoder)

    def encode_then_cancel(*args, **kwargs):
        encodes.append(args)
        return encode(*args, **kwargs)

    monkeypatch.setattr(compilation, encoder, encode_then_cancel)
    with pytest.raises(Cancelled):
        build(settings, five_segments, tmp_path, audio_format=fmt, cancelled=lambda: bool(encodes))
    assert len(encodes) == 1
    assert not book_folder(settings.output, five_segments[0]).exists()
    assert not (settings.output / ".lyarr-staging").exists()


@pytest.mark.parametrize("previous", [False, True])
def test_retry_interrupted_publish(tmp_path, monkeypatch, previous):
    target = tmp_path / "book"
    old_names = {MARKER, "old.m4b"} if previous else set()
    new_names = {MARKER, "01.mp3", "02.mp3", "metadata.json"}

    def stage(folder, names):
        folder.mkdir()
        for name in names - {MARKER}:
            (folder / name).write_text(name)
        (folder / MARKER).write_text(json.dumps({"files": sorted(names)}))
        return folder

    if previous:
        stage(target, old_names)
    staged = stage(tmp_path / "staged", new_names)
    replace = Path.replace

    def interrupted_replace(source, destination):
        if source == staged / "02.mp3":
            raise OSError("publish interrupted")
        return replace(source, destination)

    with monkeypatch.context() as patches:
        patches.setattr(Path, "replace", interrupted_replace)
        with pytest.raises(OSError, match="publish interrupted"):
            compilation._publish(staged, target)
    assert (target / "01.mp3").is_file()
    assert not (target / "02.mp3").exists()
    assert (target / "old.m4b").exists() == previous
    assert json.loads((target / MARKER).read_text())["files"] == sorted(old_names | new_names)

    compilation._publish(stage(tmp_path / "retry", new_names), target)
    assert {path.name for path in target.iterdir()} == new_names
    assert json.loads((target / MARKER).read_text())["files"] == sorted(new_names)


def test_publish_preserves_case_only_rename_on_case_insensitive_filesystem(tmp_path, monkeypatch):
    target = tmp_path / "book"
    target.mkdir()
    old = target / "01 - chapter one.mp3"
    new = target / "01 - Chapter One.mp3"
    old.write_text("original")
    (target / MARKER).write_text(json.dumps({"files": [MARKER, old.name]}))

    exists = Path.exists
    replace = Path.replace
    samefile = Path.samefile

    def on_disk(path):
        return old if path.parent == target and path.name == new.name else path

    def case_insensitive_samefile(path, other):
        return samefile(on_disk(path), on_disk(other))

    def case_preserving_replace(path, destination):
        return replace(path, on_disk(destination))

    monkeypatch.setattr(Path, "exists", lambda path: exists(on_disk(path)))
    monkeypatch.setattr(Path, "replace", case_preserving_replace)
    monkeypatch.setattr(Path, "samefile", case_insensitive_samefile)

    for content in ("replacement", "next compile"):
        staged = tmp_path / content
        staged.mkdir()
        (staged / new.name).write_text(content)
        (staged / MARKER).write_text(json.dumps({"files": [MARKER, new.name]}))
        compilation._publish(staged, target)
        assert sorted(path.name for path in target.iterdir()) == [MARKER, old.name]
        assert old.read_text() == content
        assert json.loads((target / MARKER).read_text())["files"] == [MARKER, new.name]


@pytest.mark.parametrize("fmt", ["m4b", "mp3"])
def test_long_chapter_is_assembled_in_chunks(settings, tmp_path, monkeypatch, fmt):
    texts = ["This is the first long paragraph. " * 150, "This is the last long paragraph. " * 150]
    book = Book("Long Trial", "Author", chapters=[Chapter(1, "Long Chapter", texts)])
    paragraphs = {1: [{"speaker": "narrator", "spans": [(False, text)]} for text in texts]}
    result = {"voices": {"narrator": "en_US-kathleen-low"}}
    frames = 150_000
    calls = []
    read_sizes = []
    readframes = wave.Wave_read.readframes

    def speak(self, text, voice, speed, output):
        calls.append(text)
        with wave.open(str(output), "wb") as wav:
            wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0\0" * frames)

    def read_chunk(source, count):
        read_sizes.append(count)
        return readframes(source, count)

    monkeypatch.setattr(PiperSynth, "speak", speak)
    monkeypatch.setattr(wave.Wave_read, "readframes", read_chunk)
    target = build(settings, (book, paragraphs, result), tmp_path, audio_format=fmt)
    assert calls == texts
    assert all(0 < count <= 65536 for count in read_sizes)
    markers = json.loads((target / "metadata.json").read_text())["chapters"]
    assert markers == [{"id": 0, "start": 0.0, "end": round(2 * frames / SAMPLE_RATE + 1.9, 3),
                        "title": "Long Chapter"}]
    assert len(list(target.glob(f"*.{fmt}"))) == 1


def test_segments_merge_by_voice_and_fall_back_to_narrator():
    paragraphs = [{"speaker": "Nobody", "spans": [(False, "He said,"), (True, "“No.”"), (False, "…")]}]
    assert plan_segments(paragraphs, {"narrator": "a"}) == [("a", "He said, “No.”", True)]


@pytest.mark.parametrize("value,expected", [
    ("A: B / C?", "A B C"), ("..", "Unknown"), ("CON", "_CON"), ("Trailing. ", "Trailing"),
])
def test_safe_name_is_windows_safe(value, expected):
    assert safe_name(value) == expected


@pytest.mark.parametrize("text,expected", [
    ("I", "1"), ("XLIII", "43"), ("LXVII.", "67"), ("Louis XIII rose.", "Louis the Thirteenth rose."),
    ("Chapter XII", "Chapter 12"), ("“I am,” said I.", "“I am,” said I."), ("MM. Athos", "Messieurs Athos"),
    ("M. de Tréville and M. Athos", "Monsieur de Tréville and Monsieur Athos"),
])
def test_text_espeak_misreads_is_spelled_out(text, expected):
    assert speakable(text, french=True) == expected


def test_initials_are_kept_outside_french_settings():
    assert speakable("M. Smith") == "M. Smith"


@pytest.mark.parametrize("text", ["Queen VICTORIA reigned.", "Sir IVAN bowed.", "Act IIII", "The LIVID Lady XXXX."])
def test_capitalized_words_are_not_read_as_numerals(text):
    assert speakable(text) == text


@pytest.mark.parametrize("voice", ["", "../x", "en_US-nobody-medium", "en_US-lessac-medium#4"])
def test_invalid_voices_are_rejected(voice):
    with pytest.raises(ValueError):
        parse_voice(voice)


def test_suggested_voices_are_distinct_and_match_gender():
    cast = [{"id": "narrator", "gender": ""}, {"id": "A", "gender": "male"}, {"id": "B", "gender": "female"}]
    voices = default_assignments(cast, "en-US")
    assert len({voices["narrator"], voices["A"], voices["B"]}) == 3
    assert voices["A"] == "en_US-ryan-medium"
