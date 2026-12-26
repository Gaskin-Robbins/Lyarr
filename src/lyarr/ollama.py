"""Optional dialogue attribution by a local Ollama model.

The model only labels numbered quotes; it never rewrites book text. Anything it leaves out or gets wrong in an
obvious way keeps the offline guess.
"""

import json
import logging
import re

import requests

from .characters import NARRATOR, UNKNOWN, Paragraph

logger = logging.getLogger(__name__)

CHUNK_CHARS = 5000
CONTEXT_PARAGRAPHS = 4
MAX_CONSECUTIVE_FAILURES = 3
CONNECT_TIMEOUT = 10

_SCHEMA = {
    "type": "object",
    "properties": {
        "quotes": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "speaker": {"type": "string"}},
            "required": ["id", "speaker"],
        }},
        "characters": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "gender": {"type": "string", "enum": ["male", "female", ""]}},
            "required": ["name", "gender"],
        }},
    },
    "required": ["quotes", "characters"],
}

_PROMPT = """You label who speaks each numbered quote in a novel excerpt.
Return JSON. In "quotes" give one entry per [Q#] with the speaker's name as written in the book.
Use one consistent name per person (prefer the fullest name). A name spoken inside a quote is usually the person
being addressed, not the speaker. Use "narrator" when a first-person narrator speaks as "I", and "unknown" when
the text does not tell. In "characters" list each speaker with their gender.
Known names so far: {names}

{excerpt}"""


def available(url: str, model: str, timeout: float = 3) -> str:
    """Return an empty string when the model can be used, otherwise the reason."""
    try:
        response = requests.get(f"{url}/api/tags", timeout=timeout)
        response.raise_for_status()
        names = {m["name"] for m in response.json().get("models", [])}
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        return f"Ollama is not reachable at {url} ({type(exc).__name__})"
    if model not in names and f"{model}:latest" not in names:
        return f"Ollama model {model} is not pulled"
    return ""


def _ask(url: str, model: str, prompt: str, timeout: float) -> dict:
    body = {
        "model": model, "stream": False, "format": _SCHEMA,
        "messages": [{"role": "user", "content": prompt}],
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 2048},
    }
    if model.startswith("qwen3"):
        body["think"] = False
    response = requests.post(f"{url}/api/chat", json=body, timeout=(CONNECT_TIMEOUT, timeout))
    response.raise_for_status()
    return json.loads(response.json()["message"]["content"])


def _chunks(paragraphs: list[Paragraph]):
    start = size = 0
    for index, paragraph in enumerate(paragraphs):
        size += sum(len(text) for _, text in paragraph.spans)
        if size >= CHUNK_CHARS:
            yield start, index + 1
            start, size = index + 1, 0
    if start < len(paragraphs):
        yield start, len(paragraphs)


def _excerpt(paragraphs, start, end):
    lines, targets = [], []
    for index in range(max(0, start - CONTEXT_PARAGRAPHS), end):
        parts = []
        number = None
        for quote, text in paragraphs[index].spans:
            if quote and index >= start:
                if number is None:
                    targets.append(index)
                    number = len(targets)
                    text = f"[Q{number}] {text}"
            parts.append(text)
        lines.append(" ".join(parts))
    return "\n".join(lines), targets


def _accept(name: str, text: str) -> str:
    """Reject labels that are not actually in the book, which are model inventions."""
    if not isinstance(name, str):
        return ""
    name = " ".join(name.split()).strip(" .,\"'")
    if name.lower() in (NARRATOR, "i", "the narrator"):
        return NARRATOR
    if not name or name.lower() in (UNKNOWN, "he", "she", "they") or len(name) > 60:
        return ""
    found = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE)
    if not found:
        return ""
    return "the " + name[4:].lower() if name.lower().startswith("the ") else name


def refine(
    book: list[list[Paragraph]], genders: dict[str, str], url: str, model: str, progress=None, *,
    timeout: float = 900, answered=lambda: None,
) -> str:
    """Overwrite speaker guesses in place. Return a notice when some or all of the book fell back.

    `answered` is called for each passage the model labelled successfully.
    """
    if reason := available(url, model):
        return f"{reason}; used offline attribution."
    text = " ".join(t for chapter in book for p in chapter for _, t in p.spans)
    work = [(chapter, start, end) for chapter in book for start, end in _chunks(chapter)]
    names = sorted({p.speaker for chapter in book for p in chapter if p.speaker not in (NARRATOR, UNKNOWN)})
    known = set(names)
    failed = consecutive = 0
    for number, (chapter, start, end) in enumerate(work):
        if progress:
            progress(number, len(work))
        excerpt, targets = _excerpt(chapter, start, end)
        if not targets:
            continue
        try:
            prompt = _PROMPT.format(names=", ".join(sorted(known)[:80]) or "none", excerpt=excerpt)
            answer = _ask(url, model, prompt, timeout)
            # Read the whole answer before applying any of it, so a bad entry leaves the passage untouched.
            speakers, found = {}, {}
            for item in answer.get("quotes", []):
                position = int(item["id"]) - 1
                if 0 <= position < len(targets) and (speaker := _accept(item["speaker"], text)):
                    speakers[targets[position]] = speaker
            for item in answer.get("characters", []):
                name = _accept(item["name"], text)
                if name and item.get("gender") in ("male", "female"):
                    found[name] = item["gender"]
            for index, speaker in speakers.items():
                chapter[index].speaker = speaker
                if speaker != NARRATOR:
                    known.add(speaker)
            genders.update(found)
            consecutive = 0
            answered()
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError, OverflowError,
                RecursionError) as exc:
            logger.warning("Ollama attribution failed for chunk %s: %s", number + 1, exc)
            failed += 1
            consecutive += 1
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                return "Ollama stopped responding; the remaining text used offline attribution."
    return f"Ollama failed on {failed} of {len(work)} passages; those used offline attribution." if failed else ""
