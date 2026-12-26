from collections import Counter

from conftest import SAMPLE

from lyarr.book import Chapter, load_book
from lyarr.characters import NARRATOR, UNKNOWN, find_names, merge_aliases, split_book, split_quotes, summarize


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


def test_unattributed_opening_turn_uses_later_speakers():
    paragraphs, _ = cast_of(
        "“Did it rain last night?",
        "“The streets are wet.”",
        "“Only for a moment,” said Ann.",
        "“I slept through it,” said Tom.",
    )
    assert [p.speaker for p in paragraphs] == ["Tom", "Tom", "Ann", "Tom"]


def test_lookahead_stays_within_one_dialogue_block_and_respects_address():
    paragraphs, _ = cast_of(
        "“Hello.”",
        "The house was quiet.",
        "An hour passed.",
        "The bell rang.",
        "“Can you hear me, Tom?”",
        "“I can,” said Ann.",
        "“So can I,” said Tom.",
    )
    assert [p.speaker for p in paragraphs if p.has_quote] == [UNKNOWN, UNKNOWN, "Ann", "Tom"]


def test_lookahead_does_not_treat_a_letter_as_a_dialogue_turn():
    paragraphs, _ = cast_of(
        "The letter read as follows:",
        "“Thank you for your hospitality.",
        "“I hope to see you again soon.”",
        "“What does it say?” asked Ann.",
        "“Nothing much,” said Tom.",
    )
    assert [p.speaker for p in paragraphs if p.has_quote] == [UNKNOWN, UNKNOWN, "Ann", "Tom"]


def test_address_in_a_letter_does_not_attribute_the_next_dialogue_line():
    for letter in [
        ["“Dear Tom, do send news.”"],
        ["“Dear Tom,", "“I hope to hear from you soon, Tom.”"],
    ]:
        paragraphs, _ = cast_of(
            "The letter read as follows:",
            *letter,
            "“Now what?”",
            "“I’m not sure,” said Tom.",
        )
        assert [p.speaker for p in paragraphs if p.has_quote] == [UNKNOWN] * (len(letter) + 1) + ["Tom"]


def test_direct_address_expects_a_character_who_has_not_spoken_in_the_exchange():
    paragraphs, _ = cast_of(
        "“Tom, what do you think?” said Ann.",
        "Rain fell against the window.",
        "“It seems fine to me.”",
        "“Let’s go,” said Tom.",
    )
    assert [p.speaker for p in paragraphs if p.has_quote] == ["Ann", "Tom", "Tom"]


def test_a_mention_is_not_a_direct_address():
    paragraphs, _ = cast_of("“Tom was right,” said Ann.", "“Of course.”", "“Yes,” said Tom.")
    assert [p.speaker for p in paragraphs] == ["Ann", UNKNOWN, "Tom"]


def test_a_name_in_a_list_is_not_a_direct_address():
    for line in ["“I invited Bob, Tom, and Alice,” said Ann.", "“Pick Bob, Tom, Alice, or Jane,” said Ann."]:
        paragraphs, _ = cast_of(line, "“Of course.”", "“I agree,” said Tom.")
        assert [p.speaker for p in paragraphs] == ["Ann", UNKNOWN, "Tom"]


def test_explicit_tag_takes_priority_over_direct_address():
    paragraphs, _ = cast_of("“Come here, Tom,” said Ann.", "“I will go first,” said Ann.", "“Fine,” said Tom.")
    assert [p.speaker for p in paragraphs] == ["Ann", "Ann", "Tom"]


def test_direct_address_does_not_override_an_incompatible_pronoun():
    paragraphs, _ = cast_of("“Come here, Mr. Brown,” said Ann.", "“Now, please,” she said.",
                            "“I’m coming,” said Mr. Brown.")
    assert [p.speaker for p in paragraphs] == ["Ann", UNKNOWN, "Mr. Brown"]


def test_lookahead_does_not_override_an_incompatible_pronoun():
    paragraphs, _ = cast_of("“Now, please,” she said.", "“There’s no hurry,” said Ann.",
                            "“I’m coming,” said Mr. Brown.")
    assert [p.speaker for p in paragraphs] == [UNKNOWN, "Ann", "Mr. Brown"]


def test_preceding_action_does_not_override_an_incompatible_pronoun():
    paragraphs, _ = cast_of("Mr. Brown adjusted his cuffs.", "“I have news,” she said.", "“Go on,” said Mr. Brown.")
    assert paragraphs[1].speaker == UNKNOWN


def test_preceding_paragraph_attributes_single_character_action():
    paragraphs, _ = cast_of("Ann set down her cup.", "“I have news.”", "“Listen,” said Ann.")
    assert paragraphs[1].speaker == "Ann"


def test_preceding_paragraph_with_two_characters_is_ambiguous():
    paragraphs, _ = cast_of("Ann waited by Tom.", "“Hello.”", "“Listen,” said Ann.", "“And?” said Tom.")
    assert paragraphs[1].speaker == "Tom"
    paragraphs, _ = cast_of("Ann waited by Tom.", "“Hello.”", "“Listen,” said Ann.",
                            "Silence fell.", "The bell rang.", "The door opened.", "“And?” said Tom.")
    assert paragraphs[1].speaker == UNKNOWN


def test_shared_surname_is_not_merged_when_ambiguous():
    mapping = merge_aliases(Counter({"Mara Quill": 3, "Elias Quill": 2, "Quill": 1}), {})
    assert mapping["Quill"] == "Quill"


def test_titles_of_the_other_gender_are_not_merged():
    mapping = merge_aliases(Counter({"Mr. Fenn": 3, "Mrs. Fenn": 2}), {})
    assert mapping == {"Mr. Fenn": "Mr. Fenn", "Mrs. Fenn": "Mrs. Fenn"}


def test_mrs_and_miss_with_the_same_surname_are_not_merged():
    _, cast = cast_of("“On my word!” said Mrs. Bennet.", "“I am going out,” said Miss Lydia Bennet.")
    assert set(cast) == {NARRATOR, "Mrs. Bennet", "Miss Lydia Bennet"}


def test_a_place_does_not_become_a_speaker_or_an_alias():
    text = [
        "Mr. Baker walked along Baker Street.",
        "“Thank you,” answered Mr. Baker.",
        "“Of course,” said Baker.",
        "“I'll be there,” said Baker.",
        "Baker Street said nothing.",
    ]
    assert find_names([Chapter(1, "One", text)]) == {"Baker", "Mr. Baker"}
    paragraphs, cast = cast_of(*text)
    assert [p.speaker for p in paragraphs[1:4]] == ["Mr. Baker"] * 3
    assert set(cast) == {NARRATOR, "Mr. Baker"}


def test_common_surnames_and_titled_names_survive_the_place_filter():
    text = [
        "“Come in,” said Mr. Wood.",
        "“Thank you,” said Anne Hill.",
        "“Welcome,” said Mr. Street.",
        "Baker Street said nothing.",
    ]
    names = {"Mr. Wood", "Anne Hill", "Mr. Street"}
    assert find_names([Chapter(1, "One", text)]) == names
    _, cast = cast_of(*text)
    assert set(cast) == {NARRATOR, *names}


def test_saint_abbreviation_in_a_name_is_preserved():
    paragraphs, cast = cast_of(
        "He attended the college of St. George’s.",
        "“Who is there?” said he.",
        "“It was a public slight,” said Lord St. Simon.",
    )
    assert [p.speaker for p in paragraphs[1:]] == [UNKNOWN, "Lord St. Simon"]
    assert set(cast) == {NARRATOR, UNKNOWN, "Lord St. Simon"}


def test_name_discovery_ignores_dialogue_and_non_names():
    text = ["“Having said thus much, I must go. Ann replied yesterday,” said Darcy.", "Having said that, he left."]
    assert find_names([Chapter(1, "One", text)]) == {"Darcy"}
    paragraphs, cast = cast_of(*text)
    assert paragraphs[0].speaker == "Darcy"
    assert set(cast) == {NARRATOR, "Darcy"}


def test_equal_core_alias_ignores_inferred_gender_of_bare_name():
    mapping = merge_aliases(Counter({"Wickham": 3, "Mr. Wickham": 2}), {"Wickham": "female"})
    assert mapping == {"Wickham": "Mr. Wickham", "Mr. Wickham": "Mr. Wickham"}


def test_gender_inference_keeps_titled_speakers_with_the_same_surname_separate():
    expected = {"Dr. Smith": "Dr. Smith", "Mr. Smith": "Mr. Smith"}
    for doctor_lines, mister_lines in ((3, 1), (1, 3)):
        names = Counter({"Dr. Smith": doctor_lines, "Mr. Smith": mister_lines})
        assert merge_aliases(names, {"Dr. Smith": "female"}) == expected


def test_ambiguous_bare_name_does_not_merge_incompatible_titles():
    names = Counter({"Bingley": 10, "Miss Bingley": 2, "Mr. Bingley": 1})
    assert merge_aliases(names, {"Bingley": "male"}) == {name: name for name in names}


def test_named_speaker_updates_pronoun_context_but_does_not_leak_between_chapters():
    chapters = [
        Chapter(1, "One", ["Mr. Baker sat down.", "“It's late,” said Mr. Wilson.", "“I must go,” said he."]),
        Chapter(2, "Two", ["“Good morning,” said he."]),
    ]
    book, _ = split_book(chapters)
    assert [p.speaker for p in book[0][1:]] == ["Mr. Wilson", "Mr. Wilson"]
    assert book[1][0].speaker == UNKNOWN


def test_alternating_turn_does_not_update_pronoun_context():
    paragraphs, _ = cast_of(
        "“Are we ready?” said Mr. Wilson.",
        "“Almost,” said Mr. Baker.",
        "“Take your time.”",
        "“Ready now,” said he.",
    )
    assert [p.speaker for p in paragraphs] == ["Mr. Wilson", "Mr. Baker", "Mr. Wilson", "Mr. Baker"]


def test_married_and_unmarried_women_of_one_family_stay_apart():
    spoken = Counter({"Miss Lydia Bennet": 3, "Mrs. Bennet": 2, "Miss Bennet": 1, "Lydia": 4})
    mapping = merge_aliases(spoken, {"Lydia": "female"})
    assert mapping == {"Miss Lydia Bennet": "Miss Lydia Bennet", "Lydia": "Miss Lydia Bennet",
                       "Mrs. Bennet": "Mrs. Bennet", "Miss Bennet": "Miss Bennet"}


def test_bare_surname_is_the_man_even_when_the_woman_is_named_more_often():
    paragraphs, cast = cast_of(
        "Madame Dupont sat by M. Dupont. Madame Dupont rose.",
        "“Go,” said Dupont.",
        "“No,” said Madame Dupont.",
    )
    assert [p.speaker for p in paragraphs[1:]] == ["Dupont", "Madame Dupont"]
    assert (cast["Dupont"]["gender"], cast["Madame Dupont"]["gender"]) == ("male", "female")


def test_french_particles_and_elisions_are_part_of_the_name():
    paragraphs, cast = cast_of(
        "“Halt!” said d’Artagnan.",
        "D’Artagnan said, “Again.”",
        "“Enter,” said M. de Tréville.",
        "“Now,” said Tréville.",
    )
    assert [p.speaker for p in paragraphs] == ["d’Artagnan", "d’Artagnan", "M. de Tréville", "M. de Tréville"]
    assert cast["d’Artagnan"]["name"] == "D’Artagnan"


def test_possessives_and_honorifics_are_not_speakers():
    paragraphs, _ = cast_of("“No,” said Majesty’s.", "“Yes,” said his Eminence.")
    assert [p.speaker for p in paragraphs] == [UNKNOWN, UNKNOWN]


def test_narration_shows_a_bare_surname_is_the_man_when_only_the_woman_is_titled():
    paragraphs, cast = cast_of(
        "“Good day,” said Dupont.",
        "“Sit down,” said Madame Dupont.",
        "Dupont lifted his hat.",
        "“With pleasure,” said he.",
    )
    assert [p.speaker for p in paragraphs if p.has_quote] == ["Dupont", "Madame Dupont", "Dupont"]
    assert (cast["Dupont"]["gender"], cast["Madame Dupont"]["gender"]) == ("male", "female")
