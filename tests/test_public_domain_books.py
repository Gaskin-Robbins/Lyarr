"""Regressions found with two full Standard Ebooks novels, which are not in the repository.

Opt in with LYARR_TEST_BOOKS=<folder holding both EPUBs>. THIRD_PARTY_NOTICES.md has their sources and legal status.
"""

import os
from pathlib import Path

import pytest

from lyarr.book import load_book
from lyarr.characters import split_book, summarize
from lyarr.compile import book_folder, compile_book
from lyarr.synth import PiperSynth
from lyarr.voices import default_assignments

pytestmark = pytest.mark.skipif(not os.environ.get("LYARR_TEST_BOOKS"), reason="set LYARR_TEST_BOOKS")


def analyzed(name):
    book = load_book(Path(os.environ["LYARR_TEST_BOOKS"]) / name)
    attributed, genders = split_book(book.chapters)
    return book, attributed, summarize(attributed, genders)


@pytest.fixture(scope="module")
def musketeers():
    return analyzed("alexandre-dumas_the-three-musketeers_william-robson.epub")


@pytest.fixture(scope="module")
def pride():
    return analyzed("jane-austen_pride-and-prejudice.epub")


def test_pride_and_prejudice_cast(pride):
    book, _, cast = pride
    by_name = {c["name"]: c for c in cast}
    assert by_name["Mrs. Bennet"]["gender"] == "female" and by_name["Mrs. Bennet"]["aliases"] == []
    assert by_name["Mr. Bennet"]["gender"] == "male"
    assert by_name["Colonel Fitzwilliam"]["gender"] == "male"
    assert by_name["Miss Lydia Bennet"]["aliases"] == ["Lydia"]
    assert by_name["Mr. Wickham"]["gender"] == "male" and by_name["Mr. Wickham"]["aliases"] == ["Wickham"]
    assert not {"Having", "Many", "Ladyship"} & set(by_name)
    assert cast[1]["name"] == "Elizabeth"
    assert "Mrs. Bennet" in {c["name"] for c in cast[2:4]}


def test_three_musketeers_cast(musketeers):
    _, _, cast = musketeers
    by_name = {c["name"]: c for c in cast}
    assert cast[1]["name"] == "M. d’Artagnan" and cast[1]["aliases"] == ["d’Artagnan"]
    assert by_name["M. de Tréville"]["aliases"] == ["Tréville"]
    assert by_name["Madame Bonacieux"]["gender"] == "female" and by_name["Madame Bonacieux"]["aliases"] == []
    assert by_name["M. Bonacieux"]["gender"] == "male" and by_name["M. Bonacieux"]["aliases"] == ["Bonacieux"]
    assert by_name["Madame Coquenard"]["gender"] == "female"
    assert by_name["Lord de Winter"]["gender"] == "male"
    assert "The cardinal" in by_name
    assert not {"Artagnan", "These", "Eminence", "Majesty’s"} & set(by_name)


def test_series_comes_from_series_collections_only(musketeers, pride):
    assert (musketeers[0].series, musketeers[0].series_index) == ("D’Artagnan Romances", "1")
    assert (pride[0].series, pride[0].series_index) == ("", "")


@pytest.mark.parametrize("fixture", ["musketeers", "pride"])
def test_opening_chapters_compile(fixture, request, settings, tmp_path, fake_piper):
    book, attributed, cast = request.getfixturevalue(fixture)
    paragraphs = {
        chapter.idx: [{"speaker": p.speaker, "spans": p.spans} for p in parsed]
        for chapter, parsed in zip(book.chapters, attributed, strict=True)
    }
    first = next(c.idx for c in book.chapters if c.title == "I" or c.title.startswith("I:"))
    target = compile_book(
        book, paragraphs, default_assignments(cast, book.language), PiperSynth(settings.voices_dir, book.language),
        settings.output, tmp_path / "cache", chapters=[first, first + 1],
    )
    assert target == book_folder(settings.output, book)
    assert list(target.glob("*.m4b")) and (target / "cover.jpg").is_file()
    assert "1" in {text for _, text in fake_piper}
