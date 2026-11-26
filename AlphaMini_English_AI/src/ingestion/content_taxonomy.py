"""Content-region taxonomy for Stage 1 — classify blocks into learning regions.

Why this module exists
---------------------
The Dataset JSON used to flatten every block to ``{block_id, type, text,
source_page}``.  Downstream consumers (heading detector, entity extractor,
KB pipeline) need ``normalized_text`` / ``layout`` / ``page_number`` to work,
and the dataset must also distinguish *what kind of learning material* a
block holds: a full sentence, a vocabulary item, a dialogue line, an
instruction, etc.  Without that distinction the KB ends up with zero
entities and a human cannot tell a sentence apart from a word list.

This module provides:

1. :data:`CONTENT_TYPES` — the canonical taxonomy (mirrors the ontology
   vocabulary in ``ontology/education.ttl``).
2. :func:`classify_block` — classify a single block using *evidence*:
   text shape (sentence vs word list), neighbour context, heading scope,
   and layout position.  When the evidence is not conclusive the block is
   returned as ``needs_review`` rather than guessed.
3. :func:`assign_regions` — classify a whole page and attach the
   hierarchical parent (section/unit/lesson/activity) each block belongs to.

Design rules (deliberate, to satisfy the Stage 1 contract):

* Never invent content.  Classification only *labels* what is already in
  the source text; it never rewrites it.
* Never hard-code a page number, unit title or file name.  Everything is
  derived from block text + layout + neighbour context.
* Ambiguity is expressed as ``needs_review`` with a machine-readable
  reason, never silently dropped.
* Deterministic: the same input always yields the same output.
"""

from __future__ import annotations

__version__ = "1.3.0"

import re
from typing import Iterable

from .layout_regions import group_blocks_by_row
from .table_geometry import (
    block_height,
    median_text_height,
    vocabulary_table_layout,
)
from .vocabulary_evidence import (
    RE_WRITING_ACTIVITY as _WRITING_ACTIVITY,
    is_contraction,
    is_fill_in_row,
    is_non_vocabulary_row,
    is_word_card,
    is_writing_activity_fragment,
    row_evidence,
)
from .vocabulary_gate import ACCEPT as _GATE_ACCEPT
from .vocabulary_gate import AMBIGUOUS as _GATE_AMBIGUOUS
from .vocabulary_gate import REJECT as _GATE_REJECT
from .vocabulary_gate import evaluate_exercise_label
from .vocabulary_gate import evaluate_headword
from .vocabulary_gate import evaluate_printed_pair
from .vocabulary_gate import has_item_marker

# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------

#: Canonical content types.  ``vocabulary`` / ``phrase`` / ``example_sentence``
#: / ``sentence_pattern`` / ``dialogue`` / ``phonics`` / ``pronunciation`` /
#: ``chant`` / ``grammar`` / ``exercise`` / ``instruction`` / ``other`` /
#: ``needs_review``.
CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "vocabulary",
        "phrase",
        "sentence_pattern",
        "example_sentence",
        "dialogue",
        "phonics",
        "pronunciation",
        "chant",
        "grammar",
        "exercise",
        "instruction",
        "heading",
        "other",
        "needs_review",
    }
)

#: Content types that describe a *structure* rather than learning material.
STRUCTURE_TYPES: frozenset[str] = frozenset({"heading"})

#: Content types that carry a single learnable token (word/phrase).
TOKEN_TYPES: frozenset[str] = frozenset({"vocabulary", "phrase", "phonics"})

#: Content types that carry a complete utterance.
UTTERANCE_TYPES: frozenset[str] = frozenset(
    {"sentence_pattern", "example_sentence", "dialogue", "chant"}
)


# ---------------------------------------------------------------------------
# Text-shape helpers
# ---------------------------------------------------------------------------

# A sentence-ish token: starts with a letter/quote/digit and contains a word.
# Digits are part of a token so that "74 Review 2" counts as three tokens
# instead of one, and "1." / "2.1" are recognised as exercise markers.
_WORD_TOKEN = re.compile(r"[A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9'’-]*")

# Terminal punctuation that closes an utterance.
_SENTENCE_END = (".", "!", "?", "...", "…")

# Dialogue marker: "A:", "B:", "Teacher:", "Minh:", "Linh:" ...
_DIALOGUE_SPEAKER = re.compile(
    r"^\s*([A-Z][A-Za-zÀ-ỹ]{0,20}|[A-Z]{1,3})\s*:\s*(.*)$",
    re.DOTALL,
)

# Numbered / lettered exercise item: "1.", "2)", "a.", "b)"
_ITEM_PREFIX = re.compile(r"^\s*(\d{1,2}|[a-z])\s*([.)])\s+")

# Vocabulary entry with a translation: "school bag (cặp sách)"
_VOCAB_WITH_GLOSS = re.compile(r"^([A-Za-z][A-Za-z\s'’-]{1,40}?)\s*\(([^)]+)\)\s*$")

# "What do you do at break time?" -> a sentence pattern slot.
_SLOT_SENTENCE = re.compile(
    r"\b(what|where|when|who|why|how|whose|which)\b.*\?", re.IGNORECASE
)

# Phonics pattern: "a /æ/", "b /b/", "Aa /æ/"
_PHONICS = re.compile(r"^\s*([A-Za-z]{1,2})\s*/[^/]+/\s*$")

# Pronunciation / stress marker: "stress", "syllable", "/ˈ/"
_PRONUNCIATION = re.compile(r"\b(stress|syllable|pronounc\w+|intonation)\b", re.IGNORECASE)

# Grammar markers.
_GRAMMAR = re.compile(
    r"\b(grammar|is\s+are|am\s+are|was\s+were|do\s+does|did|"
    r"plural|singular|present tense|past tense|future tense|"
    r"this\s+that|these\s+those|there\s+is|there\s+are|preposition)\b",
    re.IGNORECASE,
)

# Chant markers: repeated short lines, "chorus", "repeat after me".
_CHANT = re.compile(r"\b(chant|chorus|repeat after me|sing along)\b", re.IGNORECASE)

# Instruction markers: imperative task directions.
_INSTRUCTION = re.compile(
    r"^\s*(look|listen|read|write|draw|colour|color|circle|match|tick|"
    r"trace|point|say|repeat|ask|answer|complete|check|number|"
    r"choose|fill|put|order|act|do|find|use|open|close|"
    r"let'?s)\b",
    re.IGNORECASE,
)

#: A single lowercase/uppercase letter used as a choice label ("a", "b",
#: "C", "d").  When several such labels share one visual row they are
#: option markers, not vocabulary.
_CHOICE_LABEL = re.compile(r"^\s*[a-zA-Z]\s*[.)]?\s*$")

#: A bare number used as an exercise marker ("1", "2.", "3").
_NUMBERED_MARKER = re.compile(r"^\s*\d{1,2}\s*[.)]?\s*$")

#: A list of two or more **names** joined by "and" ("Phil and Sue").
#:
#: The book prints the cast of its dialogue under the instruction that
#: introduces it.  The list is the cast, not a headword of the unit, so
#: it must not enter the word list.  A *place* name ("Huong River") has
#: no "and" and stays a candidate.
_NAME_LIST = re.compile(r"^[A-Z][a-z]+(?:\s+and\s+[A-Z][a-z]+)+$")

#: A single capitalised word whose row-mates are all **lower-case
#: words** ("lake | leaf | Lucy").
#:
#: The word list of a unit is printed in lower case; a capitalised word
#: among them is the name of a character ("Lucy"), not a headword.  A
#: headword of the Glossary keeps its place — the Glossary is the
#: authority, and it is read before this rule.
_NAME_AMONG_LOWER_WORDS = re.compile(r"^[A-Z][a-z]+$")

#: A comma-separated list one of whose parts holds a contracted form
#: ("Hi, I'm").
#:
#: The greeting is printed as two parts, and the second one is two words
#: written as one token.  A word list of the unit prints words.
_WORD_LIST_WITH_CONTRACTION = re.compile(
    r"^[^,]+,[^,]*[A-Za-z]['\u2019][A-Za-z]+[^,]*$"
)

#: A compound exercise marker produced by OCR merging two cells
#: ("2." + "1" -> "2.1").
_COMPOUND_MARKER = re.compile(r"^\s*\d{1,2}\s*[.)]\s*\d{1,2}\s*$")


def _is_absorbed_number(heading_label: str | None, text: str) -> bool:
    """True when ``text`` is the number a heading already absorbed.

    OCR frequently prints a unit marker and its number on two lines::

        UNIT
        10
        Break time activities

    The heading detector joins the first two into ``UNIT 10``, so the
    third line — the unit *title* — follows a heading whose own number
    sits on a separate line.  Without this check the number line ends
    the "title directly below a heading" context and the title is
    classified as a vocabulary cell.
    """
    if not heading_label or not text:
        return False
    stripped = text.strip()
    if not re.fullmatch(r"\d{1,2}", stripped):
        return False
    return heading_label.strip().endswith(stripped)

#: A word that starts a sentence-like fragment ("I have two", "My pen
#: and pencil").  Such a fragment is never a vocabulary cell even when it
#: sits next to its peers on the same visual row.
_SENTENCE_START = re.compile(
    r"^\s*(i|we|you|he|she|it|they|this|that|these|those|my|your|his|her|our|"
    r"their|there|here|what|where|when|who|why|how|do|does|did|is|are|am|was|"
    r"were|can|could|will|would|should|let'?s|please)\b",
    re.IGNORECASE,
)

#: Footer / running-head noise that is *not* learning material.
_FOOTER_PAGE_NUM = re.compile(r"^\s*\d{1,3}\s*$")
_FOOTER_RUNNING = re.compile(r"\b(unit\s+\d+|lesson\s+\d+|review\s*\d*)\b", re.IGNORECASE)

#: A **picture label** — the word a textbook prints under an
#: illustration ("cat", "hand", "horse", "window").
#:
#: The label is printed in lower case, made of letters only and at
#: least three of them long.  A place name on a map ("DANANG") and a
#: banner fragment ("Unit") are not lower case; an option marker ("a",
#: "b") is too short; the blank of a fill-in-the-blank ("_iger") keeps
#: its underscore.
_PICTURE_LABEL = re.compile(r"^[a-z]{3,}$")

#: The smallest number of picture labels an activity must hold before
#: they are read as a field of labels rather than as stray words.
#:
#: One or two isolated words on a page are not a field of labels; the
#: activity of a textbook prints several of them.
PICTURE_LABEL_MIN_FIELD = 2

#: How large a picture label is printed, against the text of its page.
#:
#: A label under an illustration is at least as large as the running
#: text; a name on a map, a caption or a table-of-contents entry is
#: smaller.  The ratio is scale-free, so it holds for every book.
PICTURE_LABEL_MIN_RELATIVE_HEIGHT = 0.80


def _words(text: str) -> list[str]:
    return _WORD_TOKEN.findall(text or "")


def _looks_like_sentence(text: str) -> bool:
    """True when the text reads as a complete utterance.

    Evidence used (in order of strength):
    * terminal punctuation (``.``/``!``/``?``) — but a trailing abbreviation
      such as ``No.`` or ``e.g.`` does not count;
    * a capitalised start followed by at least two words;
    * a grammatical pattern slot ("What do you do ...?").

    A single word never qualifies, which is what keeps vocabulary items
    and vocabulary lists out of the sentence buckets.
    """
    stripped = (text or "").strip()
    if not stripped:
        return False

    words = _words(stripped)
    if len(words) >= 2:
        # Slot pattern is a strong sentence signal.
        if _SLOT_SENTENCE.search(stripped):
            return True
        if stripped.endswith(_SENTENCE_END):
            # Guard against abbreviations: "No. 5" / "Mr." / "e.g."
            tail = stripped[:-1].rstrip()
            if not tail.endswith(("No", "no", "Mr", "Mrs", "Ms", "Dr", "St")):
                return True
        # A capitalised multi-word phrase with a verb-ish word is a
        # sentence even without punctuation (OCR often drops the dot).
        if stripped[0].isupper() and len(words) >= 4:
            return True
    return False


def _is_piece_of_page_word(label: str, page_words: set[str]) -> bool:
    """True when the label is a **piece** of a word the page prints.

    The *write the missing letter* activity prints its words with a
    letter left out, so the OCR reads a piece of each of them: "ead"
    of "head", "ncil" of "pencil", "baanas" of "bananas".  A piece is
    a **subsequence** of a longer word the page prints — its letters
    appear in that word, in order, but not all of them.
    """
    piece = label.strip().lower()
    if len(piece) < 3 or not piece.isalpha():
        return False
    for word in page_words:
        candidate = word.lower()
        if len(candidate) <= len(piece) or candidate == piece:
            continue
        iterator = iter(candidate)
        if all(char in iterator for char in piece):
            return True
    return False


def _looks_like_word_list(text: str) -> bool:
    """True when the text is a comma-separated list of short tokens."""
    stripped = (text or "").strip()
    if not stripped:
        return False
    if _looks_like_sentence(stripped):
        return False
    parts = [p.strip() for p in re.split(r"[,;]|\band\b", stripped) if p.strip()]
    if len(parts) < 2:
        return False
    # Every part must be short (1-3 words) and non-empty.
    return all(0 < len(p.split()) <= 3 for p in parts)


def _dialogue_parts(text: str) -> tuple[str, str] | None:
    """Return ``(speaker, utterance)`` if the text opens with a speaker label."""
    match = _DIALOGUE_SPEAKER.match(text or "")
    if not match:
        return None
    speaker = match.group(1).strip()
    rest = match.group(2).strip()
    # "2.1" or "1." must not be read as a speaker.
    if re.fullmatch(r"[\d.]+", speaker):
        return None
    if not rest:
        return None
    return speaker, rest


# ---------------------------------------------------------------------------
# Single-block classification
# ---------------------------------------------------------------------------

#: Reason codes attached when a block is flagged ``needs_review``.
REVIEW_REASONS = {
    "EMPTY_TEXT",
    "AMBIGUOUS_TOKEN_OR_SENTENCE",
    "NO_CONTENT_EVIDENCE",
    # PHASE 27 / M01-T01 — the vocabulary gate found **one** signal that
    # the cell is not a headword.  One signal is not enough to reject it
    # (a real headword can hold a slash), so the cell is sent to manual
    # review instead of being published or dropped.
    "VOCABULARY_GATE_AMBIGUOUS",
}


def classify_block(
    block: dict,
    *,
    is_heading: bool = False,
    in_dialogue_turn: bool = False,
    in_vocabulary_zone: bool = False,
    in_grammar_zone: bool = False,
    row_peer_texts: list[str] | None = None,
    after_heading: bool = False,
    table_role: str | None = None,
    picture_label_field: int = 0,
    relative_height: float = 0.0,
    page_words: tuple[str, ...] = (),
    page_cells: tuple[str, ...] = (),
    activity_label: str = "",
    activity_is_fill_in: bool = False,
) -> dict:
    """Classify one block into a content type with evidence.

    Args:
        block: block dict.  Needs ``normalized_text`` (or ``raw_text`` /
            ``text``).  ``layout`` and ``quality`` are optional.
        is_heading: the block is already known to be a structural heading.
        in_dialogue_turn: the block sits inside a detected dialogue run.
        in_vocabulary_zone: the block sits inside a vocabulary section.
        in_grammar_zone: the block sits inside a grammar section.
        row_peer_texts: texts of the other blocks that share this block's
            visual row.  Used to tell a table cell (a short word among
            other short words) from a choice label (a lone letter among
            other lone letters).
        table_role: the role of this cell inside a **vocabulary table**
            (``headword`` / ``phonetic`` / ``gloss`` / ``unit_marker``),
            decided by the geometry of the table.  A cell that is not
            the headword is an *attribute* of the entry, not an entry of
            its own.
        picture_label_field: how many picture labels the activity of
            this block holds.  A field of labels is a textbook printing
            the vocabulary of an activity under its illustrations.
        relative_height: how large the block is printed, against the
            text of its own page (1.0 = the size of the running text).
        page_words: every word the page prints (lower case).  Used by
            the *fill-in row* rule: a row whose cells are all the tail
            of a word the page prints is the "fill in the missing
            letter" activity, not a vocabulary row.
        activity_label: the instruction or heading the block belongs
            to.  Used by the *writing activity* rule: the "write the
            missing letter" activity prints its words with a letter
            left out, and the OCR reads the piece it can still see.
        activity_is_fill_in: True when the activity the block belongs
            to prints **no** word complete — the "write the missing
            letter" activity, in which every cell is a piece of a
            word.

    Returns:
        dict with keys:
            ``content_type``   — one of :data:`CONTENT_TYPES`
            ``content_subtype`` — optional finer label (``vocabulary_item``…)
            ``confidence``      — 0..1
            ``evidence``        — list of machine-readable reasons
            ``needs_review``    — bool
            ``review_reasons``  — list of reason codes
    """
    text = (
        block.get("normalized_text")
        or block.get("raw_text")
        or block.get("text")
        or ""
    ).strip()

    evidence: list[str] = []

    if not text:
        return {
            "content_type": "needs_review",
            "content_subtype": None,
            "confidence": 0.0,
            "evidence": [],
            "needs_review": True,
            "review_reasons": ["EMPTY_TEXT"],
        }

    if is_heading:
        return {
            "content_type": "heading",
            "content_subtype": None,
            "confidence": 1.0,
            "evidence": ["heading_detector"],
            "needs_review": False,
            "review_reasons": [],
        }

    # --- a cell of a vocabulary table ----------------------------------
    #
    # The table of a Wordlist / Glossary prints, for every entry, the
    # headword, its transcription, its Vietnamese gloss and the unit it
    # belongs to.  Only the headword is a **vocabulary entry**; the
    # other cells are attributes of it.
    #
    # The attributes are not published as records of their own — they
    # would put "/bæg/" (a transcription) and "cái túi" (a gloss) into
    # the English word list.  They are kept in the evidence so the
    # mapping layer can attach them to the headword of the same row.
    if table_role:
        if table_role == "headword":
            evidence.append("vocabulary_table_headword")
            return _result(
                "vocabulary", 0.9, evidence, subtype="vocabulary_item"
            )
        evidence.append(f"vocabulary_table_{table_role}")
        return _result(
            "other", 0.85, evidence, subtype=f"table_{table_role}"
        )

    # --- a cell of a **word card** --------------------------------------
    #
    # A textbook prints its vocabulary in *word cards*: the headword
    # sits in a numbered row ("1 | a red pen | 2") or next to the
    # other headwords of the card ("teddy bear | face | hands | foot").
    # The cell of a card is a headword — the taxonomy used to give up
    # on it, because the row held a page number next to the phrase.
    if not table_role and row_peer_texts:
        card_evidence = row_evidence(text, row_peer_texts)
        if is_word_card(text, card_evidence):
            evidence.append("word_card_row")
            return _result(
                "vocabulary", 0.75, evidence, subtype="word_card"
            )

    # --- a row that cannot hold vocabulary -------------------------------
    #
    # A map legend ("DANANG | HOIAN | HUE"), a phonics badge ("Aa | Bb"),
    # the answer of a tick exercise ("True | False") and a line the OCR
    # cut in half ("ick | baanas") all sit on a visual row, so the row
    # grouping alone cannot tell them from a vocabulary row.  The
    # *shape* of the row tells them apart — and the shape never names a
    # book, a page or a word.
    if not table_role:
        reason = is_non_vocabulary_row(text, row_peer_texts or [])
        if reason:
            if is_fill_in_row(text, row_peer_texts or [], page_words):
                reason = "fill_in_row"
            evidence.append(f"non_vocabulary_{reason}")
            return _result(
                "other", 0.8, evidence, subtype=f"non_vocabulary_{reason}"
            )

    # --- a contracted form ------------------------------------------------
    #
    # "It's", "I'm" and "Hi, I'm" are two words printed as one token.
    # A headword of a primary word list is not a contracted form — it
    # belongs to the sentence that carries it.
    if not table_role and is_contraction(text):
        evidence.append("contraction")
        return _result("other", 0.8, evidence, subtype="contraction")

    # --- a word list that holds a contracted form ------------------------
    #
    # "Hi, I'm" is a greeting printed as a list of two parts, and the
    # second part is a contracted form.  A word list of the unit prints
    # words ("apple, bag, cat"), not greetings.
    if not table_role and _WORD_LIST_WITH_CONTRACTION.match(text):
        evidence.append("word_list_contraction")
        return _result(
            "other", 0.8, evidence, subtype="word_list_contraction"
        )

    # --- a piece of a word of a **writing activity** ----------------------
    #
    # The *write the missing letter* activity prints its words with a
    # letter left out ("__ead", "p__ncil", "f__sh") so the student can
    # complete them; the OCR reads the piece it can still see ("ead",
    # "ncil", "fsh").  The cell is then a **deletion** of a word the
    # page prints — the letters of the cell appear in that word, in
    # order — and it sits in the zone of the instruction that asks the
    # student to write.
    if (
        not table_role
        and activity_label
        and is_writing_activity_fragment(
            text, activity_label, page_words, page_cells
        )
    ):
        evidence.append("writing_activity_fragment")
        return _result(
            "other", 0.8, evidence, subtype="writing_activity_fragment"
        )

    # --- a cell of a **fill-in writing activity** -------------------------
    #
    # The *write the missing letter* activity prints **every** word of
    # the activity with a letter left out, so the OCR reads a piece of
    # each of them: "ead", "ate", "ncil", "fsh".  A cell of such an
    # activity is therefore never a headword, even when the OCR read
    # the piece without a gap ("baanas" of "bananas").
    #
    # The evidence is the activity itself: the *instruction* asks the
    # student to write, and the activity prints no word complete.
    if not table_role and activity_is_fill_in:
        evidence.append("fill_in_writing_activity")
        return _result(
            "other", 0.8, evidence, subtype="fill_in_writing_activity"
        )

    # --- a list of names --------------------------------------------------
    #
    # "Phil and Sue" is the cast of a dialogue, printed under the
    # instruction that introduces it — not a headword of the unit.
    if not table_role and _NAME_LIST.match(text):
        evidence.append("name_list")
        return _result("other", 0.8, evidence, subtype="name_list")

    # --- a name among lower-case words -----------------------------------
    #
    # The word list of a unit is printed in lower case ("lake | leaf |
    # lemons"); a single capitalised word among them is the name of a
    # character ("Lucy"), not a headword.
    if (
        not table_role
        and _NAME_AMONG_LOWER_WORDS.match(text)
        and row_peer_texts
    ):
        peers = [p.strip() for p in row_peer_texts if p and p.strip()]
        if peers and all(_PICTURE_LABEL.match(p) for p in peers):
            evidence.append("name_among_lower_words")
            return _result(
                "other", 0.8, evidence, subtype="name_among_lower_words"
            )

    # --- explicit structural markers -------------------------------------
    if _PHONICS.match(text):
        evidence.append("phonics_pattern")
        return _result("phonics", 0.9, evidence)

    if _PRONUNCIATION.search(text):
        evidence.append("pronunciation_marker")
        return _result("pronunciation", 0.8, evidence)

    if _GRAMMAR.search(text):
        evidence.append("grammar_marker")
        return _result("grammar", 0.75, evidence)

    if _CHANT.search(text):
        evidence.append("chant_marker")
        return _result("chant", 0.75, evidence)

    # --- dialogue ---------------------------------------------------------
    parts = _dialogue_parts(text)
    if parts:
        evidence.append("speaker_prefix")
        return _result("dialogue", 0.9, evidence, subtype="dialogue_turn")

    if in_dialogue_turn:
        evidence.append("inside_dialogue_run")
        return _result("dialogue", 0.7, evidence, subtype="dialogue_turn")

    # --- instruction ------------------------------------------------------
    if _INSTRUCTION.match(text):
        evidence.append("imperative_instruction")
        return _result("instruction", 0.8, evidence)

    # --- sentence pattern -------------------------------------------------
    if _SLOT_SENTENCE.search(text):
        evidence.append("question_slot_pattern")
        return _result("sentence_pattern", 0.85, evidence)

    # --- vocabulary with inline gloss ------------------------------------
    vocab_gloss = _VOCAB_WITH_GLOSS.match(text)
    if vocab_gloss and not _looks_like_sentence(text):
        evidence.append("headword_with_gloss")
        return _result("vocabulary", 0.9, evidence, subtype="vocabulary_item")

    # --- sentence / example ----------------------------------------------
    if _looks_like_sentence(text):
        evidence.append("sentence_shape")
        if in_vocabulary_zone:
            evidence.append("in_vocabulary_zone")
            return _result("example_sentence", 0.7, evidence)
        return _result("example_sentence", 0.85, evidence)

    # --- word list --------------------------------------------------------
    if _looks_like_word_list(text):
        evidence.append("comma_separated_word_list")
        return _result("vocabulary", 0.8, evidence, subtype="word_list")

    # --- footer / running head -------------------------------------------
    # Checked BEFORE the token branches: a running head such as
    # "74 Review 2" is short but is definitely not learning material.
    words = _words(text)
    if _FOOTER_PAGE_NUM.match(text):
        evidence.append("page_number_footer")
        return _result("other", 0.9, evidence, subtype="page_number")
    if _FOOTER_RUNNING.search(text) and len(words) <= 8:
        evidence.append("running_head_footer")
        return _result("other", 0.7, evidence, subtype="running_head")

    # --- exercise marker --------------------------------------------------
    # A bare number ("1", "2.") or a compound marker ("2.1") is an item
    # label of the exercise, never a learning item.
    if _NUMBERED_MARKER.match(text) or _COMPOUND_MARKER.match(text):
        evidence.append("numbered_marker")
        return _result("exercise", 0.85, evidence, subtype="item_marker")

    # --- single token -----------------------------------------------------
    if len(words) == 1:
        if in_vocabulary_zone:
            evidence.append("in_vocabulary_zone")
            return _result("vocabulary", 0.8, evidence, subtype="vocabulary_item")
        if in_grammar_zone:
            evidence.append("in_grammar_zone")
            return _result("grammar", 0.7, evidence, subtype="grammar_item")

        # A lone token on a shared visual row is either a table cell
        # (vocabulary: "black | blue | brown") or a choice label
        # ("a | b | C | d").  The peers tell them apart.
        if row_peer_texts:
            peer_texts = [p.strip() for p in row_peer_texts if p.strip()]
            peer_word_counts = [len(_words(p)) for p in peer_texts if _words(p)]
            label_peers = sum(
                1 for p in peer_texts if _CHOICE_LABEL.match(p)
            )
            if _CHOICE_LABEL.match(text):
                # A lone letter whose row-mates are mostly lone letters too
                # is an option marker, not a vocabulary entry.
                if peer_texts and label_peers * 2 >= len(peer_texts):
                    evidence.append("choice_label_row")
                    return _result("other", 0.85, evidence, subtype="choice_label")
                # A lone letter on a row of learning material is still an
                # option marker (the image it refers to is not text).
                if peer_texts and any(
                    len(_words(p)) >= 2 for p in peer_texts
                ):
                    evidence.append("choice_label_peer_material")
                    return _result("other", 0.7, evidence, subtype="choice_label")
            elif peer_word_counts:
                # Several single-word cells on the same row -> a word table.
                single_word_peers = sum(1 for c in peer_word_counts if c == 1)
                if single_word_peers * 2 >= len(peer_word_counts):
                    evidence.append("word_table_row")
                    confidence = 0.75 if len(text) >= 3 else 0.6
                    return _result(
                        "vocabulary", confidence, evidence, subtype="table_cell"
                    )

        # --- picture label -------------------------------------------------
        #
        # A textbook prints the vocabulary of an activity **under its
        # illustrations**: the words "cat", "hand", "horse" stand
        # alone, each on its own row, scattered over the picture.  The
        # row grouping cannot see them (every label is a row of one),
        # but the **page** can: the activity holds a *field* of labels,
        # they are printed in lower case and they are at least as large
        # as the running text of the page.
        #
        # A place name on a map ("DANANG"), a banner fragment ("Unit")
        # and the printed answer of a tick exercise ("True") fail one
        # of those three tests, so they stay out.
        if (
            picture_label_field >= PICTURE_LABEL_MIN_FIELD
            and relative_height >= PICTURE_LABEL_MIN_RELATIVE_HEIGHT
            and _PICTURE_LABEL.match(text)
        ):
            evidence.append("picture_label_field")
            return _result(
                "vocabulary", 0.7, evidence, subtype="picture_label"
            )

        # A lone token that is not a heading is usually a vocabulary item,
        # a label ("Track", "Project") or a page artefact.  We cannot tell
        # without zone context, so it is flagged for review rather than
        # guessed.
        evidence.append("single_token_no_zone")
        return _result(
            "needs_review", 0.4, evidence, review_reasons=["AMBIGUOUS_TOKEN_OR_SENTENCE"]
        )

    # --- short phrase -----------------------------------------------------
    # A two-word phrase that is not a sentence and sits next to its peers
    # on the same visual row is a vocabulary entry ("play chess",
    # "chat with my friends").  A fragment that opens like a sentence
    # ("I have two") is never a vocabulary cell.
    if 2 <= len(words) <= 6 and not _looks_like_sentence(text):
        if not _SENTENCE_START.match(text):
            # A title directly below a heading ("Break time activities"
            # under "UNIT 10") is a heading continuation, not vocabulary.
            if after_heading:
                evidence.append("title_after_heading")
                return _result("heading", 0.7, evidence, subtype="title")
            if row_peer_texts:
                # Only peers that are themselves short phrases count — a
                # neighbouring sentence ("3 Let's talk.") does not make this
                # cell a sentence.
                peer_counts = [
                    len(_words(p))
                    for p in row_peer_texts
                    if p.strip()
                    and _words(p)
                    and not _looks_like_sentence(p)
                    and not _SENTENCE_START.match(p.strip())
                ]
                # A peer belongs to the same row of cells when it is a
                # phrase too.  The length may differ ("play football"
                # next to "play table tennis") but a *single* word next
                # to a phrase is a different kind of cell — the page
                # number that stands beside a running head is not a
                # vocabulary cell.
                similar = sum(1 for c in peer_counts if 2 <= c <= 6)
                if peer_counts and similar * 2 >= len(peer_counts):
                    # --- a **printed pair** cell (PHASE 27 / M01-T01a) -----
                    #
                    # A textbook prints the "Whose ___ is this?" activity
                    # as **one cell** per picture, and the cell holds the
                    # headword **and** the owner it belongs to ("blue
                    # ruler / Ann's").  The slash is printed by the book
                    # — it is not an OCR seam — so the headword must not
                    # be lost.
                    #
                    # The shape of the cell alone proves nothing (a
                    # lower-case alternative has the same shape), so the
                    # detector needs a second signal: another cell of the
                    # **same visual row** is a printed pair too, with a
                    # different headword *and* a different owner.  With
                    # one signal the cell stays **ambiguous** and goes to
                    # manual review.
                    pair = evaluate_printed_pair(text, row_peer_texts)
                    if pair["decision"] == _GATE_ACCEPT:
                        evidence.append("printed_pair")
                        evidence.extend(
                            f"vocabulary_gate_{reason.lower()}"
                            for reason in pair["reasons"]
                        )
                        result = _result(
                            "vocabulary", 0.85, evidence, subtype="printed_pair"
                        )
                        # The headword of the pair is the learnable word;
                        # the owner ("Ann's") is not part of it.  The
                        # split travels with the record so the mapping
                        # layer publishes the headword itself.
                        result["vocabulary_headword"] = pair["headword"]
                        result["vocabulary_owner"] = pair["owner"]
                        return result
                    if pair["signals"]:
                        # One signal only: the cell *could* be a printed
                        # pair and it *could* be something else.  Manual
                        # review, never a guess.
                        evidence.append("vocabulary_gate_ambiguous")
                        evidence.extend(
                            f"vocabulary_gate_{reason.lower()}"
                            for reason in pair["reasons"]
                        )
                        return _result(
                            "needs_review",
                            0.4,
                            evidence,
                            subtype="vocabulary_gate_ambiguous",
                            review_reasons=["VOCABULARY_GATE_AMBIGUOUS"],
                        )

                    # --- an **exercise label** (PHASE 27 / M01-T01b) ------
                    #
                    # A textbook prints an exercise item as **a marker
                    # plus its text** ("1. a book", "a.blue", "3.a").
                    # Those cells are the prompts and the options of the
                    # exercise, not the word list of the unit.
                    #
                    # The marker alone proves little (a headword may
                    # start with a number), so the rule needs a second
                    # signal: the row of the cell is a row of markers.
                    # With one signal the cell stays **ambiguous**.
                    label = evaluate_exercise_label(text, row_peer_texts)
                    if label["decision"] == _GATE_REJECT:
                        evidence.append("exercise_label")
                        evidence.extend(
                            f"vocabulary_gate_{reason.lower()}"
                            for reason in label["reasons"]
                        )
                        return _result(
                            "other", 0.85, evidence, subtype="exercise_label"
                        )

                    # --- the vocabulary gate (PHASE 27 / M01-T01) --------
                    #
                    # "A row of phrases is a row of headwords" is true
                    # for the words a book prints, but the OCR also
                    # merges cells: two columns glued onto one line
                    # ("glue stick / Mary's") or a whole printed list
                    # merged onto one line ("duck book can car ball").
                    # Neither is a headword.
                    #
                    # The gate decides on **independent signals**: the
                    # shape of the cell, the fact that it holds a list
                    # rather than a headword, and the agreement of the
                    # row.  One signal alone leaves the cell
                    # ambiguous — it goes to manual review instead of
                    # being published or dropped silently.
                    gate = evaluate_headword(text, row_peer_texts)
                    if gate["decision"] == _GATE_REJECT:
                        evidence.append("vocabulary_gate_reject")
                        evidence.extend(
                            f"vocabulary_gate_{reason.lower()}"
                            for reason in gate["reasons"]
                        )
                        return _result(
                            "other",
                            0.8,
                            evidence,
                            subtype="vocabulary_gate_reject",
                        )
                    if gate["decision"] == _GATE_AMBIGUOUS:
                        evidence.append("vocabulary_gate_ambiguous")
                        evidence.extend(
                            f"vocabulary_gate_{reason.lower()}"
                            for reason in gate["reasons"]
                        )
                        return _result(
                            "needs_review",
                            0.4,
                            evidence,
                            subtype="vocabulary_gate_ambiguous",
                            review_reasons=["VOCABULARY_GATE_AMBIGUOUS"],
                        )
                    evidence.append("phrase_peer_row")
                    return _result("vocabulary", 0.7, evidence, subtype="phrase_cell")
            if in_vocabulary_zone:
                evidence.append("in_vocabulary_zone")
                return _result("vocabulary", 0.7, evidence, subtype="vocabulary_item")

    # --- exercise item ----------------------------------------------------
    if _ITEM_PREFIX.match(text):
        evidence.append("numbered_item")
        return _result("exercise", 0.7, evidence, subtype="item")

    # --- nothing conclusive ----------------------------------------------
    evidence.append("no_content_evidence")
    return _result(
        "needs_review", 0.3, evidence, review_reasons=["NO_CONTENT_EVIDENCE"]
    )


def _result(
    content_type: str,
    confidence: float,
    evidence: list[str],
    *,
    subtype: str | None = None,
    review_reasons: list[str] | None = None,
) -> dict:
    reasons = list(review_reasons or [])
    return {
        "content_type": content_type,
        "content_subtype": subtype,
        "confidence": round(float(confidence), 4),
        "evidence": list(evidence),
        "needs_review": bool(reasons),
        "review_reasons": reasons,
    }


# ---------------------------------------------------------------------------
# Page-level region assignment
# ---------------------------------------------------------------------------

#: Heading classifications that open a *vocabulary* zone.
_VOCAB_HEADINGS = {"wordlist", "glossary", "vocabulary"}
#: Heading classifications that open a *grammar* zone.
_GRAMMAR_HEADINGS = {"grammar"}
#: Heading classifications that open a *dialogue* zone.
_DIALOGUE_HEADINGS = {"dialogue", "story", "fun_time"}




def assign_regions(
    blocks: Iterable[dict],
    *,
    heading_index: dict[str, str] | None = None,
) -> list[dict]:
    """Classify a page of blocks and attach the hierarchical parent.

    Args:
        blocks: blocks of one page, in reading order.
        heading_index: optional mapping ``block_id -> heading classification``
            produced by :mod:`src.structure.heading_detector`.  Blocks listed
            here are treated as headings.

    Returns:
        list of dicts — one per input block — each carrying the
        classification keys plus ``parent_block_id`` and ``region``.

    The hierarchy is derived purely from block order and heading
    classifications, never from hard-coded page numbers.
    """
    heading_index = heading_index or {}
    block_list = list(blocks)

    # --- find dialogue runs (speaker-prefixed lines that follow each other)
    dialogue_flags = _mark_dialogue_runs(block_list)

    # --- group blocks that share one visual row (table cells / labels)
    row_index = group_blocks_by_row(block_list)
    text_by_id = {
        b.get("block_id", ""): (
            b.get("normalized_text") or b.get("raw_text") or b.get("text") or ""
        ).strip()
        for b in block_list
    }
    # --- the role of every cell of a vocabulary table (if the page has one)
    #
    # A Wordlist / Glossary page prints its entries in columns: the
    # headword, its transcription, its Vietnamese gloss and the unit it
    # belongs to.  Only the **headword** column is a vocabulary entry;
    # the transcription, the gloss and the unit marker are *attributes*
    # of that entry.
    #
    # Without this distinction every cell of the table was published as
    # an ``ex:VocabularyItem`` of its own: the transcription "/bæg/" and
    # the gloss "cái túi" entered the English word list, and the real
    # headwords were lost among them.
    table_layout = vocabulary_table_layout(block_list)

    # --- the field of picture labels of each activity --------------------
    #
    # A textbook prints the vocabulary of an activity under its
    # illustrations.  Each label stands alone, so the row grouping
    # cannot see it — but the **activity** holds a *field* of them, and
    # that field is what tells a picture label apart from a stray word.
    #
    # The field is counted per zone (the heading the block belongs to),
    # so the count is known before the blocks are classified.
    zone_of_block: dict[str, str] = {}
    _zone = ""
    for block in block_list:
        bid = str(block.get("block_id") or "")
        if heading_index.get(bid):
            _zone = bid
        zone_of_block[bid] = _zone

    median_height = median_text_height(block_list)
    picture_labels: dict[str, int] = {}
    for block in block_list:
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        if not _PICTURE_LABEL.match(text):
            continue
        bid = str(block.get("block_id") or "")
        zone = zone_of_block.get(bid, "")
        picture_labels[zone] = picture_labels.get(zone, 0) + 1

    # --- every word the page prints -------------------------------------
    #
    # The *fill-in row* rule needs to know the complete word a cell
    # is the tail of ("ouse" of "mouse"), and the complete word is
    # printed somewhere on the page — often in another row of the same
    # activity.
    page_words: set[str] = set()
    # the complete single-word labels of the page — a cell that the page
    # prints complete is a word, never a piece of one.
    page_cells: set[str] = set()
    for block in block_list:
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        for word in _WORD_TOKEN.findall(text):
            page_words.add(word.lower())
        if text and " " not in text:
            page_cells.add(text)

    # --- the activity every block belongs to ------------------------------
    #
    # A textbook prints its exercises one after the other, each opened
    # by an instruction ("Write the letters.", "Look, trace and
    # write.").  The blocks that follow belong to that activity, and
    # the activity decides what they are: the words of a *writing*
    # activity are printed with a letter left out, so the OCR reads a
    # piece of them.
    activity_of_block: dict[str, str] = {}
    _activity = ""
    for block in block_list:
        bid = str(block.get("block_id") or "")
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        if heading_index.get(bid) or (text and _INSTRUCTION.match(text)):
            _activity = text
        activity_of_block[bid] = _activity

    # --- the activities that print **no** word complete ------------------
    #
    # The *write the missing letter* activity prints its words with a
    # letter left out, so the OCR reads a piece of every one of them
    # ("ead", "ate", "ncil", "fsh", "baanas").  An activity of that
    # kind is recognised by its own content: **every** single-word cell
    # of it is a piece of a longer word the page prints.
    #
    # An activity that prints one of its words complete ("Listen and
    # repeat" prints "locks", "clocks", "mops", "pots") is a different
    # activity, so its cells keep their place.
    activity_cells: dict[str, list[str]] = {}
    for block in block_list:
        bid = str(block.get("block_id") or "")
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        activity = activity_of_block.get(bid, "")
        if not activity or " " in text or not text.isalpha():
            continue
        activity_cells.setdefault(activity, []).append(text)

    fill_in_activities: set[str] = set()
    for activity, labels in activity_cells.items():
        if not _WRITING_ACTIVITY.search(activity):
            continue
        # The activity is a *fill-in* activity when it prints a blank
        # ("__ead", "m___se") or when one of its cells is a provable
        # piece of a word the page prints ("ead" of "head").  Then
        # every cell of it is a piece: the activity prints all of its
        # words with a letter left out.
        if any("_" in label for label in labels) or any(
            _is_piece_of_page_word(label, page_words) for label in labels
        ):
            fill_in_activities.add(activity)

    out: list[dict] = []
    # Zone state carried down the page.
    zone_vocab = False
    zone_grammar = False
    zone_dialogue = False
    current_heading_id: str | None = None
    current_heading_class: str | None = None
    current_heading_label: str | None = None
    # The heading that was open *before* the current one.  A heading is
    # the root of its own section, so it may not be its own parent; the
    # enclosing heading is the one that was active before it.
    previous_heading_id: str | None = None
    previous_heading_class: str | None = None
    previous_heading_label: str | None = None
    prev_was_heading = False
    #: True while the lines directly below the current heading are the
    #: heading's *title* rather than new content.  A heading whose number
    #: was absorbed from the next line ("UNIT" + "10") keeps this set
    #: across that number line.
    after_heading = False

    for block in block_list:
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        bid = block.get("block_id", "")
        hclass = heading_index.get(bid)

        if hclass:
            # A heading closes the previous zone and opens a new one.
            zone_vocab = hclass in _VOCAB_HEADINGS
            zone_grammar = hclass in _GRAMMAR_HEADINGS
            zone_dialogue = hclass in _DIALOGUE_HEADINGS
            # The previously open heading becomes the *parent* of this one.
            previous_heading_id = current_heading_id
            previous_heading_class = current_heading_class
            previous_heading_label = current_heading_label
            current_heading_id = bid
            current_heading_class = hclass
            current_heading_label = text
            classification = classify_block(block, is_heading=True)
            classification["region"] = "heading"
            # The heading is its own section root: it must NOT be its own
            # parent.  ``parent_block_id`` is a *reference* to another
            # record, so a self-reference would create a cycle in the
            # hierarchy (and a dangling/cyclic relation in the graph).
            # The heading's parent is the heading that was open *before*
            # this one, captured before the update above.
            classification["parent_block_id"] = previous_heading_id
            classification["parent_heading_class"] = previous_heading_class
            classification["parent_heading_label"] = previous_heading_label
            out.append(_attach(block, classification))
            # The heading opens a *title* context: the line(s) right
            # below it are its title, not new learning material.
            after_heading = True
            prev_was_heading = True
            continue

        classification = classify_block(
            block,
            is_heading=False,
            in_dialogue_turn=dialogue_flags.get(bid, False),
            in_vocabulary_zone=zone_vocab,
            in_grammar_zone=zone_grammar,
            after_heading=after_heading,
            table_role=(table_layout.get(bid) or {}).get("role"),
            picture_label_field=picture_labels.get(
                zone_of_block.get(bid, ""), 0
            ),
            relative_height=(
                block_height(block) / median_height if median_height else 0.0
            ),
            row_peer_texts=[
                text_by_id.get(peer, "")
                for peer in row_index.get(bid, [])
                if peer != bid
            ],
            page_words=tuple(sorted(page_words)),
            page_cells=tuple(sorted(page_cells)),
            activity_label=activity_of_block.get(bid, ""),
            activity_is_fill_in=(
                activity_of_block.get(bid, "") in fill_in_activities
            ),
        )
        # The attributes printed in the other columns of the row (the
        # transcription, the Vietnamese gloss and the unit marker) are
        # carried on the headword's record: they belong to that entry.
        entry_layout = table_layout.get(bid) or {}
        attributes = entry_layout.get("attributes")
        if attributes:
            classification["table_attributes"] = dict(attributes)

        # A number line that the heading already absorbed ("UNIT" + "10")
        # does not end the title context: the unit title follows it.
        if _is_absorbed_number(current_heading_label, text):
            prev_was_heading = False
            after_heading = True
        else:
            after_heading = False
        prev_was_heading = False
        classification["region"] = _region_of(classification)
        classification["parent_block_id"] = current_heading_id
        classification["parent_heading_class"] = current_heading_class
        classification["parent_heading_label"] = current_heading_label
        out.append(_attach(block, classification))

    return out


def _region_of(classification: dict) -> str:
    """Map a content type to the coarse region it belongs to."""
    ctype = classification["content_type"]
    if ctype == "heading":
        return "heading"
    if ctype in ("instruction", "exercise"):
        return "activity"
    if ctype in ("vocabulary", "phrase", "phonics"):
        return "vocabulary"
    if ctype == "grammar":
        return "grammar"
    if ctype in ("dialogue", "chant"):
        return "dialogue"
    if ctype in ("sentence_pattern", "example_sentence"):
        return "sentences"
    if ctype == "pronunciation":
        return "pronunciation"
    if ctype == "other":
        return "other"
    return "unclassified"


def _mark_dialogue_runs(block_list: list[dict]) -> dict[str, bool]:
    """Mark blocks that continue a speaker-prefixed dialogue run.

    A run starts at a block whose text opens with ``Speaker:`` and
    continues while subsequent blocks are plain utterances (no heading
    in between).  Two consecutive speaker lines always start a new turn.
    """
    flags: dict[str, bool] = {}
    in_run = False
    for block in block_list:
        text = (
            block.get("normalized_text")
            or block.get("raw_text")
            or block.get("text")
            or ""
        ).strip()
        bid = block.get("block_id", "")
        if not text:
            continue
        if _dialogue_parts(text):
            # Speaker line itself is a dialogue turn, not a continuation.
            flags[bid] = False
            in_run = True
            continue
        if in_run:
            flags[bid] = True
        else:
            flags[bid] = False
    return flags


def _attach(block: dict, classification: dict) -> dict:
    merged = dict(block)
    merged.update(classification)
    return merged


__all__ = [
    "CONTENT_TYPES",
    "STRUCTURE_TYPES",
    "TOKEN_TYPES",
    "UTTERANCE_TYPES",
    "REVIEW_REASONS",
    "classify_block",
    "assign_regions",
]
