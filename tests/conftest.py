import wave
from pathlib import Path

import pytest

from lyarr.config import Settings
from lyarr.synth import SAMPLE_RATE, PiperSynth

SAMPLE = Path(__file__).parent.parent / "examples" / "sample.epub"


@pytest.fixture
def fake_piper(monkeypatch, request):
    """Replace model download and inference with a short real WAV; records (voice, text)."""
    calls = []
    seconds = getattr(request, "param", 0.1)

    def speak(self, text, voice, speed, output):
        calls.append((voice, text))
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(b"\0\0" * int(SAMPLE_RATE * seconds))

    monkeypatch.setattr(PiperSynth, "speak", speak)
    return calls


@pytest.fixture
def settings(tmp_path):
    return Settings.from_env({"LYARR_DATA": str(tmp_path / "data"), "LYARR_LIBRARY": str(tmp_path / "books"),
                              "LYARR_OUTPUT": str(tmp_path / "audiobooks")})
