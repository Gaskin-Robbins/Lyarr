import json

import pytest
import requests

from lyarr import ollama
from lyarr.book import Chapter
from lyarr.characters import UNKNOWN, Paragraph, split_book


class Reply:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.fixture
def book():
    return split_book([Chapter(1, "One", ["Ann waited by Tom.", "“Hello.”", "“Goodbye.”"])])


def serve(monkeypatch, answer):
    requests_seen = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply({"models": [{"name": "qwen3:8b"}]}))

    def post(url, json, timeout):
        requests_seen.append(json)
        return answer()

    monkeypatch.setattr(requests, "post", post)
    return requests_seen


def test_model_labels_are_applied_and_inventions_rejected(monkeypatch, book):
    content = {"quotes": [{"id": 1, "speaker": "Ann"}, {"id": 2, "speaker": "Zaphod"}],
               "characters": [{"name": "Ann", "gender": "female"}]}
    seen = serve(monkeypatch, lambda: Reply({"message": {"content": json.dumps(content)}}))
    attributed, genders = book
    assert ollama.refine(attributed, genders, "http://x", "qwen3:8b") == ""
    assert [p.speaker for p in attributed[0][1:]] == ["Ann", "unknown"]
    assert genders["Ann"] == "female"
    assert seen[0]["think"] is False and "[Q1]" in seen[0]["messages"][0]["content"]


def test_unreachable_server_keeps_offline_guess(monkeypatch, book):
    def refuse(*a, **k):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "get", refuse)
    attributed, genders = book
    assert "not reachable" in ollama.refine(attributed, genders, "http://x", "qwen3:8b")


def test_missing_model_is_reported(monkeypatch, book):
    serve(monkeypatch, lambda: None)
    attributed, genders = book
    assert "not pulled" in ollama.refine(attributed, genders, "http://x", "llama3.1:8b")


def test_bad_output_keeps_offline_guess(monkeypatch, book):
    serve(monkeypatch, lambda: Reply({"message": {"content": "not json"}}))
    attributed, genders = book
    before = [p.speaker for p in attributed[0]]
    assert "failed on 1 of 1" in ollama.refine(attributed, genders, "http://x", "qwen3:8b")
    assert [p.speaker for p in attributed[0]] == before


def test_cleanup_groups_unknown_quotes_and_sends_only_nearby_context(monkeypatch):
    chapter = [Paragraph([(False, f"Narration {index}.")]) for index in range(20)]
    chapter[4] = Paragraph([(True, "“Already attributed.”"), (False, "said Ann.")], "Ann")
    chapter[6] = Paragraph([(True, "“First target.”")])
    chapter[8] = Paragraph([(True, "“Second target.”")])
    chapter[9] = Paragraph([(True, "“Third target.”")])
    chapter[17] = Paragraph([(True, "“Distant target.”")])
    content = {"quotes": [{"id": 1, "speaker": "Ann"}, {"id": 2, "speaker": "unknown"}]}
    seen = serve(monkeypatch, lambda: Reply({"message": {"content": json.dumps(content)}}))

    assert ollama.refine([chapter], {"Tom": ""}, "http://x", "qwen3:8b") == ""

    first, second = (request["messages"][0]["content"] for request in seen)
    assert "Known names so far: Ann, Tom" in first
    assert "[Q1] “First target.”" in first
    assert "[Q2] “Second target.”" in first
    assert "[Q3] “Third target.”" in first
    assert "\n“Already attributed.” said Ann.\n" in first
    assert "Narration 3." in first and "Narration 12." in first
    assert "Narration 2." not in first and "Narration 13." not in first
    assert "[Q1] “Distant target.”" in second and "First target." not in second
    assert [chapter[index].speaker for index in (4, 6, 8, 9, 17)] == ["Ann", "Ann", UNKNOWN, UNKNOWN, "Ann"]


def test_cleanup_splits_nearby_targets_at_chunk_budget(monkeypatch):
    chapter = [Paragraph([(True, "“First target.”")]), Paragraph([(True, "“Second target.”")])]
    monkeypatch.setattr(ollama, "CHUNK_CHARS", 40)
    seen = serve(monkeypatch, lambda: Reply({"message": {"content": "{}"}}))
    assert ollama.refine([chapter], {}, "http://x", "qwen3:8b") == ""
    first, second = (request["messages"][0]["content"] for request in seen)
    assert "[Q1] “First target.”\n“Second target.”" in first
    assert "“First target.”\n[Q1] “Second target.”" in second


def test_cleanup_skips_requests_when_no_quotes_need_attribution(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("No request is needed for a fully attributed book")

    monkeypatch.setattr(requests, "get", unexpected_request)
    monkeypatch.setattr(requests, "post", unexpected_request)
    chapter = [Paragraph([(False, "No quote here.")]), Paragraph([(True, "“Already attributed.”")], "Ann")]
    assert ollama.refine([chapter], {}, "http://x", "qwen3:8b") == ""
