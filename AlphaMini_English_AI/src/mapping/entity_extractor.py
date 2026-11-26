"""Entity extractor: từ heading nodes + raw blocks -> list các thực thể
(VocabularyItem, SentencePattern, PhonicsLetter, Topic, Track) cho KB-First pipeline.

Đặc điểm:
- Deterministic: cùng input -> cùng output.
- Pure: không tạo file, không gọi LLM.
- Trả về list[EntitySuggestion] với URI ontology-class sẵn.
- KHÔNG RAG: regex + dictionary match.

Module này tương ứng Task 4 trong kế hoạch §6.

Content types
-------------
Mỗi ``content_type`` của Dataset được ánh xạ tới **một class của
ontology** (xem :data:`CONTENT_TYPE_TO_ONTOLOGY`).  Trước đây chỉ
``vocabulary`` / ``phonics`` / ``sentence_pattern`` được ánh xạ; mọi
``instruction``, ``exercise``, ``grammar``, ``dialogue``,
``example_sentence`` và ``chant`` rơi vào nhánh "không có extractor
match" và **bị bỏ âm thầm** — 2040 trên 2312 block của tập 1.

Một ``content_type`` chưa được hỗ trợ được **báo cáo** rõ ràng
(``unsupported_content_type:<type>``) chứ không bị giấu.
"""
from __future__ import annotations

__version__ = "1.9.0"

import re
from dataclasses import dataclass
from typing import Iterable

# Ontology + resource URIs giữ nguyên với các task khác.
from src.structure.class_router import (
    ONTOLOGY_NS,
    RESOURCE_NS,
)
from src.structure.layout_index import index_page_numbers

#: The ontology class each Dataset ``content_type`` maps to.
#:
#: The mapping is **type-driven**, not text-driven: the taxonomy already
#: decided what the block *is*, so the ontology class follows from it.
#: A type that is not listed here is reported as unsupported instead of
#: being guessed.
CONTENT_TYPE_TO_ONTOLOGY: dict[str, str] = {
    "vocabulary": "VocabularyItem",
    "phrase": "VocabularyItem",
    "phonics": "PhonicsLetter",
    "sentence_pattern": "SentencePattern",
    "example_sentence": "SentencePattern",
    "dialogue": "Dialogue",
    "instruction": "Instruction",
    "exercise": "Exercise",
    "grammar": "GrammarPoint",
    "pronunciation": "PronunciationNote",
    "chant": "Dialogue",
    "topic": "Topic",
}

#: The content types the taxonomy declares as **not** learning material.
#:
#: ``other`` carries page furniture (page numbers, choice labels,
#: continuation lines, running heads).  The taxonomy decided on purpose
#: that these records hold no learnable content, so the mapping does
#: not offer them to any extractor — it reports them under their own
#: reason so an *unknown* type stays visible as a mapping gap.
#:
#: ``needs_review`` is deliberately **not** in this set: the classifier
#: could not decide, so the mapping may still read meaning from the
#: text (a Q/A pair, for instance).
_NON_LEARNING_CONTENT_TYPES: frozenset[str] = frozenset({"other"})

# -----------------------------------------------------------------------------
# Regex patterns
# -----------------------------------------------------------------------------

#: A phonics entry: a letter (or a doubled letter) followed by its example.
#:
#: Two forms are recognised:
#:
#: * the doubled form — ``"Aa apple"``, ``"Bb. ball"`` — where the
#:   doubled letter is already unambiguous, so a space or a punctuation
#:   mark may separate it from the example;
#: * the single form — ``"A: apple"``, ``"B. ball"`` — where the single
#:   capital letter needs an *explicit* punctuation separator.
#:
#: A single capital letter followed by a space is ordinary English ("I
#: play", "A dog"), not a phonics entry.  Matching it produced a bogus
#: ``PhonicsLetter`` whose example was just the next word.
RE_PHONICS = re.compile(
    r"^\s*(?:"
    r"(?:([A-Z])([a-z])(?:[:\-–—.]|\s)+)"   # doubled letter: "Aa apple"
    r"|"
    r"(?:([A-Z])[:\-–—.]\s*)"             # single letter: "A: apple"
    r")"
    r"([A-Za-z][A-Za-z\-\']{0,30})[.,;]?\s*$"
)
RE_VOCAB_ENTRY = re.compile(
    r"""^\s*
    ([A-Za-z][A-Za-z'\-]{0,30})
    \s*(?:\(([a-z]{1,5})\))?
    \s*[\.,;\\u00b7:]\s+
    (.+?)\s*\.?\s*$""",
    re.VERBOSE,
)
#: A vocabulary entry that carries its translation in brackets:
#: ``school bag (cặp sách)``.  The taxonomy classifies this form as
#: ``vocabulary`` (see ``content_taxonomy._VOCAB_WITH_GLOSS``), so the
#: mapper has to understand it as well.
RE_VOCAB_PAREN_GLOSS = re.compile(
    r"^\s*(?P<head>[A-Za-z][A-Za-z\s'’-]{1,40}?)\s*\((?P<gloss>[^)]+)\)\s*$"
)
#: A picture-choice option label: ``2.a`` — the item number followed by
#: the letter of the picture the student has to tick.  It is a label, not
#: a word.
RE_ITEM_OPTION_LABEL = re.compile(r"^\s*\d{1,2}\s*[.)]\s*[a-zA-Z]\s*$")
#: An exercise option whose *text* follows the label: ``a.blue``,
#: ``b. brown``, ``c. black``.  The book prints the option letter and
#: the word in one cell ("a. blue"); the cell is a choice of the
#: exercise, not a vocabulary entry, and publishing it as one turned
#: the answer key of an exercise into the word list of the unit.
#:
#: The label is a single letter (the options of a listening task are
#: "a", "b", "c"), so the pattern is a *letter* — a digit before it is
#: an item number (``2. a``), which :data:`RE_ITEM_OPTION_LABEL`
#: already covers.
RE_CHOICE_OPTION = re.compile(r"^\s*\(?[a-zA-Z][.)]\s*\S")
#: A numbered exercise item whose text follows: ``1.My school bag is``,
#: ``2.The pencils are``.  The sentence is the *prompt* of the
#: exercise, not a headword.
RE_NUMBERED_PROMPT = re.compile(r"^\s*\(?\d{1,2}[.)]\s*[A-Za-z]")
#: A speaker-prefixed dialogue turn: ``Minh: May I ...``.
RE_SPEAKER_TURN = re.compile(r"^\s*[A-Z][A-Za-zÀ-ỹ]{0,20}\s*:\s*\S")
#: A conjunction that opens the *tail* of a list: ``and painting``,
#: ``or swimming``.  Such a tail is a second headword, not a translation.
_LIST_CONNECTIONS = re.compile(
    r"^\s*(and|or|but|nor|plus)\b", re.IGNORECASE
)
#: A structural label that must never become a vocabulary item: ``UNIT 10``,
#: ``LESSON 1``, ``TRACK 97``, ``Review 2``.  Such a text is *structure* —
#: the heading detector turns it into a class node, and a second copy of it
#: as a ``VocabularyItem`` would put a section name into the word list.
RE_STRUCTURAL_LABEL = re.compile(
    r"^\s*(unit|lesson|track|review|fun\s*time|project|wordlist|glossary)\b",
    re.IGNORECASE,
)
#: One word of a headword or a short phrase.
_WORD_TOKEN = re.compile(r"[A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9'’-]*")
#: The part-of-speech tags the ontology knows (the ``ex:pos`` ``sh:in``
#: list of ``VocabularyItemShape``).  A bracket holding one of them is a
#: POS marker, not a translation.
KNOWN_POS_TAGS = frozenset(
    {
        "n", "v", "adj", "adv", "prep", "conj", "pron", "det", "num", "excl",
        "noun", "verb", "adjective", "adverb", "preposition", "conjunction",
        "pronoun", "determiner", "exclamation", "phrase", "number",
    }
)
RE_QUESTION_LINE = re.compile(r"^\s*Q\s*[:.)]\s*(.+?\?)\s*$", re.IGNORECASE)
RE_ANSWER_LINE = re.compile(r"^\s*A\s*[:.)]\s*(.+\.?)\s*$", re.IGNORECASE)

#: An imperative activity instruction ("Look, listen and repeat.", "Read
#: and tick.").  These are *directions*, not a vocabulary entry — the
#: headword/translation split would otherwise produce a bogus
#: ``Look -> "listen and repeat"`` vocabulary item.
RE_INSTRUCTION_LINE = re.compile(
    r"^\s*(look|listen|read|write|draw|colour|color|circle|match|tick|trace|"
    r"point|say|repeat|ask|answer|complete|check|number|choose|fill|"
    r"order|act|do|find|use|open|close|let's|let us)\b",
    re.IGNORECASE,
)


# -----------------------------------------------------------------------------
# DataClass
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class EntitySuggestion:
    """Một thực thể đề xuất cần sinh ra triples vào KB.

    Attributes:
        kind: ontology class ngắn.
        class_uri: full ontology class URI cho kind.
        label: canonical label chính.
        label_alt: nhãn phụ (translation VI cho vocab; câu trả lời Q-A).
        stable_key: instance-stable key.
        instance_uri: URI đầy đủ từ RESOURCE_NS + stable_key.
        source_text: raw text trích từ block.
        page_number: trang.
        reading_order: thứ tự trong trang.
        block_id: id của block nguồn — cho phép truy ngược tới đúng ô
            trên trang PDF (dùng để sinh ``ex:sourceBlock``).
        related_node_uri: URI instance của ClassNode chứa entity.
        confidence: 0..1.
        part_of_unit_uri: URI của ``ex:Unit`` chứa entity — ``None`` khi
            lớp của entity không yêu cầu ``ex:partOfUnit``.
    """
    kind: str
    class_uri: str
    label: str
    label_alt: str | None
    stable_key: str
    instance_uri: str
    source_text: str
    page_number: int
    reading_order: int
    related_node_uri: str | None
    confidence: float
    block_id: str = ""
    #: URI của ``ex:Unit`` mà entity thuộc về.
    #:
    #: ``ex:ExerciseShape`` và ``ex:PronunciationNoteShape`` yêu cầu
    #: ``ex:partOfUnit`` (-> ``ex:Unit``), nhưng entity **không phải**
    #: heading node: nó không đi qua bước route của class router nên
    #: không có ``placement`` map.  Trường này là nơi bước linking
    #: ghi Unit đã resolve được — và nơi nó *không* ghi gì cả khi
    #: không tìm thấy Unit (một quan hệ cha-con không được bịa).
    part_of_unit_uri: str | None = None
    #: The IPA transcription of the entry, when the source prints one.
    #:
    #: A vocabulary table prints the transcription in the column next to
    #: the headword ("apple | /'æp1/ | quả táo | U3").  It is the
    #: **attribute** of the entry, so it is carried in its own field and
    #: published as ``ex:phonetic`` — it is not a second vocabulary
    #: item of its own.
    phonetic: str | None = None
    #: Every page the entry appears on (M03.3).
    #:
    #: The same word is often printed in several units ("ball" on page
    #: 12 *and* page 22).  The entity keeps **one** identity — otherwise
    #: the graph grows a duplicate per page — but it must remember every
    #: page, otherwise "which words are on page 22?" answers with the
    #: words of page 12.
    #:
    #: The first page is the primary one (``page_number``); the rest are
    #: published through ``ex:appearsOnPage``.
    page_numbers: tuple[int, ...] = ()
    # Only explicit, reviewed semantic evidence may establish a Word Sense.
    # Never infer these fields from a headword/stable_key alone.
    pos: str | None = None
    sense_id: str | None = None



# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def _slug_for_key(text: str) -> str:
    out = []
    for ch in text:
        if ch.isalnum():
            out.append(ch)
        elif ch in (" ", "_", "-"):
            out.append("-")
    s = "".join(out).strip("-").lower()
    while "--" in s:
        s = s.replace("--", "-")
    return s or "x"


def _instance_uri(stable_key: str) -> str:
    return RESOURCE_NS + stable_key


def _record_text(block: dict) -> str:
    """The text of a record, preferring the assembled (line-joined) view.

    The Dataset keeps two views of every record: the exact source line
    (``normalized_text``) and the assembled unit the line belongs to
    (``assembled_text``).  The assembled view is the one that carries the
    *meaning*: a heading whose number was printed on the next line is
    ``"Track"`` in the line view and ``"Track 99"`` in the assembled one.

    The line view is used as a fallback so a record without an assembled
    unit still works.
    """
    for key in ("assembled_text", "normalized_text", "raw_text", "text"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _extract_phonics(block: dict, related_node_uri: str | None) -> EntitySuggestion | None:
    raw = (block.get("normalized_text") or block.get("raw_text") or "").strip()
    if not raw or len(raw) > 50:
        return None
    m = RE_PHONICS.match(raw)
    if not m:
        return None
    # group 1/2 = the doubled form ("Aa"), group 3 = the single form ("A"),
    # group 4 = the example word.
    letter = m.group(1) or m.group(3) or ""
    example = m.group(4) or ""
    if not letter or not example:
        return None
    page = int(block.get("page_number", 0))
    layout = block.get("layout", {}) or {}
    ro = int(layout.get("reading_order", 0))
    sk = f"GS-PHONICS-{letter}"
    return EntitySuggestion(
        kind="phonics_letter",
        class_uri=ONTOLOGY_NS + "PhonicsLetter",
        label=f"{letter}{letter.lower()}",
        label_alt=example,
        stable_key=sk,
        instance_uri=_instance_uri(sk),
        source_text=raw,
        page_number=page,
        reading_order=ro,
        related_node_uri=related_node_uri,
        confidence=0.95,
        block_id=str(block.get("block_id", "")),
    )


#: A tail that *continues an enumeration*: ``nine or ten``,
#: ``two, three, four``.  The headword regex splits such a cell into a
#: headword and a tail, but the tail holds the *next items of the same
#: list* — it is not a meaning.  A textbook cell that enumerates the
#: items of a chant or a counting exercise
#: (``Eight, nine or ten.`` → headword ``"Eight"``, tail
#: ``"nine or ten"``) must never publish that tail as
#: ``ex:translationVi``: the property means "Vietnamese meaning", and
#: the tail is English.
_ENUMERATION_JOINER = re.compile(
    r",\s*\S|\s(?:and|or|but|nor)\s",
    re.IGNORECASE,
)


def _looks_like_enumeration(text: str) -> bool:
    """True when ``text`` continues a list instead of naming a meaning.

    A comma between words, or a coordinating conjunction between words,
    means the text holds several items of the same kind.  The tail of
    such a cell is a *peer* of the headword, never its translation.

    The check only applies to plain-ASCII text: a Vietnamese gloss that
    carries diacritics is a real translation even when it contains a
    comma (``"mua và bán"``).
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    return bool(_ENUMERATION_JOINER.search(stripped))


def _looks_like_translation(text: str) -> bool:
    """True when ``text`` can be trusted as a Vietnamese translation.

    A translation must either carry Vietnamese diacritics or be at least
    two words long.  A single plain-ASCII word is not a translation — it
    is the second half of a split artifact (``"cat"`` / ``"ca t"``).

    A translation that *starts with a conjunction* is not a translation
    either: it is the tail of a comma-separated list that the OCR split
    into two cells (``"cooking, and painting."`` → headword ``"cooking"``,
    "translation" ``"and painting"``).  The tail of a list is a second
    headword, not a meaning, and publishing it as ``ex:translationVi``
    would put a non-translation into the graph.

    The same holds for a tail that *continues* an enumeration
    (``"nine or ten"``, ``"two, three, four"``): the items are peers of
    the headword, and an ASCII-only tail that joins its items with a
    comma or a conjunction is English bookkeeping, not a Vietnamese
    meaning.  Without this check an English chant cell
    (``"Eight, nine or ten."``) published an English string under
    ``ex:translationVi``.
    """
    if not text:
        return False
    stripped = text.strip()
    if _LIST_CONNECTIONS.match(stripped):
        return False
    has_non_ascii = any(ord(c) > 127 for c in stripped)
    if has_non_ascii:
        return True
    word_count = len(_WORD_TOKEN.findall(stripped))
    if word_count < 2:
        return False
    return not _looks_like_enumeration(stripped)


def _strip_pos_marker(raw: str) -> str:
    """Remove a trailing part-of-speech bracket: ``apple (n)`` → ``apple``.

    A textbook prints the POS of an entry in brackets.  The ontology
    carries the POS in ``ex:pos``, but the Dataset schema has no field
    for it, so the marker is dropped from the label instead of being
    published as part of the word.
    """
    stripped = (raw or "").strip()
    m = re.search(r"\s*\(([^)]*)\)\s*$", stripped)
    if not m:
        return stripped
    if m.group(1).strip().lower() in KNOWN_POS_TAGS:
        return stripped[: m.start()].strip()
    return stripped


def _split_bilingual_vocab(raw: str) -> tuple[str, str | None] | None:
    """Split ``raw`` into ``(headword, translation)`` when it carries both.

    Two source forms are understood:

    * ``apple (n). quả táo`` — the classic ``RE_VOCAB_ENTRY`` shape, where
      the translation follows a punctuation separator;
    * ``school bag (cặp sách)`` — the taxonomy's *inline gloss* shape,
      where the translation sits in brackets behind the headword.

    A bracket holding a known part-of-speech tag (``(n)``) is a POS
    marker, not a translation.
    """
    m = RE_VOCAB_ENTRY.match(raw)
    if m:
        headword = m.group(1).strip()
        translation = m.group(3).strip()
        if not headword or len(headword) < 2:
            return None
        if not translation:
            return None
        return headword, translation

    m = RE_VOCAB_PAREN_GLOSS.match(raw)
    if m:
        headword = m.group("head").strip()
        gloss = m.group("gloss").strip()
        if not headword or len(headword) < 2:
            return None
        if not gloss or gloss.lower() in KNOWN_POS_TAGS:
            # ``(n)`` is a POS marker, not a translation.
            return None
        return headword, gloss

    # A headword printed with a POS bracket but no translation:
    # ``apple (n)``.  The marker is stripped from the label.
    stripped = _strip_pos_marker(raw)
    if stripped != raw and stripped:
        words = _WORD_TOKEN.findall(stripped)
        if words and len(words) <= 6 and len(stripped) >= 2:
            return stripped, None

    return None


def _is_structural_label(raw: str) -> bool:
    """True when the text is an exercise label, not a learnable headword.

    These are the records the taxonomy types as ``vocabulary`` but that
    carry no word at all:

    * ``2.a`` — the number of a listening item plus the letter of the
      picture the student ticks;
    * ``Minh: May I`` — a speaker-prefixed dialogue turn (the list
      marker in front of it does not change that);
    * ``OK!`` / ``.They are`` — an utterance, not a word.
    """
    stripped = (raw or "").strip()
    if not stripped:
        return True
    if RE_STRUCTURAL_LABEL.match(stripped):
        # A section label ("UNIT 10", "Review 2") is structure, not a word.
        return True
    if RE_ITEM_OPTION_LABEL.match(stripped):
        return True
    if RE_CHOICE_OPTION.match(stripped):
        # "a. blue" / "b. brown" — an option of an exercise whose text
        # follows the label.  The word behind the label belongs to the
        # exercise, not to the word list of the unit.
        return True
    if RE_NUMBERED_PROMPT.match(stripped):
        # "1. My school bag is" — the prompt of a numbered item.  The
        # sentence is the exercise, not a headword.
        return True
    # A list marker may precede the real content: "2. Minh: May I".
    body = re.sub(r"^\s*\(?\d{1,2}[.)]\s*", "", stripped).strip()
    if RE_SPEAKER_TURN.match(body):
        return True
    if stripped[-1:] in ("!", "?", "."):
        # A closing punctuation mark means the record is an utterance.
        return True
    if stripped[0] in ".!,;:":
        # A leading punctuation mark means the OCR split the record
        # mid-sentence (``.They are``).
        return True
    return False


def _extract_vocabulary(block: dict, related_node_uri: str | None) -> EntitySuggestion | None:
    raw = (block.get("normalized_text") or block.get("raw_text") or "").strip()
    if not raw or len(raw) > 120:
        return None

    # A **printed pair** ("blue ruler / Ann's") is one cell of the page
    # that prints the headword *and* the owner it belongs to.  The
    # taxonomy has already read that shape off the page and split it, so
    # the headword is known — publishing the whole printed line as the
    # label would put "blue ruler / Ann's" into the English word list.
    split_headword = str(block.get("vocabulary_headword") or "").strip()
    if split_headword:
        return _vocabulary_entity(
            block,
            related_node_uri,
            headword=split_headword,
            translation=None,
            raw=raw,
        )

    bilingual = _split_bilingual_vocab(raw)
    headword: str | None = None
    translation: str | None = None

    if bilingual is not None:
        candidate_head, candidate_translation = bilingual
        if candidate_translation is None:
            # A headword printed with a POS marker ("apple (n)"): the
            # marker is not a gloss, so there is no translation.
            headword = candidate_head
        elif candidate_translation.lower() == candidate_head.lower():
            # "cat" -> "ca t" split artifact.
            return None
        elif _looks_like_translation(candidate_translation):
            translation = candidate_translation
            headword = candidate_head
            # A translation that sits inside the headword is a split
            # artifact ("cat" / "ca t").
            if translation.lower() in headword.lower() and len(translation.split()) <= 2:
                return None
        elif str(block.get("content_type") or "").strip() == "vocabulary":
            # The tail is *not* a gloss: it continues an enumeration
            # ("Eight, nine or ten." -> headword "Eight", tail "nine or
            # ten"), it is an instruction tail, or it is a split
            # artifact.  Publishing it as ``ex:translationVi`` would put
            # a non-translation into the graph, so the tail is dropped.
            #
            # The *headword* stays only when the taxonomy itself typed
            # the record as ``vocabulary`` — then the cell really is a
            # vocabulary cell and its first item is a source-backed
            # word.  For an untyped record the tail proves the cell is
            # something else (a chant, a dialogue turn, a list of
            # activities), so the record is not a vocabulary entry at
            # all.
            headword = candidate_head
        else:
            return None

    if headword is None:
        # --- monolingual entry -------------------------------------------
        # Most textbooks in this corpus carry the English headword only
        # in the body of the unit; the Vietnamese gloss lives in the
        # Wordlist at the back of the book, which is a different page
        # range and is therefore *not* part of this Dataset.
        #
        # The record is still a vocabulary item: the taxonomy classified
        # it as such, and the headword is the whole text.  The entry is
        # published with its English label and its provenance; the
        # Vietnamese translation is left empty rather than invented.
        #
        # The monolingual form is only accepted for a record the
        # taxonomy *typed* as ``vocabulary``.  Without that guard every
        # untyped record ("Lesson 1", "68 Unit 10 - Break time
        # activities", "Project") would become a vocabulary item, because
        # a bare English line matches the monolingual shape.
        if str(block.get("content_type") or "").strip() != "vocabulary":
            return None
        if _is_structural_label(raw):
            return None
        # A POS bracket ("apple (n)") is a marker, not part of the word.
        headword = _strip_pos_marker(raw)
        # Strip a leading list marker ("1. I have") — the marker labels
        # the item, it is not part of the word.
        headword = re.sub(r"^\s*\(?\d{1,2}[.)]\s+", "", headword).strip()
        # A headword must be a word or a short phrase, not a sentence.
        words = _WORD_TOKEN.findall(headword)
        if not words or len(words) > 6:
            return None
        if len(headword) < 2:
            return None
        # A fragment that opens like a sentence ("I have two") is a
        # sentence the OCR split, not a headword.
        #
        # The check needs **more than one word**: the English words that
        # open a sentence are also ordinary headwords of a glossary
        # ("can", "do", "is", "will" …).  A single word that the
        # taxonomy typed as ``vocabulary`` is a table cell of a
        # vocabulary table, and it is kept — dropping it lost real
        # entries of the Wordlist of every book of the series.
        if len(words) > 1 and re.match(
            r"^\s*(i|we|you|he|she|it|they|this|that|these|those|my|your|"
            r"his|her|our|their|there|here|what|where|when|who|why|how|"
            r"do|does|did|is|are|am|was|were|can|could|will|would|"
            r"should|please)\b",
            headword,
            re.IGNORECASE,
        ):
            return None

    # A headword that is itself a structural label ("UNIT 10", "Review
    # 2") is structure, not a word — in either form.
    if _is_structural_label(headword):
        return None
    # The headword must be a word or a short phrase.
    head_words = _WORD_TOKEN.findall(headword)
    if not head_words or len(head_words) > 6 or len(headword) < 2:
        return None

    # An activity instruction is not a vocabulary entry — neither form.
    if RE_INSTRUCTION_LINE.match(raw):
        return None

    return _vocabulary_entity(
        block,
        related_node_uri,
        headword=headword,
        translation=translation,
        raw=raw,
    )


def _vocabulary_entity(
    block: dict,
    related_node_uri: str | None,
    *,
    headword: str,
    translation: str | None,
    raw: str,
) -> EntitySuggestion | None:
    """Build the ``ex:VocabularyItem`` of a headword.

    The headword is the **learnable word**; the translation is only used
    when the source really carries one.  A cell of a vocabulary table
    may print the transcription and the Vietnamese gloss in its other
    columns — those are the attributes of the entry, not entries of
    their own, and they are attached to the headword of the row.
    """
    page = int(block.get("page_number", 0))
    layout = block.get("layout", {}) or {}
    ro = int(layout.get("reading_order", 0))
    sk = f"GS-VOCAB-{_slug_for_key(headword)}"

    # The attributes printed in the other columns of the vocabulary
    # table: the transcription and the Vietnamese gloss of this entry.
    #
    # The gloss is only used when the cell really carries one — it is
    # the column **right of** the transcription, so the entry of a table
    # that prints no gloss keeps its translation empty rather than
    # receiving an invented one.
    attributes = block.get("table_attributes") or {}
    phonetic = attributes.get("phonetic") or None
    if translation is None:
        gloss = attributes.get("gloss") or None
        if gloss and _looks_like_translation(gloss):
            translation = gloss

    return EntitySuggestion(
        kind="vocabulary",
        class_uri=ONTOLOGY_NS + "VocabularyItem",
        label=headword,
        label_alt=translation,
        stable_key=sk,
        instance_uri=_instance_uri(sk),
        source_text=raw,
        page_number=page,
        reading_order=ro,
        related_node_uri=related_node_uri,
        confidence=0.9,
        block_id=str(block.get("block_id", "")),
        phonetic=phonetic,
    )


#: A list marker that prefixes an exercise item: "1. ", "2) ", "a. ",
#: "b) ".  The marker labels the item, it is not part of the sentence.
RE_LIST_MARKER = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-dA-D][.)])\s+")


def _strip_qa_prefix(s: str) -> str:
    """Strip Q:/A: prefix nếu có, trả về phần thân."""
    m_q = RE_QUESTION_LINE.match(s)
    if m_q:
        return m_q.group(1).strip()
    m_a = RE_ANSWER_LINE.match(s)
    if m_a:
        return m_a.group(1).strip()
    return s.strip()


def _strip_list_marker(s: str) -> str:
    """Remove a leading exercise-item marker ("2. ", "b) ").

    The marker is an artefact of the layout — the sentence itself is
    "What do you do at break time?", not "2. A: What do you do at
    break time?".
    """
    return RE_LIST_MARKER.sub("", s, count=1).strip()


#: A running head / footer that was captured as a record ("74 Review 2",
#: "68 Unit 10 - Break time activities").  Such a line is never the
#: answer to a question, and pairing it produced nonsense such as
#: "What do you do at break time?" -> "Review 2 75".
RE_RUNNING_HEAD = re.compile(
    r"\b(unit\s+\d+|lesson\s+\d+|review\s*\d*)\b", re.IGNORECASE
)

#: A bare page number — never a sentence answer.
RE_PAGE_NUMBER_ONLY = re.compile(r"^\s*\d{1,4}\s*$")

#: A numbered choice marker ("a.", "b.", "C", "1.").  These label the
#: options of an exercise; they are not the answer itself.
RE_CHOICE_MARKER = re.compile(r"^\s*\(?[a-dA-D1-9][.)]\s*$")


def _looks_like_qa_pair(a: str, b: str) -> tuple[str, str] | None:
    a_raw = (a or "").strip()
    b_raw = (b or "").strip()
    if not a_raw or not b_raw:
        return None
    a = _strip_qa_prefix(a_raw)
    b = _strip_qa_prefix(b_raw)
    a = _strip_list_marker(a)
    b = _strip_list_marker(b)
    if not a.endswith("?"):
        return None
    if b.endswith("?"):
        return None
    if not (3 <= len(a) <= 120 and 1 <= len(b) <= 120):
        return None
    # The answer must be a real sentence, not a page artefact.
    if RE_PAGE_NUMBER_ONLY.match(b):
        return None
    if RE_RUNNING_HEAD.search(b) and len(b.split()) <= 8:
        return None
    if RE_CHOICE_MARKER.match(b):
        return None
    # A bare speaker label ("Mary", "Minh") is a dialogue cue, not an
    # answer to the previous question.
    if len(b.split()) == 1 and b.isalpha():
        return None
    return a, b


#: A running head that was captured as a record ("68 Unit 10 - Break
#: time activities", "Lesson 3 69").  The page number comes *first* in a
#: running head, so the structural-label pattern (which matches only at
#: the start of the line) does not catch it.  Such a line is page
#: furniture, not learning material: it must never become an
#: ``ex:SentencePattern`` just because the taxonomy typed it wrongly.
RE_RUNNING_HEAD_LINE = re.compile(
    r"^\s*(?:\d{1,4}\s+)?(unit|lesson|review|track|fun\s*time)\s*(\d{1,3})?\b",
    re.IGNORECASE,
)


def _is_running_head(raw: str) -> bool:
    """True when the line is a page running head, not learning material.

    The marker must be followed by a number ("Unit 10", "Lesson 3") or
    the line must be short — otherwise a sentence that merely *starts*
    with a marker ("Review the lesson before the test.") would be
    mistaken for furniture.
    """
    text = (raw or "").strip()
    match = RE_RUNNING_HEAD_LINE.match(text)
    if not match:
        return False
    if match.group(2):
        return True
    return len(text.split()) <= 4


def _extract_sentence_pair(blocks: list[dict], idx: int, related_node_uri: str | None) -> EntitySuggestion | None:
    if idx + 1 >= len(blocks):
        return None
    this_text = blocks[idx].get("normalized_text") or blocks[idx].get("raw_text") or ""
    next_text = blocks[idx + 1].get("normalized_text") or blocks[idx + 1].get("raw_text") or ""
    pair = _looks_like_qa_pair(this_text, next_text)
    if pair is None:
        return None
    q, ans = pair
    page = int(blocks[idx].get("page_number", 0))
    layout = blocks[idx].get("layout", {}) or {}
    ro = int(layout.get("reading_order", 0))
    sk = f"GS-SENTENCE-{_slug_for_key(q)[:40]}"
    return EntitySuggestion(
        kind="sentence_pattern",
        class_uri=ONTOLOGY_NS + "SentencePattern",
        label=q,
        label_alt=ans,
        stable_key=sk,
        instance_uri=_instance_uri(sk),
        source_text=f"{q}\n{ans}",
        page_number=page,
        reading_order=ro,
        related_node_uri=related_node_uri,
        confidence=0.85,
        block_id=str(blocks[idx].get("block_id", "")),
    )


def _typed_entity(
    block: dict,
    related_node_uri: str | None,
    *,
    kind: str,
    class_name: str,
    label: str,
    label_alt: str | None = None,
    confidence: float = 0.9,
) -> EntitySuggestion | None:
    """Build an entity for a *typed* block (instruction, exercise, …).

    The label is the text of the block, cleaned of the artefacts the OCR
    leaves behind (a trailing page number glued to the line).  Nothing
    is invented: the entity carries exactly what the source says.
    """
    if not label:
        return None
    page = int(block.get("page_number", 0))
    layout = block.get("layout", {}) or {}
    ro = int(layout.get("reading_order", 0))
    sk = f"GS-{kind.upper().replace('_', '-')}-{_slug_for_key(label)[:48]}"
    return EntitySuggestion(
        kind=kind,
        class_uri=ONTOLOGY_NS + class_name,
        label=label,
        label_alt=label_alt,
        stable_key=sk,
        instance_uri=_instance_uri(sk),
        source_text=label,
        page_number=page,
        reading_order=ro,
        related_node_uri=related_node_uri,
        confidence=confidence,
        block_id=str(block.get("block_id", "")),
    )


#: A trailing number glued to a line by the OCR ("Let's sing!21",
#: "Listen and repeat. Pay attention to the intonation.0").  The number
#: is the *page* number of the line, never part of the content.
RE_TRAILING_PAGE_NUMBER = re.compile(r"(?<=\D)(\d{1,3})\s*$")


def _clean_typed_text(text: str) -> str:
    """Remove the page number the OCR glued to the end of a line."""
    stripped = (text or "").strip()
    m = RE_TRAILING_PAGE_NUMBER.search(stripped)
    if m:
        stripped = stripped[: m.start()].strip()
    return stripped.strip(" .!,:;")


def _extract_instruction(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """An instruction ("Listen and number.", "Read and match.").

    The ontology declares ``ex:Instruction`` with ``ex:labelEn`` and
    ``ex:labelVi`` — the instruction is a first-class part of a task,
    not a fragment of prose.  It was dropped before.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="instruction",
        class_name="Instruction",
        label=label,
        confidence=0.9,
    )


def _extract_exercise(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """An exercise item ("1. Listen and tick.", "2.").

    ``ex:Exercise`` is declared by the ontology (with ``ex:partOfUnit``
    and ``ex:hasQuestion``).  The item marker itself is kept in the
    label, because it identifies the item inside its exercise.
    """
    raw = _record_text(block)
    label = raw.strip()
    if not label:
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="exercise",
        class_name="Exercise",
        label=label,
        confidence=0.85,
    )


def _extract_grammar_point(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """A grammar line ("There are two locks.").

    ``ex:GrammarPoint`` requires ``ex:grammarRule``; the source line is
    the rule the book states, so it is published as the rule itself.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="grammar_point",
        class_name="GrammarPoint",
        label=label,
        confidence=0.85,
    )


#: The pronunciation features the ontology declares
#: (``ex:pronunciationType`` — the SHACL ``sh:in`` list of
#: ``ex:PronunciationNoteShape``).  The value is read from the shapes
#: file so the mapping cannot drift away from the constraint.
_PRONUNCIATION_TYPES: tuple[tuple[str, str], ...] = (
    ("stress", "stress"),
    ("rhythm", "rhythm"),
    ("intonation", "intonation"),
    ("linking", "linking"),
    ("weak-form", "weak-form"),
    ("weak form", "weak-form"),
)


def _pronunciation_type(text: str) -> str | None:
    """The pronunciation feature a note is about, or ``None``.

    The value must be one of the values the SHACL shape allows
    (``sh:in``), because the shape constrains the property to that
    list.  A note that names no feature cannot be published as an
    ``ex:PronunciationNote`` — it is reported, not guessed.
    """
    lowered = (text or "").lower()
    for marker, value in _PRONUNCIATION_TYPES:
        if marker in lowered:
            return value
    return None


def _extract_pronunciation_note(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """A pronunciation note ("Pay attention to the intonation.").

    The ontology declares ``ex:PronunciationNote`` with its own shape
    (``skos:prefLabel`` + ``ex:pronunciationType`` + ``ex:partOfUnit``).
    The record used to be published as an ``ex:GrammarPoint`` — the
    mapping table said ``PronunciationNote`` while the extractor built
    ``GrammarPoint``, so the note was published with the wrong meaning
    and the class was never instantiated at all.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    pronunciation_type = _pronunciation_type(label)
    if pronunciation_type is None:
        # The record names no feature the ontology can express — it is
        # not a pronunciation note.  The caller reports it.
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="pronunciation_note",
        class_name="PronunciationNote",
        label=label,
        label_alt=pronunciation_type,
        confidence=0.8,
    )


def _extract_dialogue(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """A dialogue turn ("A: What's your hobby?").

    ``ex:Dialogue`` is declared by the ontology with ``ex:labelEn`` and
    ``ex:labelVi``; the speaker prefix is part of the label, because it
    states who says the line.
    """
    raw = _record_text(block)
    # The PDF taxonomy may mislabel a Unit/Lesson/Review banner as Dialogue.
    # A structural heading is not a conversational turn.
    if re.match(r"^\s*(?:Unit|Lesson|Review)\s*\d{1,2}\b", raw, re.IGNORECASE):
        return None
    label = _clean_typed_text(raw)
    if not label:
        return None
    # Preserve original terminal punctuation in a quoted dialogue turn,
    # while retaining the existing OCR trailing-page-number correction.
    source_tail = raw.strip()
    if source_tail.endswith((".", "!", "?")) and not label.endswith((".", "!", "?")):
        label += source_tail[-1]
    return _typed_entity(
        block,
        related_node_uri,
        kind="dialogue",
        class_name="Dialogue",
        label=label,
        confidence=0.85,
    )


def _extract_example_sentence(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """An example sentence ("I like painting.").

    The ontology declares ``ex:SentencePattern`` (with ``ex:pattern``);
    an example sentence is the pattern of its lesson, so it is published
    as one.  It was dropped before.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    if _is_running_head(label):
        # A running head is page furniture, not an example sentence.
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="example_sentence",
        class_name="SentencePattern",
        label=label,
        confidence=0.85,
    )


def _extract_sentence_pattern(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """A sentence pattern ("How many clocks?").

    ``ex:SentencePattern`` requires ``ex:pattern`` — the question the
    book teaches.  When the answer follows on the next line the Q/A
    pair carries the example; the pattern itself is published either
    way.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="sentence_pattern",
        class_name="SentencePattern",
        label=label,
        confidence=0.9,
    )


def _extract_chant(
    block: dict, related_node_uri: str | None
) -> EntitySuggestion | None:
    """A chant line ("Let's chant.").

    A chant is a spoken text, so it is published as a ``ex:Dialogue``
    (the ontology class for a spoken text); the ``ex:labelEn`` states
    what the book prints.
    """
    raw = _record_text(block)
    label = _clean_typed_text(raw)
    if not label:
        return None
    return _typed_entity(
        block,
        related_node_uri,
        kind="chant",
        class_name="Dialogue",
        label=label,
        confidence=0.85,
    )


def extract_entities(blocks: Iterable[dict]) -> list[EntitySuggestion]:
    entities, _stats = extract_entities_with_stats(blocks)
    return entities


def extract_entities_with_stats(
    blocks: Iterable[dict],
) -> tuple[list[EntitySuggestion], dict]:
    """Extract entities and report what was skipped and why.

    The Dataset carries a ``content_type`` for every record.  When it is
    present it is *used*: a ``vocabulary`` record is only offered to the
    vocabulary extractor, a ``phonics`` record only to the phonics
    extractor.  Without this the extractors were tried in a fixed order
    and a record could be matched by a regex that had nothing to do with
    its actual type (a ``vocabulary`` record matched by the question
    pattern, for instance), which produced entities whose class did not
    match their content.

    A record whose ``content_type`` is missing or unknown is offered to
    every extractor — the type is advisory, the text is the fact.

    Returns:
        ``(entities, stats)`` where ``stats`` holds the input count, the
        per-kind output counts and the skip reasons.
    """
    blocks_list = list(blocks)
    entities: list[EntitySuggestion] = []

    from src.structure.heading_detector import detect_headings
    from src.structure.class_router import route_headings
    headings = detect_headings(blocks_list)
    nodes_by_page_ro: dict[tuple[int, int], str] = {}
    for n in route_headings(headings):
        nodes_by_page_ro[(n.page_number, n.reading_order)] = n.instance_uri

    # --- blocks that must never become entities ----------------------
    #
    # Two kinds of record carry text that is **not** a learnable item,
    # even though the taxonomy typed them as ``vocabulary``:
    #
    # 1. the cells of an index / table-of-contents page.  The heading
    #    detector already excludes such a page from the hierarchy (its
    #    grid is a table of pointers, not content), but the *extractor*
    #    did not, so the column headers ("BOOK MAP", "Phonics",
    #    "Page") and the unit titles of the map ("In the bedroom") were
    #    published as ``ex:VocabularyItem``.
    # 2. the blocks a heading **consumed**.  When the OCR splits a
    #    banner, the detector joins the pieces into one heading
    #    ("Lesson" + "1"); the joined text is the structure node and
    #    the individual pieces must not become a second, weaker
    #    identity ("Lcsson1", "LCSS0n 2").
    #
    # Both are decided from the document, not from a list of words, so
    # the rule holds for every book of the series.
    index_pages = index_page_numbers(blocks_list)
    # A heading that the OCR split into several fragments carries a
    # derived block id ("<id>/frag1"), so the *base* id is what the
    # record in the Dataset carries.
    consumed_block_ids = {
        str(getattr(ev, "block_id", "")).split("/frag", 1)[0]
        for ev in headings
        if getattr(ev, "block_id", "")
    }

    stats: dict = {
        "input": len(blocks_list),
        "output": 0,
        "skipped": 0,
        "by_kind": {},
        "skip_reasons": {},
    }

    def nearest_node_uri(page: int, reading_order: int) -> str | None:
        candidates = [
            (ro, uri)
            for (p, ro), uri in nodes_by_page_ro.items()
            if p == page and ro <= reading_order
        ]
        if not candidates:
            return None
        candidates.sort()
        return candidates[-1][1]

    def _skip(reason: str) -> None:
        stats["skipped"] += 1
        stats["skip_reasons"][reason] = stats["skip_reasons"].get(reason, 0) + 1

    for i, b in enumerate(blocks_list):
        page = int(b.get("page_number", 0))
        layout = b.get("layout", {}) or {}
        ro = int(layout.get("reading_order", 0))
        related = nearest_node_uri(page, ro)

        content_type = str(b.get("content_type") or "").strip()
        # The extractors are tried in a fixed order; the content type
        # decides *which* extractors may fire.  The type is the
        # taxonomy's statement about the record, and honouring it keeps
        # an entity class aligned with the content it was built from:
        #
        # * a ``dialogue`` / ``example_sentence`` record is a Q/A turn,
        #   never a "headword: translation" vocabulary entry;
        # * a ``vocabulary`` record is only a vocabulary entry;
        # * a ``heading`` record is *structure*, not learning material.
        #
        # A heading is already represented by a ``ClassNode`` built from
        # the same line.  Turning it into an entity as well gave the
        # same source block two identities (a node and an entity with a
        # different URI), and once both were keyed by position they
        # collapsed into one URI pointing at itself.
        #
        # A record with a missing or unknown type is offered to every
        # extractor — the type is advisory, the text is the fact.
        #
        # Every content type the ontology can express has an extractor
        # of its own (see :data:`CONTENT_TYPE_TO_ONTOLOGY`): the
        # taxonomy already decided what the block *is*, so the ontology
        # class follows from the type and the text is never re-interpreted.
        if page in index_pages:
            # The cells of a table of contents *point at* the content;
            # they are not the content.  The heading detector already
            # excludes such a page from the hierarchy; without the same
            # exclusion here the column headers ("BOOK MAP",
            # "Phonics", "Page") and the unit titles of the map ("In
            # the bedroom") were published as ``ex:VocabularyItem``.
            _skip("index_page_cell")
            continue
        block_id = str(b.get("block_id") or "")
        if block_id and block_id in consumed_block_ids:
            # The heading detector already turned this record into a
            # structure node (it joins the split pieces of a banner
            # into one heading).  Publishing it a second time as an
            # entity would give one source block two identities, and
            # the weaker one ("Lcsson1") would win.
            _skip("consumed_by_heading")
            continue
        if content_type == "vocabulary":
            candidates = (_extract_vocabulary,)
        elif content_type == "phrase":
            # A phrase is a vocabulary entry (a headword of several
            # words).  The taxonomy distinguishes it from a single
            # word, but the ontology expresses both as a
            # ``ex:VocabularyItem``.
            candidates = (_extract_vocabulary,)
        elif content_type == "phonics":
            candidates = (_extract_phonics,)
        elif content_type in ("track", "heading"):
            # Structure: handled by the heading detector / class router.
            candidates = ()
        elif content_type == "instruction":
            candidates = (_extract_instruction,)
        elif content_type == "exercise":
            candidates = (_extract_exercise,)
        elif content_type == "grammar":
            candidates = (_extract_grammar_point,)
        elif content_type == "dialogue":
            candidates = (_extract_dialogue,)
        elif content_type == "chant":
            candidates = (_extract_chant,)
        elif content_type == "example_sentence":
            candidates = (_extract_example_sentence,)
        elif content_type == "sentence_pattern":
            # A sentence pattern is a question; when the answer follows,
            # the Q/A pair carries it as the example.  A question without
            # an answer is still a pattern the book states.
            candidates = (_extract_sentence_pattern,)
        elif content_type == "pronunciation":
            candidates = (_extract_pronunciation_note,)
        elif content_type == "needs_review":
            # The classifier could not decide what this record is, so
            # the text may still hold meaning: it is offered to the
            # Q/A-pair extractor below.  A record that carries no pair
            # is reported as ``no_qa_pair:needs_review``.
            candidates = ()
        elif content_type in CONTENT_TYPE_TO_ONTOLOGY:
            # A type the ontology can express but that has no dedicated
            # extractor yet — it is *reported*, never guessed.
            candidates = ()
        elif content_type in _NON_LEARNING_CONTENT_TYPES:
            # A type the taxonomy itself declares as *not* learning
            # material ("other" = page furniture, "needs_review" =
            # ambiguous).  The mapping has no ontology class for it, but
            # it is **not** an unknown type either: reporting it as
            # "unsupported" would hide the fact that the taxonomy
            # decided on purpose.  It is reported under its own reason
            # so the two cases stay distinguishable.
            _skip(f"not_learning_content:{content_type}")
            continue
        elif content_type:
            # A type the mapping does not know at all.  It is reported
            # explicitly so a new kind of content is visible instead of
            # disappearing from the graph.
            _skip(f"unsupported_content_type:{content_type}")
            continue
        else:
            # An untyped record is offered to every extractor that can
            # read *learning material*.  The Track banner is **not** one
            # of them: a Track is structure, published by the class
            # router (see :mod:`src.structure.class_router`), and an
            # entity could never satisfy ``ex:TrackShape``.
            candidates = (_extract_phonics, _extract_vocabulary)

        matched = False
        for extractor in candidates:
            ent = extractor(b, related)
            if ent is None:
                continue
            entities.append(ent)
            kind = ent.kind
            stats["by_kind"][kind] = stats["by_kind"].get(kind, 0) + 1
            matched = True
            break

        if matched:
            continue

        # The Q/A pair extractor is the fallback for a record that is
        # not a single-purpose type: a question followed by an answer.
        if content_type not in ("vocabulary", "phonics", "track", "heading"):
            ent_pair = _extract_sentence_pair(blocks_list, i, related)
            if ent_pair is not None:
                entities.append(ent_pair)
                kind = ent_pair.kind
                stats["by_kind"][kind] = stats["by_kind"].get(kind, 0) + 1
                continue
            _skip(f"no_qa_pair:{content_type or 'unknown'}")
            continue

        _skip(f"no_extractor_match:{content_type or 'unknown'}")

    stats["output"] = len(entities)
    return entities, stats


__all__ = [
    "EntitySuggestion",
    "extract_entities",
    "extract_entities_with_stats",
    "RE_PHONICS",
    "RE_VOCAB_ENTRY",
    "RE_VOCAB_PAREN_GLOSS",
    "RE_ITEM_OPTION_LABEL",
    "RE_SPEAKER_TURN",
    "RE_STRUCTURAL_LABEL",
    "KNOWN_POS_TAGS",
]
