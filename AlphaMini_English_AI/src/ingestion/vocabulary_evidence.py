"""Structural evidence for a vocabulary cell — PHASE 28.

Why this module exists
----------------------
PHASE 28 repaired the *vocabulary table* of the Wordlist / Glossary
(the transcription, the gloss and the unit marker became attributes
of their headword instead of entries of their own).  That repair
exposed the two failures that were hidden behind it:

* **Real headwords were lost.**  A textbook prints its vocabulary in
  *word cards* — a numbered row ("1 | a red pen | 2") or a row of
  picture labels ("teddy bear | face | hands | foot").  The cell of a
  card sat next to a page number, so the row was not a "row of words"
  and the taxonomy gave up on it.

* **Non-vocabulary entered the word list.**  A map legend
  ("DANANG | HOIAN | HUE"), a phonics badge ("Aa | Bb"), the answer
  of a tick exercise ("True | False"), a fill-in-the-blank
  ("_iger") and a line the OCR cut in half ("ick | baanas") all sit
  on a visual row, so the row grouping alone cannot tell them from a
  vocabulary row.

What this module provides
-------------------------
:func:`row_evidence` reads the **row** a cell belongs to and derives
the evidence a rule needs:

* ``lower_words`` — how many cells of the row are lower-case words
  (the vocabulary signal);
* ``lower_phrases`` — how many cells of the row are lower-case
  phrases;
* ``numbered`` — how many cells of the row are bare numbers (the
  word-card signal);
* ``fragments`` — how many cells of the row are a *prefix* or a
  *suffix* of this cell (the OCR-cut signal);
* ``row_size`` — how many cells the row holds (this one included).

and the two decisions built on that evidence:

* :func:`is_non_vocabulary_row` — the row cannot be a vocabulary row,
  so the cell is not a headword;
* :func:`is_word_card` — the row **is** a word card, so the cell is a
  headword the taxonomy would otherwise drop.

Design rules (deliberate):

* **Evidence, not a word list.**  Every signal is a property of the
  *row* and of the *shape* of the label.  No rule here names a book,
  a page, a unit or a headword.
* **No charset heuristic on its own.**  "It is upper case" is not a
  reason to drop a cell — a place name is upper case too.  A shape is
  only evidence when the row agrees with it.
* **Pure function.**  No I/O, no state, no page numbers.
"""

from __future__ import annotations

__version__ = "1.1.0"

import re
from typing import Iterable, Sequence

#: A lower-case word of the language: the shape of a vocabulary label.
#:
#: Three letters is the shortest a real word of a textbook can be, so
#: a one- or two-letter lower-case token is a badge ("bl"), a part of
#: a compound ("do") or a fragment — never a headword on its own.
LOWER_WORD = re.compile(r"^[a-z]{3,}$")

#: A lower-case short phrase: two or three words.
LOWER_PHRASE = re.compile(r"^[a-z]+(?:[ '\u2019-][a-z]+){1,2}$")

#: A bare number — the ordinal of a word card ("1", "2", "3") or a
#: page number.
BARE_NUMBER = re.compile(r"^\d{1,3}[.)]?$")

#: A badge of the phonics track: the upper-case letter and its
#: lower-case twin ("Aa", "Bb").
TITLE_PAIR = re.compile(r"^[A-Z][a-z]$")

#: An English contraction ("It's") — a word that is printed as one
#: token but is two words.
CONTRACTION = re.compile(r"^[A-Za-z]+['\u2019][A-Za-z]+$")


def _strip(text: str) -> str:
    return (text or "").strip()


def is_lower_word(text: str) -> bool:
    """True for a lower-case word of at least three letters."""
    return bool(LOWER_WORD.match(_strip(text)))


def is_lower_phrase(text: str) -> bool:
    """True for a lower-case phrase of two or three words."""
    return bool(LOWER_PHRASE.match(_strip(text)))


def is_bare_number(text: str) -> bool:
    """True for a bare number ("1", "2.", "12")."""
    return bool(BARE_NUMBER.match(_strip(text)))


def is_title_pair(text: str) -> bool:
    """True for a two-letter badge ("Aa")."""
    return bool(TITLE_PAIR.match(_strip(text)))


def is_all_caps(text: str) -> bool:
    """True when every letter of the label is upper case."""
    letters = [c for c in _strip(text) if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def is_title_word(text: str) -> bool:
    """True for a single capitalised word ("True", "Bill", "Rck").

    A *phrase* in title case ("Phong Nha Cave", "Huong River") is a
    proper name that may well be a headword, so only a **single** word
    counts here.
    """
    label = _strip(text)
    if not label or not label[0].isupper() or label.isupper():
        return False
    return len(label.split()) == 1 and label.isalpha()


def is_ascii(text: str) -> bool:
    """True when the label is written in the Latin alphabet only."""
    return _strip(text).isascii()


def _is_cut_piece(shorter: str, longer: str) -> bool:
    """True when ``shorter`` is a prefix or a suffix of ``longer``."""
    if not shorter or not longer or len(shorter) >= len(longer):
        return False
    return longer.startswith(shorter) or longer.endswith(shorter)


def fragment_count(text: str, peer_texts: Iterable[str]) -> int:
    """How many cells of the row are a cut-off piece of ``text``.

    The OCR splits a printed word across two cells when the picture
    next to it breaks the line: "ick | baanas" is "ick" of "bananas"
    cut at the picture.  Such a cell is a fragment of its row-mate,
    not a word of its own.

    Only the **shorter** piece counts: the longer one ("blue" next to
    its cut-off "bl") is the word the OCR meant to read, so it keeps
    its place in the vocabulary.
    """
    label = _strip(text)
    if not label:
        return 0
    count = 0
    for peer in peer_texts:
        other = _strip(peer)
        if not other or other == label:
            continue
        if _is_cut_piece(label, other):
            count += 1
    return count


#: The smallest number of letters a cell of a **fill-in row** may have.
#:
#: The activity prints a *missing letter* exercise: the book shows
#: "m___se" and the student writes the letter that is missing.  A cell
#: of two letters ("ts" for "nuts") is indistinguishable from a real
#: headword of the corpus, so the rule needs a cell of at least three
#: letters before it may call the whole row a fill-in row.
FILL_IN_MIN_LETTERS = 3

#: A label that holds a contraction ("It's", "I'm").  A headword of a
#: primary word list is not a contracted form — the contracted form
#: belongs to the sentence that carries it.
RE_CONTRACTION = re.compile(r"^[A-Za-z]+['\u2019][A-Za-z]+$")

#: An activity that asks the student to **produce** the written form of
#: its words.
#:
#: "Write the letters." and "Look, trace and write." are the two
#: instructions of the *writing* activity of a primary textbook.  The
#: activity prints its words with a letter left out ("__ead", "p__ncil")
#: so the student can complete them, and the OCR reads the piece it can
#: still see ("ead", "ncil").
#:
#: The instruction is a *kind of activity*, not a word list: any book
#: that asks its student to write or to trace its words is caught, and
#: a book that only prints them is not.
RE_WRITING_ACTIVITY = re.compile(
    r"\b(write|writing|trace|tracing|copy|complete)\b", re.IGNORECASE
)

#: The smallest number of letters a **piece** of a word may have.
#:
#: Two letters ("ts" of "nuts") are indistinguishable from a real
#: headword of the corpus, so the rule needs a piece of at least three
#: letters before it may call the cell a piece.
MIN_FRAGMENT_LETTERS = 3


def is_writing_activity_fragment(
    text: str,
    activity_label: str,
    page_words: Iterable[str],
    page_cells: Iterable[str] = (),
) -> bool:
    """True when the cell is a **piece** of a word of a writing activity.

    The *write the missing letter* activity prints its words with a
    letter left out ("__ead", "p__ncil", "f__sh") and the OCR reads
    the piece it can still see ("ead", "ncil", "fsh").  The cell is
    then the word **without one letter** — a word the page prints.

    Four conditions hold together:

    * the activity asks the student to **write** or **trace** its
      words;
    * the cell is the word without exactly **one** letter (the letter
      may be missing at the front — "ick" of "nick" — or in the
      middle — "baanas" of "bananas");
    * the complete word is printed on the page, so the piece can be
      proved;
    * the cell is **not** itself printed complete on the page: a word
      the book prints ("red", next to "read") is a word, not a piece.

    Args:
        text: the label of the cell.
        activity_label: the instruction or heading the cell belongs to.
        page_words: every word the page prints (lower case).
        page_cells: every complete single-word label of the page.

    Returns:
        bool — True when the cell is a piece of a writing activity.
    """
    label = _strip(text)
    if len(label) < MIN_FRAGMENT_LETTERS or not label.isalpha():
        return False
    if not RE_WRITING_ACTIVITY.search(activity_label or ""):
        return False
    low = label.lower()
    complete = {
        c.strip().lower()
        for c in page_cells
        if c and " " not in c and c.strip().lower() != low
    }
    if low in {c.strip().lower() for c in page_cells if c}:
        # The page prints the cell **complete** — it is a word of its
        # own, not a piece of one ("red" next to "read").
        return False
    # The complete word may be printed as a cell of its own ("head" in
    # the word list of the activity) or inside a sentence ("Lucy, Lucy,
    # Lucy."), so both witnesses are read.
    for word in {*complete, *(w.lower() for w in page_words)}:
        if len(word) <= len(low):
            continue
        if _is_subsequence(low, word):
            return True
    return False


def _is_subsequence(short: str, long: str) -> bool:
    """True when every letter of ``short`` appears in ``long``, in order."""
    iterator = iter(long)
    return all(char in iterator for char in short)


def is_fill_in_row(text: str, peer_texts: Sequence[str], page_words: Iterable[str]) -> bool:
    """True when the cell sits in a **fill-in row**.

    The *fill in the missing letter* activity prints a row of cells in
    which every cell is either a blank marker ("m___se") or the tail
    of a word the page prints ("use" of "mouse").  The OCR reads such
    a row partially, so the cells that reach the mapper are fragments
    ("use", "ise") rather than headwords.

    A cell of the row is only accepted when **every** peer of the row
    is such a fragment: one fragment next to a real word is a real
    word (the picture label "turtle" next to "truck").

    Args:
        text: the label of the cell.
        peer_texts: the labels of the other cells of the visual row.
        page_words: every word the page prints (lowercase).

    Returns:
        bool — True when the row is a fill-in row.
    """
    if len(text) < FILL_IN_MIN_LETTERS:
        return False
    peers = [p for p in peer_texts if p and p.strip()]
    if not peers:
        return False
    words = {w.lower() for w in page_words}
    return all(_is_fill_cell(peer, words) for peer in peers)


def _is_fill_cell(text: str, page_words: set[str]) -> bool:
    """True when the label is a blank marker or the tail of a word."""
    stripped = text.strip()
    if not stripped:
        return False
    if "_" in stripped:
        return True
    low = stripped.lower()
    return any(
        len(word) > len(low) >= FILL_IN_MIN_LETTERS
        and word != low
        and word.endswith(low)
        for word in page_words
    )


def is_contraction(text: str) -> bool:
    """True when the label holds a contracted form ("It's", "I'm")."""
    return bool(RE_CONTRACTION.search(text or ""))


def row_evidence(text: str, peer_texts: Sequence[str]) -> dict:
    """Derive the structural evidence of a cell from its visual row.

    Args:
        text: the label of the cell.
        peer_texts: the labels of the other cells of the same visual
            row (the page number, the sentence next to it, the other
            columns of the table …).

    Returns:
        dict with the counters a rule may read:

        ``lower_words``
            cells of the row that are lower-case words;
        ``lower_phrases``
            cells of the row that are lower-case phrases;
        ``numbered``
            cells of the row that are bare numbers;
        ``fragments``
            cells of the row that are a cut-off piece of this label;
        ``row_size``
            how many cells the row holds (this one included).
    """
    peers = [_strip(p) for p in peer_texts]
    lower_words = sum(1 for p in peers if is_lower_word(p))
    lower_phrases = sum(1 for p in peers if is_lower_phrase(p))
    numbered = sum(1 for p in peers if is_bare_number(p))
    return {
        "lower_words": lower_words,
        "lower_phrases": lower_phrases,
        "numbered": numbered,
        "fragments": fragment_count(text, peers),
        "row_size": len(peers) + 1,
    }


def row_has_words(evidence: dict) -> bool:
    """True when the row prints at least one lower-case word."""
    return bool(
        evidence.get("lower_words", 0) or evidence.get("lower_phrases", 0)
    )


def is_word_card(text: str, evidence: dict) -> bool:
    """True when the cell is a headword of a **word card**.

    A word card is the printed entry of the vocabulary of an
    activity: the headword sits in a row that carries the ordinal of
    the card ("1 | a red pen | 2") or in a row of the other headwords
    of the card ("teddy bear | face | hands | foot").

    The two shapes are read from the row:

    * a **numbered** row — the ordinal of the card;
    * a row that prints other **words** — the other cells of the card.

    The label itself must be a lower-case phrase ("a red pen",
    "teddy bear"), because a word card prints a phrase, not a badge
    and not a sentence.
    """
    if not is_lower_phrase(text):
        return False
    if evidence.get("numbered", 0) >= 1:
        return True
    return evidence.get("lower_words", 0) >= 1


def is_non_vocabulary_row(text: str, peer_texts: Sequence[str]) -> str | None:
    """Return the reason why the cell cannot be a headword, or ``None``.

    The reasons are the shapes a vocabulary row cannot have:

    ``blank_marker``
        the label holds the blank of a fill-in-the-blank exercise
        ("_iger", "cl___cks") — the printed word is covered, so the
        text is not the headword;
    ``other_script``
        the label is written in another script than the English word
        list (a Vietnamese gloss printed as a cell of its own);
    ``ocr_fragment``
        the label is the cut-off piece of another cell of the same
        row ("bl" of "blue", "HUE" of "HUEA");
    ``uppercase_label``
        the label is written in upper case and the row prints no
        word — a place name of a map ("DANANG"), a legend, a
        placeholder ("RO");
    ``badge_label``
        the label is a two-letter badge of the phonics track ("Aa");
    ``title_word``
        the label is a single capitalised word and the row prints no
        word — the answer of a tick exercise ("True"), the name of a
        character ("Bill").

    The *row* decides, never the label alone: "DANANG" is a place
    name on a map and a headword in a vocabulary table, and the only
    difference is the row it sits in.  A lower-case word ("hat") is
    never dropped by these rules — it may be a picture label.
    """
    label = _strip(text)
    if not label:
        return None
    if "_" in label:
        return "blank_marker"
    if not is_ascii(label):
        return "other_script"

    evidence = row_evidence(label, peer_texts)
    if evidence["fragments"]:
        return "ocr_fragment"

    if row_has_words(evidence):
        # The row prints words — it is a vocabulary row.  The label is
        # judged on its own shape only from here on.
        if is_title_pair(label):
            return "badge_label"
        return None

    # The row prints no word at all.  A label that is *not* a word
    # shape cannot be a headword either: it is a legend, a badge or
    # an answer.
    if is_all_caps(label):
        return "uppercase_label"
    if is_title_pair(label):
        return "badge_label"
    if is_title_word(label):
        return "title_word"
    return None


__all__ = [
    "LOWER_WORD",
    "LOWER_PHRASE",
    "BARE_NUMBER",
    "TITLE_PAIR",
    "CONTRACTION",
    "FILL_IN_MIN_LETTERS",
    "is_lower_word",
    "is_lower_phrase",
    "is_bare_number",
    "is_title_pair",
    "is_all_caps",
    "is_title_word",
    "is_ascii",
    "fragment_count",
    "row_evidence",
    "row_has_words",
    "is_word_card",
    "is_fill_in_row",
    "is_contraction",
    "is_non_vocabulary_row",
]
