import json

import pytest
import requests

from lyarr import ollama
from lyarr.book import Chapter
from lyarr.characters import split_book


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
