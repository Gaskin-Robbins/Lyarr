"""Offline character identification and dialogue attribution.

`split_book` cuts paragraphs into narration and quoted spans and guesses a speaker for every quoted paragraph.
The guesses are plain strings so another attributor (Ollama) can overwrite them before `summarize` merges
aliases and ranks characters by how much they speak.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .book import Chapter

NARRATOR = "narrator"
UNKNOWN = "unknown"

_VERBS = (
    "said|says|asked|asks|replied|replies|answered|answers|whispered|whispers|shouted|shouts|cried|cries|"
    "murmured|muttered|called|calls|added|adds|continued|agreed|snapped|yelled|exclaimed|insisted|demanded|"
    "explained|admitted|warned|protested|sighed|laughed|breathed|growled|hissed|remarked|observed|suggested|"
    "repeated|declared|announced|offered|began|returned|interrupted|countered|conceded|urged|begged|pleaded|"
    "promised|wondered|told|grumbled|grinned|smiled|nodded|shrugged|roared|stammered|objected|corrected|"
    "mused|quipped|retorted|responded|ordered|went on"
)
_VERB = rf"(?:{_VERBS})\b"
_TITLES = (
    r"(?:(?:Mr|Mrs|Ms|Dr|Mme|Mlle)\.?|M\.|Miss|Doctor|Captain|Professor|Sir|Lady|Lord|Aunt|Uncle|Grandma|Grandpa|"
    r"Inspector|Sergeant|King|Queen|Prince|Princess|Colonel|Major|Reverend|Father|Mother|Sister|Brother|Madame|"
    r"Mademoiselle|Monsieur|Monseigneur|Comte|Comtesse|Count|Countess|Duke|Duchess|Cardinal)"
)
_PARTICLES = {"de", "la", "von", "van"}
_SAINT = "St."
_WORD = rf"(?:{re.escape(_SAINT)}|(?:[Dd]['’])?[A-ZÀ-Þ][a-zß-ÿ]+(?:['’\-][A-Za-zß-ÿ]+)*)"
_PROPER = rf"(?:{_TITLES}\s+(?:(?:de|von|van)\s+(?:la\s+)?)?)?{_WORD}(?:\s+{_WORD}){{0,2}}"
_ROLES = (
    "man|woman|boy|girl|captain|doctor|professor|mother|father|sister|brother|aunt|uncle|grandmother|"
    "grandfather|stranger|guard|soldier|driver|king|queen|child|clerk|officer|keeper|innkeeper|librarian|cardinal"
)
_ROLE = rf"(?:[Tt]he|[Hh]er|[Hh]is|[Mm]y|[Aa]n?)\s+(?:(?:old|young|little|tall)\s+)?(?:{_ROLES})\b"
_NAME = rf"(?:{_ROLE}|{_PROPER})"
_NOT_NAMES = {
    "he", "she", "they", "i", "it", "we", "you", "the", "a", "an", "and", "but", "then", "when", "what", "where",
    "why", "how", "that", "this", "there", "here", "yes", "no", "not", "so", "if", "oh", "well", "now", "god",
    "nothing", "everyone", "someone", "nobody", "somebody", "one", "his", "her", "my", "their", "our", "your",
    "as", "at", "in", "on", "for", "with", "after", "before", "still", "just", "only", "even", "perhaps", "once",
    "again", "finally", "suddenly", "something", "anything", "each", "both", "all", "who", "which", "chapter",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march",
    "april", "may", "june", "july", "august", "september", "october", "november", "december",
    "having", "being", "doing", "going", "coming", "seeing", "knowing", "thinking", "looking", "feeling", "ladyship",
    "lordship", "majesty", "highness", "excellency", "madam", "sir", "however", "moreover", "therefore", "meanwhile",
    "indeed", "already", "always", "never", "though", "although", "because", "since", "while", "until", "unless",
    "without", "within", "through", "between", "among", "against", "upon", "into", "over", "under", "above", "below",
    "behind", "during", "except", "despite", "dear", "poor", "good", "great", "these", "those", "many", "eminence",
}
_PLACE_WORDS = {
    "street", "road", "square", "avenue", "terrace", "gardens", "hotel", "inn", "station", "college", "school", "club",
    "office", "room", "county", "shire", "island", "harbour", "harbor",
}
_FEMALE_TITLES = {
    "mrs", "ms", "miss", "lady", "aunt", "grandma", "queen", "princess", "mother", "sister", "madame", "mademoiselle",
    "mme", "mlle", "comtesse", "countess", "duchess",
}
_MALE_TITLES = {
    "mr", "sir", "lord", "uncle", "grandpa", "king", "prince", "father", "brother", "m", "monsieur", "monseigneur",
    "comte", "count", "duke", "cardinal", "colonel",
}
_MARRIED = {"mrs", "madame", "mme"}
_UNMARRIED = {"miss", "mademoiselle", "mlle"}
_FEMALE_ROLES = {"woman", "girl", "mother", "sister", "aunt", "grandmother", "queen"}
_MALE_ROLES = {"man", "boy", "father", "brother", "uncle", "grandfather", "king", "cardinal"}

# The tag directly after a quote ("...," said Ann / Ann said / she said).
_AFTER = re.compile(
    rf"^[\s,;:—–-]*(?:(?:{_VERB})\s+(?P<post>{_NAME}|I\b|he\b|she\b)|"
    rf"(?P<pre>{_NAME}|I|[Hh]e|[Ss]he)\s+(?:\w+ly\s+)?{_VERB})"
)
# The tag leading into a quote (Ann said, "...").
_BEFORE = re.compile(rf"(?P<name>{_NAME}|\bI|\b[Hh]e|\b[Ss]he)\s+(?:\w+ly\s+)?{_VERB}[^.!?]{{0,60}}[,:—]\s*$")
_TAGGED = re.compile(rf"(?:\b(?P<a>{_NAME})\s+(?:\w+ly\s+)?{_VERB}|\b{_VERB}\s+(?P<b>{_NAME}))")
_WRITTEN_INTRO = re.compile(r"\b(?:read|wrote|written) as follows\b", re.IGNORECASE)
_LIST_TAIL = re.compile(rf"(?:,\s+{_PROPER})*,\s+(?:and|or)\b")


@dataclass
class Paragraph:
    spans: list[tuple[bool, str]]  # (is_quote, text)
    speaker: str = UNKNOWN

    @property
    def has_quote(self) -> bool:
        return any(quote for quote, _ in self.spans)

    @property
    def narration(self) -> str:
        return " ".join(text for quote, text in self.spans if not quote)


def quote_style(chapters: list[Chapter]) -> str:
    text = " ".join(p for chapter in chapters for p in chapter.paragraphs)
    double = text.count("“") + text.count('"')
    return "single" if text.count("‘") > double else "double"


def split_quotes(paragraph: str, style: str) -> tuple[list[tuple[bool, str]], bool]:
    """Return (spans, open_at_end). Quote marks stay with their quoted span."""
    if style == "single":
        pattern = r"‘.*?(?:(?<=[.,!?;:—–…-])’(?![A-Za-z])|$)"
    else:
        pattern = r'“[^”]*(?:”|$)|"[^"]*(?:"|$)'
    spans: list[tuple[bool, str]] = []
    position = 0
    open_at_end = False
    for match in re.finditer(pattern, paragraph):
        quote = match[0]
        inner = quote.strip("\"“”‘’").strip()
        scare = (
            match.start() > 0 and len(inner.split()) <= 4 and not re.search(r"[.,!?…—–-]$", inner)
            and not paragraph[:match.start()].rstrip().endswith((",", ":"))
        )
        if scare:
            continue
        spans.append((False, paragraph[position:match.start()]))
        spans.append((True, quote))
        position = match.end()
        open_at_end = match.end() == len(paragraph) and (len(quote) == 1 or quote[-1] not in '"”’')
    spans.append((False, paragraph[position:]))
    return [(quote, text.strip()) for quote, text in spans if text.strip()], open_at_end


def _clean_name(name: str) -> str:
    name = re.sub(r"\bD(?=['’][A-Z])", "d", " ".join(name.split()))
    if re.fullmatch(_ROLE, name):
        return "the " + name.split(None, 1)[1]
    words = name.split()
    while words and words[0].lower().rstrip(".") in _NOT_NAMES and not re.fullmatch(_TITLES, words[0]):
        words.pop(0)
    while words and words[-1].lower() in _NOT_NAMES:
        words.pop()
    if not words or words[-1].endswith(("’s", "'s")):
        return ""
    cleaned = " ".join(words)
    if words[-1].lower().rstrip(".") in _PLACE_WORDS and not _title(cleaned):
        return ""
    return "" if cleaned == _SAINT or re.fullmatch(_TITLES, cleaned) else cleaned


def find_names(chapters: list[Chapter]) -> set[str]:
    """Names seen next to a speech verb in narration, plus their longer forms."""
    names = _tagged_names(chapters, quote_style(chapters))
    return names | _full_forms(chapters, names)


def _tagged_names(chapters: list[Chapter], style: str) -> set[str]:
    names = set()
    for chapter in chapters:
        for paragraph in chapter.paragraphs:
            spans, _ = split_quotes(paragraph, style)
            for quote, narration in spans:
                if quote:
                    continue
                for match in _TAGGED.finditer(narration):
                    if name := _clean_name(match["a"] or match["b"]):
                        names.add(name)
    return names


def _full_forms(chapters: list[Chapter], names: set[str]) -> set[str]:
    """Longer forms of tagged names, such as "Captain Elias Quill" for "Elias"."""
    found = set()
    for chapter in chapters:
        for paragraph in chapter.paragraphs:
            for match in re.finditer(_PROPER, paragraph):
                name = _clean_name(match[0])
                words = [w for w in name.split() if not re.fullmatch(_TITLES, w)]
                titled = len(words) < len(name.split())
                words = [w for w in words if w not in _PARTICLES]
                if len(words) > 1 and set(words) & names and (titled or words[0] in names):
                    found.add(name)
    return found


def _form(name: str) -> str:
    """Regex for a name, matching "D’Artagnan" at the start of a sentence as "d’Artagnan"."""
    return re.sub(r"\bd(?=['’])", "[Dd]", re.escape(name))


def _titled_genders(chapters: list[Chapter]) -> dict[str, Counter]:
    """How often each word of a name follows a gendered title, as in "Mr. Wickham"."""
    found: dict[str, Counter] = defaultdict(Counter)
    for chapter in chapters:
        for paragraph in chapter.paragraphs:
            for match in re.finditer(rf"(?<!\w){_PROPER}", paragraph):
                words = _clean_name(match[0]).split()
                if not words or not (gender := _title_gender(words[0])):
                    continue
                for word in words[1:]:
                    found[word][gender] += 1
    return found


def _name_pattern(names: set[str]) -> re.Pattern | None:
    forms = set(names)
    for name in names:
        if not name.startswith("the "):
            forms.update(w for w in name.split() if w != _SAINT and not re.fullmatch(_TITLES, w)
                         and w.lower() not in _NOT_NAMES | _PARTICLES)
    if not forms:
        return None
    body = "|".join(_form(f) for f in sorted(forms, key=len, reverse=True))
    return re.compile(rf"(?<![\w])(?:{body})(?![\w])", re.IGNORECASE if any(f.startswith("the ") for f in forms) else 0)


class _Attributor:
    def __init__(self, names: set[str], titled: dict[str, Counter], tagged_names: set[str]):
        self.names = names
        self.titled = titled
        self.pattern = _name_pattern(names)
        self.address_pattern = _name_pattern(tagged_names)
        self.tagged_names = tagged_names
        self.genders: dict[str, Counter] = defaultdict(Counter)
        self.recent: list[str] = []
        self.last_mentioned: dict[str, str] = {}

    def gender(self, name: str) -> str:
        words = name.lower().replace(".", "").split()
        if set(words) & (_FEMALE_TITLES | (_FEMALE_ROLES if words[0] == "the" else set())):
            return "female"
        if set(words) & (_MALE_TITLES | (_MALE_ROLES if words[0] == "the" else set())):
            return "male"
        votes = self.genders[name]
        # A bare surname usually means the man, so "Mrs." outnumbering "Mr." does not make it female.
        if len(words) == 1 and (counts := self.titled.get(name)):
            return "male" if counts["male"] * 10 >= counts["female"] or votes["male"] > votes["female"] else "female"
        if votes["female"] == votes["male"]:
            return ""
        return "female" if votes["female"] > votes["male"] else "male"

    def mentions(self, text: str) -> list[str]:
        return [name for _, name in self._mentions(text, self.pattern, self.names)]

    def _mentions(self, text: str, pattern: re.Pattern | None, names: set[str]):
        if not pattern:
            return
        for match in pattern.finditer(text):
            value = match[0]
            exact = next((n for n in names if n.lower() == value.lower()), None)
            containing = [n for n in names if value in n.split()]
            if exact:
                yield match, exact
            elif len(containing) == 1:
                yield match, containing[0]

    def addressees(self, spans) -> set[str]:
        addressed = set()
        for quote, text in spans:
            if not quote:
                continue
            text = text.strip("\"“”‘’").strip()
            for match, name in self._mentions(text, self.address_pattern, self.tagged_names):
                before, after = text[:match.start()].rstrip(), text[match.end():].lstrip()
                if (
                    (before.endswith(",") and (not after or after[0] in ",.!?") and not _LIST_TAIL.match(after))
                    or (before.lower() in ("", "dear", "my dear") and after.startswith(","))
                    or (not before and after in ("!", "?"))
                ):
                    addressed.add(name)
        return addressed

    def observe(self, narration: str) -> None:
        mentioned = self.mentions(narration)
        if len(set(mentioned)) != 1:
            return
        name = mentioned[0]
        female = len(re.findall(r"\b(?:she|her|hers|herself)\b", narration, re.IGNORECASE))
        male = len(re.findall(r"\b(?:he|him|his|himself)\b", narration, re.IGNORECASE))
        if female and not male:
            self.genders[name]["female"] += 1
        elif male and not female:
            self.genders[name]["male"] += 1
        if gender := self.gender(name):
            self.last_mentioned[gender] = name

    def resolve(self, value: str) -> str:
        lowered = value.lower()
        if value == "I":
            return NARRATOR
        if lowered in ("he", "she"):
            gender = "female" if lowered == "she" else "male"
            candidates = [n for n in reversed(self.recent) if self.gender(n) == gender]
            return self.last_mentioned.get(gender) or (candidates[0] if candidates else "")
        return _clean_name(value)

    def tags(self, spans):
        for index, (quote, _) in enumerate(spans):
            if not quote:
                continue
            after = spans[index + 1][1] if index + 1 < len(spans) and not spans[index + 1][0] else ""
            before = spans[index - 1][1] if index and not spans[index - 1][0] else ""
            if match := _AFTER.match(after):
                yield match["post"] or match["pre"]
            if match := _BEFORE.search(before):
                yield match["name"]

    def conflicts_with_tags(self, candidate: str, tags: Iterable[str]) -> bool:
        other_pronoun = {"male": "she", "female": "he"}.get(self.gender(candidate))
        return other_pronoun is not None and any(tag.lower() == other_pronoun for tag in tags)

    def action_beat(self, spans) -> str:
        """A paragraph such as: Ann set down the cup. "No." """
        narration = " ".join(text for quote, text in spans if not quote)
        if not narration:
            return ""
        first = re.split(r"(?<=[.!?])(?<!\bM\.)(?<!Mr\.)(?<!Mrs\.)\s+", narration)[0]
        if match := re.match(r"(He|She)\b", first):
            return self.resolve(match[1])
        if re.match(r"I\b", first):
            return NARRATOR
        leading = self.mentions(" ".join(first.split()[:3]))
        everyone = set(self.mentions(narration))
        return leading[0] if leading and len(everyone) == 1 else ""

    def alternate(self, spans) -> str:
        if len(self.recent) < 2:
            return ""
        addressed = set()
        for quote, text in spans:
            if quote:
                addressed.update(self.mentions(text))
        last = self.recent[-1]
        other = next((n for n in reversed(self.recent) if n != last), "")
        return "" if other in addressed else other

    def look_back(self, dialogue: list[list[Paragraph]]) -> None:
        speakers = {turn[0].speaker for turn in dialogue} - {UNKNOWN}
        if len(speakers) != 2:
            return
        following = other = ""
        for turn in reversed(dialogue):
            speaker = turn[0].speaker
            if (
                speaker == UNKNOWN and other
                and not self.conflicts_with_tags(other, self.tags(turn[0].spans))
                and not any(other in self.mentions(text) for p in turn for quote, text in p.spans if quote)
            ):
                speaker = other
                for paragraph in turn:
                    paragraph.speaker = speaker
            if speaker != UNKNOWN and speaker != following:
                following, other = speaker, following


def split_book(chapters: list[Chapter]) -> tuple[list[list[Paragraph]], dict[str, str]]:
    """Return paragraphs per chapter with a speaker guess, and the guessed gender of each name."""
    style = quote_style(chapters)
    tagged = _tagged_names(chapters, style)
    attributor = _Attributor(tagged | _full_forms(chapters, tagged), _titled_genders(chapters), tagged)
    book = []
    for chapter in chapters:
        paragraphs = []
        dialogue: list[list[Paragraph]] = []
        turn: list[Paragraph] = []
        continuing = expected = ""
        written = False
        quiet = 0
        attributor.recent = []
        attributor.last_mentioned = {}
        for text in chapter.paragraphs:
            spans, open_at_end = split_quotes(text, style)
            if not continuing:
                attributor.observe(" ".join(t for quote, t in spans if not quote))
            paragraph = Paragraph(spans)
            if paragraph.has_quote:
                tags = list(attributor.tags(spans)) if not continuing else []
                speaker = continuing or next((name for tag in tags if (name := attributor.resolve(tag))), "")
                speaker = speaker or attributor.action_beat(spans)
                preceding = paragraphs[-1] if paragraphs and not paragraphs[-1].has_quote else None
                if not continuing:
                    written = bool(preceding and _WRITTEN_INTRO.search(preceding.narration))
                if written and not continuing:
                    attributor.look_back(dialogue)
                    dialogue = []
                    attributor.recent = []
                    expected = ""
                if not speaker and preceding and not written:
                    beat = attributor.action_beat(preceding.spans)
                    if beat and not attributor.conflicts_with_tags(beat, tags):
                        speaker = beat
                if speaker and speaker not in (UNKNOWN, NARRATOR) and (gender := attributor.gender(speaker)):
                    attributor.last_mentioned[gender] = speaker
                addressed = attributor.addressees(spans) if not written else set()
                if not speaker and expected and expected not in addressed and not attributor.conflicts_with_tags(
                    expected, tags
                ):
                    speaker = expected
                speaker = speaker or attributor.alternate(spans) or UNKNOWN
                paragraph.speaker = speaker
                addressed.discard(speaker)
                expected = addressed.pop() if len(addressed) == 1 else ""
                if speaker != UNKNOWN and (not attributor.recent or attributor.recent[-1] != speaker):
                    attributor.recent.append(speaker)
                if not continuing:
                    turn = []
                    if not written:
                        dialogue.append(turn)
                turn.append(paragraph)
                continuing = speaker if open_at_end else ""
                quiet = 0
            else:
                continuing = ""
                quiet += 1
                if quiet > 2:
                    attributor.recent = []
                    expected = ""
                    attributor.look_back(dialogue)
                    dialogue = []
            paragraphs.append(paragraph)
        attributor.look_back(dialogue)
        book.append(paragraphs)
    return book, {name: attributor.gender(name) for name in attributor.names}


def is_first_person(book: list[list[Paragraph]]) -> bool:
    narration = " ".join(p.narration for chapter in book for p in chapter)
    words = len(narration.split())
    return words > 50 and len(re.findall(r"\b(?:I|my|me)\b", narration)) / words > 0.015


def _title(name: str) -> str:
    first = name.split()[0]
    return first.lower().rstrip(".") if re.fullmatch(_TITLES, first) else ""


def _title_gender(name: str) -> str:
    title = _title(name)
    return "female" if title in _FEMALE_TITLES else "male" if title in _MALE_TITLES else ""


def _core(name: str) -> frozenset[str]:
    if name.lower().startswith("the "):
        return frozenset([name.lower()])
    words = [w for w in name.split() if not re.fullmatch(_TITLES, w) and w not in _PARTICLES] or name.split()
    return frozenset(w.lower() for w in words)


def _different_people(name: str, other: str, genders: dict[str, str]) -> bool:
    title, other_title = _title(name), _title(other)
    bare = len(_core(name)) == 1
    if {title, other_title} & _MARRIED and {title, other_title} & _UNMARRIED:
        return True
    # A bare surname used for a man is the husband, not the "Madame" or "Mrs." who shares it.
    if not title and bare and other_title in _MARRIED and genders.get(name) == "male":
        return True
    # "Miss Bennet" is the eldest daughter, not "Miss Lydia Bennet".
    return title in _UNMARRIED and bare and len(_core(other)) > 1 and other.split()[-1].lower() in _core(name)


def merge_aliases(names: Counter, genders: dict[str, str]) -> dict[str, str]:
    """Map every spoken-of name to one canonical name, leaving ambiguous short forms alone."""
    ordered = sorted(names, key=lambda n: (-len(_core(n)), not _title(n), -names[n], -len(n)))
    canonical: list[str] = []
    mapping = {}
    for name in ordered:
        core = _core(name)
        title = _title(name)
        gender = _title_gender(name)
        matches = []
        for other in canonical:
            other_core = _core(other)
            if not core <= other_core or _different_people(name, other, genders):
                continue
            other_title = _title(other)
            other_gender = _title_gender(other)
            if not other_gender and (other_title or core != other_core):
                other_gender = genders.get(other, "")
            if other_gender:
                name_gender = gender or (genders.get(name, "") if title and other_title else "")
                if name_gender and name_gender != other_gender:
                    continue
            elif gender and core != other_core:
                continue
            matches.append(other)
        if len(matches) == 1:
            mapping[name] = matches[0]
        else:
            canonical.append(name)
            mapping[name] = name
    return mapping


def summarize(book: list[list[Paragraph]], genders: dict[str, str]) -> list[dict]:
    """Merge aliases in place and return the cast ordered by prominence (words voiced)."""
    spoken = Counter(p.speaker for chapter in book for p in chapter
                     if p.has_quote and p.speaker not in (NARRATOR, UNKNOWN))
    mapping = merge_aliases(spoken, genders)
    words: Counter = Counter()
    lines: Counter = Counter()
    samples: dict[str, list[str]] = defaultdict(list)
    for chapter in book:
        for paragraph in chapter:
            paragraph.speaker = mapping.get(paragraph.speaker, paragraph.speaker)
            for quote, text in paragraph.spans:
                speaker = paragraph.speaker if quote else NARRATOR
                words[speaker] += len(text.split())
                lines[speaker] += 1
                if len(samples[speaker]) < 3 and len(text.split()) >= 3:
                    samples[speaker].append(text[:220])
    everything = " ".join(text for chapter in book for p in chapter for _, text in p.spans)
    total = sum(words.values()) or 1
    first_person = is_first_person(book)

    cast = []
    for speaker in words:
        aliases = sorted(a for a, target in mapping.items() if target == speaker and a != speaker)
        mentions = 0
        if speaker not in (NARRATOR, UNKNOWN):
            forms = {speaker, *aliases, *(w for w in speaker.split() if w != _SAINT and w.lower() in _core(speaker))}
            pattern = "|".join(map(_form, sorted(forms, key=len, reverse=True)))
            mentions = len(re.findall(rf"(?<!\w)(?:{pattern})(?!\w)", everything))
        display = {NARRATOR: "Narrator", UNKNOWN: "Unattributed lines"}.get(speaker, speaker[0].upper() + speaker[1:])
        gender = "" if speaker in (NARRATOR, UNKNOWN) else (
            genders.get(speaker) or next((genders[a] for a in aliases if genders.get(a)), ""))
        cast.append({
            "id": speaker, "name": display, "gender": gender, "aliases": aliases, "words": words[speaker],
            "lines": lines[speaker], "mentions": mentions, "share": round(100 * words[speaker] / total, 1),
            "samples": samples[speaker], "first_person": speaker == NARRATOR and first_person,
        })
    cast.sort(key=lambda c: (c["id"] == UNKNOWN, -c["words"], -c["mentions"], c["name"]))
    return cast
