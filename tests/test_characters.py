from collections import Counter

from conftest import SAMPLE

from lyarr.book import Chapter, load_book
from lyarr.characters import NARRATOR, UNKNOWN, merge_aliases, split_book, split_quotes, summarize


def cast_of(*paragraphs):
    book, genders = split_book([Chapter(1, "One", list(paragraphs))])
    return book[0], {c["id"]: c for c in summarize(book, genders)}


def test_sample_cast_is_ordered_by_prominence_with_aliases_merged():
    book = load_book(SAMPLE)
    attributed, genders = split_book(book.chapters)
    cast = summarize(attributed, genders)
    assert [c["name"] for c in cast] == ["Narrator", "Mara Quill", "Tobias Fenn", "Pip", "Captain Elias Quill"]
    assert [c["words"] for c in cast] == sorted((c["words"] for c in cast), reverse=True)
    by_name = {c["name"]: c for c in cast}
    assert by_name["Captain Elias Quill"]["aliases"] == ["Elias"]
    assert by_name["Captain Elias Quill"]["gender"] == "male"
    assert by_name["Captain Elias Quill"]["lines"] == 5
    assert by_name["Tobias Fenn"]["lines"] == 7


def test_quote_splitting_handles_curly_straight_single_and_scare_quotes():
    assert split_quotes("“Go,” she said.", "double") == ([(True, "“Go,”"), (False, "she said.")], False)
    assert split_quotes('He said, "No."', "double")[0] == [(False, "He said,"), (True, '"No."')]
    assert split_quotes("‘I can’t,’ she said.", "single")[0][0] == (True, "‘I can’t,’")
    assert split_quotes("The so-called “expert” left.", "double")[0] == [(False, "The so-called “expert” left.")]
    assert split_quotes("“It goes on", "double")[1] is True


def test_tags_pronouns_and_alternation():
    paragraphs, cast = cast_of(
        "“Who is there?” asked Ann.",
        "“It is only me,” said Tom.",
        "“You are late.”",
        "“The bridge was out.”",
    )
    assert [p.speaker for p in paragraphs] == ["Ann", "Tom", "Ann", "Tom"]
    assert set(cast) == {"Ann", "Tom", NARRATOR}


def test_speech_that_runs_over_paragraphs_keeps_its_speaker():
    paragraphs, _ = cast_of("Ann said, “It began in winter.", "“Nobody noticed at first.”")
    assert [p.speaker for p in paragraphs] == ["Ann", "Ann"]


def test_first_person_tag_belongs_to_the_narrator():
    paragraphs, _ = cast_of("“Wait,” I said.")
    assert paragraphs[0].speaker == NARRATOR


def test_unattributable_line_is_reported_last():
    book, genders = split_book([Chapter(1, "One", ["“Hello.”", "“Fine,” said Ann."])])
    assert [c["id"] for c in summarize(book, genders)][-1] == UNKNOWN


def test_shared_surname_is_not_merged_when_ambiguous():
    mapping = merge_aliases(Counter({"Mara Quill": 3, "Elias Quill": 2, "Quill": 1}), {})
    assert mapping["Quill"] == "Quill"


def test_titles_of_the_other_gender_are_not_merged():
    mapping = merge_aliases(Counter({"Mr. Fenn": 3, "Mrs. Fenn": 2}), {})
    assert mapping == {"Mr. Fenn": "Mr. Fenn", "Mrs. Fenn": "Mrs. Fenn"}
