"""Voice catalogs for Piper model IDs (optionally with `#N`) and `kokoro:<name>` IDs."""

import re

from audiobook_generator.tts_providers.piper_tts_provider import voice_data

from .characters import NARRATOR, UNKNOWN

DEFAULT_PROVIDER = "piper"
PROVIDERS = (DEFAULT_PROVIDER, "kokoro")

_ENGLISH = {
    "en_US": {
        "female": ["lessac-medium", "amy-medium", "hfc_female-medium", "kristin-medium", "ljspeech-medium",
                   "kathleen-low"],
        "male": ["ryan-medium", "joe-medium", "hfc_male-medium", "john-medium", "norman-medium", "bryce-medium",
                 "kusal-medium", "danny-low"],
    },
    "en_GB": {
        "female": ["cori-medium", "alba-medium", "jenny_dioco-medium", "southern_english_female-low"],
        "male": ["alan-medium", "northern_english_male-medium"],
    },
}
_VOICE_ID = re.compile(r"(?P<model>[a-z]{2,3}_[A-Z]{2}-[^-#/\\.]+-(?:x_low|low|medium|high))(?:#(?P<speaker>\d+))?")
_KOKORO = {
    "af_heart": True, "af_bella": True, "af_nicole": True, "af_sarah": True,
    "af_alloy": False, "af_aoede": False, "af_jessica": False, "af_kore": False,
    "af_nova": False, "af_river": False, "af_sky": False,
    "am_michael": True, "am_fenrir": True, "am_puck": True, "am_adam": False,
    "am_echo": False, "am_eric": False, "am_liam": False, "am_onyx": False, "am_santa": False,
    "bf_emma": True, "bf_isabella": True, "bf_alice": False, "bf_lily": False,
    "bm_george": True, "bm_fable": True, "bm_daniel": False, "bm_lewis": False,
}


def voice_provider(voice: str) -> str:
    return "kokoro" if (voice or "").startswith("kokoro:") else DEFAULT_PROVIDER


def kokoro_locale(name: str) -> str:
    return "en-US" if name.startswith("a") else "en-GB"


def parse_voice(voice: str) -> tuple[str, int | None]:
    if voice_provider(voice) == "kokoro":
        name = voice.removeprefix("kokoro:")
        if name not in _KOKORO:
            raise ValueError(f"Unknown Kokoro voice: {voice}")
        return name, None
    match = _VOICE_ID.fullmatch(voice or "")
    if not match:
        raise ValueError(f"Invalid Piper voice: {voice!r}")
    language, name, quality = match["model"].split("-")
    qualities = voice_data.get(language, {}).get(name, {})
    if quality not in qualities:
        raise ValueError(f"Unknown Piper voice: {voice}")
    speaker = None if match["speaker"] is None else int(match["speaker"])
    if speaker is not None and speaker > (qualities[quality] or 0):
        raise ValueError(f"Voice {match['model']} has no speaker {speaker}")
    return match["model"], speaker


def voice_label(voice: str) -> str:
    model, speaker = parse_voice(voice)
    if voice_provider(voice) == "kokoro":
        return f"{model.split('_', 1)[1].title()} (Kokoro, {kokoro_locale(model)})"
    language, name, _ = model.split("-")
    label = f"{name.replace('_', ' ').title()} ({language.replace('_', '-')})"
    return label if speaker is None else f"{label} speaker {speaker}"


def _locales(language: str) -> list[str]:
    code = language.replace("-", "_")
    base = code.split("_")[0].lower()
    if base == "en":
        return ["en_GB", "en_US"] if code.lower() == "en_gb" else ["en_US", "en_GB"]
    matches = [locale for locale in voice_data if locale.split("_")[0] == base]
    return sorted(matches, key=lambda locale: locale.lower() != code.lower()) or ["en_US", "en_GB"]


def list_voices(language: str, provider: str | None = None) -> list[dict]:
    if provider is not None and provider not in PROVIDERS:
        raise ValueError(f"Unknown TTS provider: {provider}")
    voices = _piper_voices(language) if provider in (None, DEFAULT_PROVIDER) else []
    if provider in (None, "kokoro"):
        locale = kokoro_locale("b" if language.replace("_", "-").lower() == "en-gb" else "a")
        for name in sorted(_KOKORO, key=lambda name: kokoro_locale(name) != locale):
            voice = f"kokoro:{name}"
            voices.append({
                "id": voice, "label": voice_label(voice), "gender": "female" if name[1] == "f" else "male",
                "recommended": _KOKORO[name], "speakers": 1, "provider": "kokoro",
            })
    return voices


def _piper_voices(language: str) -> list[dict]:
    voices = []
    for locale in _locales(language):
        curated = {
            f"{locale}-{model}": gender
            for gender, models in _ENGLISH.get(locale, {}).items() for model in models
        }
        every = [f"{locale}-{name}-{quality}" for name, qualities in voice_data[locale].items()
                 for quality in qualities]
        for voice in [*curated, *(v for v in every if v not in curated)]:
            _, name, quality = voice.split("-")
            voices.append({
                "id": voice, "label": f"{voice_label(voice)} · {quality}", "gender": curated.get(voice, ""),
                "recommended": voice in curated, "speakers": (voice_data[locale][name][quality] or 0) + 1,
                "provider": DEFAULT_PROVIDER,
            })
    return voices


def default_assignments(cast: list[dict], language: str, provider: str = DEFAULT_PROVIDER) -> dict[str, str]:
    """Give the most prominent characters distinct voices that match their gender."""
    base = (language or "en").replace("_", "-").split("-")[0].lower()
    if provider == "kokoro" and base != "en" and any(locale.split("_")[0] == base for locale in voice_data):
        provider = DEFAULT_PROVIDER
    voices = list_voices(language, provider)
    preferred = [v for v in voices if v["recommended"]] or [v for v in voices if v["speakers"] == 1] or voices
    if provider == "kokoro":
        preferred += [v for v in voices if not v["recommended"]]
    pools = {g: [v["id"] for v in preferred if v["gender"] == g] for g in ("female", "male")}
    everyone = [v["id"] for v in preferred]
    narrator = everyone[0]
    used = {narrator}
    assignments = {NARRATOR: narrator}
    for index, character in enumerate(c for c in cast if c["id"] not in (NARRATOR, UNKNOWN)):
        gender = character["gender"] or ("male" if index % 2 else "female")
        pool = pools.get(gender) or everyone
        voice = next((v for v in pool if v not in used), pool[index % len(pool)])
        used.add(voice)
        assignments[character["id"]] = voice
    assignments[UNKNOWN] = narrator
    return assignments
