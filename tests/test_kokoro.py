import json
import wave
from unittest.mock import MagicMock

import numpy as np
import pytest
from conftest import SAMPLE
from requests import ConnectionError

from lyarr import cli, synth
from lyarr.characters import NARRATOR, UNKNOWN
from lyarr.config import Settings
from lyarr.synth import SAMPLE_RATE, KokoroSynth, MultiSynth
from lyarr.voices import default_assignments, list_voices, parse_voice, voice_label, voice_provider


def test_kokoro_catalog_and_default_cast():
    voices = list_voices("en-GB", "kokoro")
    assert voices[0] == {
        "id": "kokoro:bf_emma", "label": "Emma (Kokoro, en-GB)", "provider": "kokoro",
        "gender": "female", "recommended": True, "speakers": 1,
    }
    assert len({v["id"] for v in voices}) == len(voices) == 28
    assert voice_provider("en_US-lessac-medium") == "piper"
    assert all(voice_provider(v["id"]) == "kokoro" for v in voices)
    assert parse_voice("kokoro:am_adam") == ("am_adam", None)
    assert voice_label("kokoro:bm_george") == "George (Kokoro, en-GB)"

    empty = default_assignments([], "en-US", "kokoro")
    assert empty == {NARRATOR: "kokoro:af_heart", UNKNOWN: "kokoro:af_heart"}
    cast = [{"id": str(i), "gender": "male"} for i in range(10)]
    assigned = default_assignments(cast, "en-US", "kokoro")
    men = {v["id"] for v in voices if v["gender"] == "male"}
    assert len({assigned[c["id"]] for c in cast} & men) == len(cast)
    assert assigned["0"] == "kokoro:am_michael"
    assert default_assignments([], "en-US")[NARRATOR] == "en_US-lessac-medium"
    assert default_assignments([], "fr-FR", "kokoro")[NARRATOR].startswith("fr_FR-")


@pytest.mark.parametrize("voice", ["kokoro:", "kokoro:does_not_exist", "kokoro:af_heart#0", "kokoro:../af_heart"])
def test_invalid_kokoro_voice(voice):
    with pytest.raises(ValueError, match="Unknown Kokoro voice"):
        parse_voice(voice)


def test_tts_provider_setting():
    assert Settings.from_env({}).tts_provider == "piper"
    assert Settings.from_env({"LYARR_TTS_PROVIDER": "kokoro"}).tts_provider == "kokoro"
    with pytest.raises(ValueError, match="LYARR_TTS_PROVIDER"):
        Settings.from_env({"LYARR_TTS_PROVIDER": "other"})


def test_kokoro_synthesis_reuses_models_and_resamples(tmp_path, monkeypatch):
    monkeypatch.delenv("ONNX_PROVIDER", raising=False)
    response = MagicMock()
    response.__enter__.return_value.iter_content.return_value = [b"voice ", b"asset"]
    fetch = MagicMock(return_value=response)
    model = MagicMock()
    model.create.return_value = np.full(2400, 0.5, dtype=np.float32), 24000
    load = MagicMock(return_value=model)
    monkeypatch.setattr(synth, "get", fetch)
    monkeypatch.setattr(synth, "Kokoro", load)

    folder = tmp_path / "models"
    output = tmp_path / "preview.wav"
    KokoroSynth(folder).speak("Hello there.", "kokoro:bf_emma", 1.25, output)
    model.create.assert_called_once_with("Hello there.", voice="bf_emma", speed=1.25, lang="en-gb")
    with wave.open(str(output), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (SAMPLE_RATE, 1, 2)
        assert wav.getnframes() == 2205 and any(wav.readframes(wav.getnframes()))
    assert {p.name: p.read_bytes() for p in (folder / "kokoro").iterdir()} == {
        "kokoro-v1.0.onnx": b"voice asset", "voices-v1.0.bin": b"voice asset",
    }
    cache = tmp_path / "cache"
    cached = KokoroSynth(folder).cached("Hello.", "kokoro:af_heart", 1.0, cache)
    assert cached == KokoroSynth(folder).cached("Hello.", "kokoro:af_heart", 1.0, cache)
    model.create.assert_called_with("Hello.", voice="af_heart", speed=1.0, lang="en-us")
    assert (fetch.call_count, load.call_count, model.create.call_count) == (2, 1, 2)

    model.create.return_value = np.array([]), 24000
    empty = tmp_path / "empty.wav"
    with pytest.raises(ValueError, match="did not generate audio"):
        KokoroSynth(folder).speak("", "kokoro:af_heart", 1.0, empty)
    assert not empty.exists()


def test_failed_asset_download_is_not_published(tmp_path, monkeypatch):
    def interrupted(_):
        yield b"partial"
        raise ConnectionError("Disconnected")

    response = MagicMock()
    response.__enter__.return_value.iter_content.side_effect = interrupted
    monkeypatch.setattr(synth, "get", MagicMock(return_value=response))
    output = tmp_path / "preview.wav"
    with pytest.raises(ConnectionError, match="Disconnected"):
        KokoroSynth(tmp_path).speak("Hello.", "kokoro:af_heart", 1.0, output)
    assert list((tmp_path / "kokoro").iterdir()) == []
    assert not output.exists()


@pytest.mark.parametrize(("voice", "provider"), [("en_US-lessac-medium", "piper"), ("kokoro:af_heart", "kokoro")])
def test_multisynth_dispatches_speak_and_cache(tmp_path, voice, provider):
    multi = MultiSynth(tmp_path)
    multi.piper, multi.kokoro = MagicMock(), MagicMock()
    selected = getattr(multi, provider)
    other = multi.piper if provider == "kokoro" else multi.kokoro
    output = tmp_path / "speech.wav"
    multi.speak("Test.", voice, 1.0, output)
    assert multi.cached("Test.", voice, 1.0, tmp_path) == selected.cached.return_value
    selected.speak.assert_called_once_with("Test.", voice, 1.0, output)
    selected.cached.assert_called_once_with("Test.", voice, 1.0, tmp_path)
    assert other.mock_calls == []


def test_cli_provider_override(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LYARR_DATA", str(tmp_path))
    monkeypatch.setenv("LYARR_TTS_PROVIDER", "piper")
    args = [str(SAMPLE), "--no-ollama", "--provider", "kokoro"]
    assert cli.main(["cast", *args]) == 0
    cast = json.loads(capsys.readouterr().out)
    assert cast and all(c["suggested_voice"].startswith("kokoro:") for c in cast)

    compile_book = MagicMock(return_value=tmp_path / "output")
    monkeypatch.setattr(cli, "compile_book", compile_book)
    assert cli.main(["compile", *args, "--voice", "Pip=en_US-kathleen-low"]) == 0
    _, _, voices, provider, _, _ = compile_book.call_args.args
    assert voices[NARRATOR] == "kokoro:af_heart"
    assert voices["Pip"] == "en_US-kathleen-low"
    assert isinstance(provider, MultiSynth)

    with pytest.raises(SystemExit, match="2"):
        cli.main(["cast", str(SAMPLE), "--provider", "unknown"])
