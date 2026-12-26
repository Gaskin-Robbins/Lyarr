import wave
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from lyarr import synth as synthesis
from lyarr.synth import SAMPLE_RATE, InProcessPiper, PiperSynth, PiperVoice

VOICE = "en_US-kathleen-low"


@pytest.fixture
def synth(settings, monkeypatch):
    monkeypatch.delenv("PIPER_HOST", raising=False)
    monkeypatch.setenv("PIPER_MODEL_DIR", str(settings.voices_dir))
    return PiperSynth(settings.voices_dir)


def test_speak_cleans_partial_after_failure(synth, tmp_path, monkeypatch):
    def fail(_provider, text, path, tags):
        assert path == str(tmp_path / "output.partial.wav")
        Path(path).write_bytes(b"interrupted")
        raise OSError("synthesis failed")

    monkeypatch.setattr(InProcessPiper, "text_to_speech", fail)
    output = tmp_path / "output.wav"
    with pytest.raises(OSError, match="synthesis failed"):
        synth.speak("Hello.", VOICE, 1.0, output)
    assert not list(tmp_path.glob("*.wav"))


def test_cache_keys_include_voice_speed_and_text(synth, tmp_path, monkeypatch):
    calls = []

    def speak(text, voice, speed, output):
        calls.append((text, voice, speed))
        output.write_bytes(b"audio")

    monkeypatch.setattr(synth, "speak", speak)
    variants = [
        ("Hello.", VOICE, 1.0),
        ("Hello.", "en_US-danny-low", 1.0),
        ("Hello.", VOICE, 1.5),
        ("Goodbye.", VOICE, 1.0),
    ]
    cache = tmp_path / "cache"
    paths = [synth.cached(*args, cache) for args in variants]
    assert len(set(paths)) == len(variants)
    assert [synth.cached(*args, cache) for args in variants] == paths
    assert calls == variants


@pytest.mark.parametrize("deleted", [".onnx", ".onnx.json"])
def test_download_recovers_missing_model_file(synth, settings, tmp_path, monkeypatch, deleted):
    downloads = []
    files = {f"{VOICE}.onnx": b"model", f"{VOICE}.onnx.json": b"config"}

    def download(url, *, stream, timeout):
        name = urlsplit(url).path.rsplit("/", 1)[1]
        downloads.append(name)
        response = Mock()
        response.iter_content.return_value = [files[name]]
        return nullcontext(response)

    def write_wav(text, wav, config):
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0\0" * 100)

    loaded = Mock()
    loaded.synthesize_wav.side_effect = write_wav
    load = Mock(return_value=loaded)
    monkeypatch.setattr("requests.get", download)
    monkeypatch.setattr(synthesis, "_MODELS", {})
    monkeypatch.setattr(PiperVoice, "load", load)

    output = tmp_path / "output.wav"
    synth.speak("Hello.", VOICE, 1.0, output)
    assert downloads == list(files)
    assert {path.name: path.read_bytes() for path in settings.voices_dir.iterdir()} == files

    name = f"{VOICE}{deleted}"
    (settings.voices_dir / name).unlink()
    output.unlink()
    synth.speak("Hello again.", VOICE, 1.0, output)
    assert downloads == [*files, name]
    assert (settings.voices_dir / name).read_bytes() == files[name]
    load.assert_called_once_with(settings.voices_dir / f"{VOICE}.onnx")
    with wave.open(str(output), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getnframes()) == (SAMPLE_RATE, 1, 100)


@pytest.mark.parametrize("speed,scale", [(0.5, 2.0), (1.0, 1.0), (1.5, 0.667), (2.0, 0.5)])
def test_speak_forwards_inverse_length_scale(synth, tmp_path, monkeypatch, speed, scale):
    def render(provider, text, path, tags):
        assert provider.config.piper_length_scale == scale
        Path(path).write_bytes(b"audio")

    monkeypatch.setattr(InProcessPiper, "text_to_speech", render)
    output = tmp_path / "output.wav"
    synth.speak("Hello.", VOICE, speed, output)
    assert output.read_bytes() == b"audio"
