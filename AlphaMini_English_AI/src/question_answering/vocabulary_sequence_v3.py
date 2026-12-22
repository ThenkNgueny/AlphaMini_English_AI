"""Session-grounded vocabulary list, rotation, gloss and pronunciation retrieval.

Not a fixed intent->answer table: a compact front-end to RDF SourceBlocks and
book SHA-verified Wordlist rows. No synthetic meanings or guessed IPA. The
headword->IPA/gloss association is validated against each source cell.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import re
import secrets
from typing import Any, TYPE_CHECKING

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision
from .service import QAResult, QAService
from .source_glossary_v3 import (
    GlossaryRow, normalize_headword, _validated_rows,
    _visually_checked_overrides,
)
from .source_reverse_glossary_v3 import _scoped_rows
from .source_typed_listing_v3 import _SOURCE_GRAPH_RE, _typed_sparql

if TYPE_CHECKING:
    from .service import ConversationContext

_HEAD = re.compile(r"^[a-z][a-z' -]{1,49}$", re.I)


def _checked_sample_headword(row: GlossaryRow) -> str:
    """Keep OCR source identity unchanged; display only the image-checked spelling.

    Some actual Wordlist cells print `active (adj)` or `bug (n)`. The
    parenthetical is POS, not part of the word. Strip it ONLY where a
    SHA/page/SourceBlock/raw-cell locked visual review independently records
    the normalized headword. Never normalize arbitrary OCR candidates.
    """
    from .unit_lexical_facets_v1 import _verified_extra
    _, _, corrected, rejected = _verified_extra(row)
    if rejected:
        return ""
    if corrected:
        return corrected.strip()
    return row.word.strip()

_ITEM = re.compile(r"(?<!\w)(\d{1,2})\s*\\?[.)]\s*(?=[A-Za-z])")
_NUMBER = re.compile(r"(?<!\w)(\d{1,2})\s*(?:từ|từ vựng|words?|vocab)", re.I)
_SAMPLE = re.compile(r"\b(?:lấy|cho|liệt\s*kê|danh\s*sách|tìm|chọn|list|give|show)\b", re.I)
_VOCAB = re.compile(r"(?:\btừ\s*vựng\b|\btừ\b|vocabulary|words?|vocab)", re.I)
_RANDOM = re.compile(r"(?:ngẫu\s*nhiên|random|bất\s*kỳ)", re.I)
_OTHER = re.compile(r"^(?:cho\s+)?(?:từ|các\s+từ|từ\s+vựng|words?)\s+khác(?:\s+(?:đi|nữa|xem))?[.!?]*$", re.I)
_MEANING = re.compile(r"nghĩa|nghia|dịch|translate|meaning|tiếng\s*việt", re.I)
_PRON = re.compile(r"phát\s*âm|phien\s*am|phiên\s*âm|pronunc|pronounc|ipa|cách\s*đọc", re.I)
_LIST_REF = re.compile(
    r"(?:\b\d{1,2}\s*từ\b|các\s+từ|những\s+từ|từ\s+(?:này|đó|trên|vừa)|"
    r"danh\s+sách|those\s+words|these\s+words|all\s+words)", re.I
)
_ELLIPTICAL_FACET = re.compile(
    r"^\s*(?:có\s+)?(?:phát\s*âm|phiên\s*âm|cách\s*đọc|nghĩa)"
    r"(?:\s+(?:là\s*gì|như\s*thế\s*nào|ra\s*sao))?"
    r"\s*[?.!]*$", re.I,
)
_BARE_FACET = re.compile(r"^\s*(?:dịch|dịch\s*nghĩa|lấy\s*nghĩa|nghĩa|nghia|phát\s*âm|phiên\s*âm|ipa|meaning|pronunciation|translate)\s*[?.!]*$", re.I)
# A demonstrative pronoun refers to the most recent grounded discourse
# entity. A plural vocabulary batch can be the referent even though the
# Vietnamese utterance uses singular "nó" (referring to the *list*).
# Only resolve pronouns in a narrow object position, not anywhere in a
# sentence containing an explicit headword or a new Unit/Page.
_BATCH_PRONOUN_REF = re.compile(
    r"(?:\b(?:của|cho|về|of|for)\s+)?"
    r"(?:nó|chúng(?:\s+nó|\s+(?:ấy|đó))?|tụi\s+nó|bọn\s+nó|"
    r"bọn\s+chúng|it|them|these|those)\s*[?!.]*$", re.I
)
_PLURAL_LIST_REF = re.compile(
    r"(?:\b\d{1,2}\s*từ\b|các\s+từ|những\s+từ|danh\s+sách|"
    r"those\s+words|these\s+words|all\s+words)", re.I
)
_REFERENT_IDENTITY = re.compile(
    r"^\s*(?:vậy\s+|thế\s+)?"
    r"(?:nó|chúng(?:\s+nó)?|bọn\s+nó|tụi\s+nó|"
    r"các\s+từ\s+(?:này|đó|ấy)|danh\s+sách\s+(?:này|đó|ấy)|"
    r"it|they|these|those)\s+"
    r"(?:là\s+(?:ai|gì|cái\s+gì|những\s+gì)|"
    r"gồm\s+(?:những\s+)?gì|(?:is|are)\s+(?:who|what))"
    r"(?:\s+vậy)?\s*[?!.]*$", re.I
)
# Grounded discourse identification: the speaker is asking WHICH word(s)
# occurred in the preceding answer, not asking for a new random sample.
# Capture grammatical slots rather than a literal screenshot question.
_WORD_IDENTITY_REF = re.compile(
    r"^\s*(?:(?:vậy|thế|thế thì)\s+)?"
    r"(?:(?:nó|chúng(?:\s+nó)?|đó|đây|"
    r"(?:các|những)\s+từ(?:\s+vựng)?\s+(?:này|đó|ấy|trên)|"
    r"từ\s+(?:này|đó|ấy)|danh\s+sách\s+(?:này|đó))\s+)?"
    r"(?:(?:ở|trong)\s+(?:đây|đó|câu(?:\s+(?:này|đó|trên))?|"
    r"phần\s+này|danh\s+sách(?:\s+này)?)\s+)?"
    r"(?:(?:là|gồm|bao\s+gồm|có)\s+)?"
    r"(?:(?:các|những)\s+)?từ(?:\s+vựng)?\s+(?:nào|gì)"
    r"(?:\s+(?:vậy|thế))?\s*[?!.]*$",
    re.I,
)
_WORD_IDENTITY_EN = re.compile(
    r"^\s*(?:(?:which|what)\s+words?\s+(?:was|were|is|are)\s+"
    r"(?:it|they|those|these|that|this)|"
    r"(?:which|what)\s+words?\s+(?:are|were)\s+(?:in|from)\s+"
    r"(?:the\s+)?(?:previous|last|above)\s+(?:list|answer))"
    r"\s*[?!.]*$", re.I,
)

def _asks_which_previous_words(question: str) -> bool:
    text = " ".join((question or "").strip().split())
    return bool(_WORD_IDENTITY_REF.fullmatch(text)
                or _WORD_IDENTITY_EN.fullmatch(text))

_BOOK_COUNT = re.compile(r"\b([1-8])\s*(?:cuốn|quyển|bộ|sách|books?)\b", re.I)
_FIVE_GRADES = re.compile(
    r"(?:5\s*lớp|năm\s+lớp|12\s*lớp|mười\s+hai\s+lớp|"
    r"(?:tất\s+cả|toàn\s+bộ)\s+(?:các\s+)?(?:lớp|khối)|"
    r"lớp\s*1\s*(?:đến|tới|-)\s*(?:lớp\s*)?(?:5|12)|"
    r"(?:five|twelve|all)\s+grades)", re.I,
)
_MAX_COUNT = 40

# Parse first-letter constraints, not the headword or its answer.
# Allow the common Vietnamese typo "chữu".
_INITIAL_COUNT = re.compile(r"(?<!\w)(\d{1,3})\s*(?:từ|từ vựng|words?|vocab)", re.I)
_INITIAL_LETTER = re.compile(
    r"(?:bắt\s*đầu\s*(?:bằng|với|từ)|"
    r"starts?\s+with|starting\s+with|begins?\s+with|beginning\s+with)"
    r"\s*(?:(?:chữu|chữ|chư|letter)(?:\s+cái)?\s*)?"
    r"[\"'“”‘’]?\s*([a-z])\s*[\"'“”‘’]?(?=\W|$)", re.I,
)
_GRADE_FILTER = re.compile(r"\b(?:lớp|lop|grade)\s*((?:1[0-2]|[1-9]))\b", re.I)
_VOLUME_FILTER = re.compile(r"\b(?:tập|volume|vol)\s*([12])\b", re.I)
# A follow-up may change ONLY the letter while keeping the prior vocabulary
# selection's count and book filters. Do not turn a new standalone letter
# question into a vocabulary query without a verified batch in this session.
_SHORT_LETTER = re.compile(
    r"^\s*(?:(?:còn|đổi\s+sang|chuyển\s+sang|thay\s+bằng|"
    r"cho(?:\s+tôi)?|lấy)\s+)?"
    r"(?:chữu|chữ|chư|ký\s*tự|letter)(?:\s+cái)?\s*"
    r"[\"'“”‘’]?\s*([a-z])\s*[\"'“”‘’]?"
    r"\s*(?:thì\s+sao|nữa|nhé|đi)?\s*[?!.]*$", re.I,
)

@dataclass(frozen=True)
class VocabRequest:
    mode: str  # sample|next|previous|explicit
    count: int
    facet: str  # entry|meaning|pronunciation
    words: tuple[str, ...] = ()
    books_count: int | None = None
    by_grade: bool = False
    initial: str | None = None  # English initial-letter filter
    grade: int | None = None
    volume: int | None = None
    include_source_page: bool = False


def _normal(word: str) -> str:
    return normalize_headword(word)


def _explicit_numbered_words(question: str) -> tuple[str, ...]:
    """Read a numbered subset of word names, including corrections (2,3,5,9).

    Sequence numbers identify source list positions, NOT the requested count.
    A numbered list is grounded only after its words are verified in Fuseki.
    """
    positions = [
        match for match in _ITEM.finditer(question)
        # A PDF citation such as "trang PDF 36. reporter ..." is NOT
        # another numbered vocabulary item.
        if not re.search(
            r"\b(?:PDF|page|trang|Unit|tập)\s*$",
            question[max(0, match.start()-24):match.start()], re.I,
        )
    ]
    if not 2 <= len(positions) <= _MAX_COUNT:
        return ()
    numbers = [int(item.group(1)) for item in positions]
    if any(not 1 <= n <= _MAX_COUNT for n in numbers):
        return ()
    if numbers != sorted(set(numbers)):
        return ()
    words = []
    for i, match in enumerate(positions):
        end = positions[i + 1].start() if i + 1 < len(positions) else len(question)
        chunk = question[match.end():end].strip()
        # Examples: "reporter — —", "teacher — Lớp 5 ...",
        # "garden — — có phát âm là gì". Metadata never becomes a term.
        chunk = re.split(r"\s*[—–]\s*", chunk, maxsplit=1)[0]
        chunk = re.split(
            r"\s+(?:(?:có|cho)\s+)?(?:phát\s*âm|phiên\s*âm|nghĩa|"
            r"pronunciation|meaning|translate)\b",
            chunk, maxsplit=1, flags=re.I,
        )[0]
        chunk = chunk.strip(" ,;.:!?-'\"“”")
        if not _HEAD.fullmatch(chunk):
            return ()
        words.append(_normal(chunk))
    if len(set(words)) != len(words):
        return ()
    return tuple(words)


_INLINE_WORDS_FACET = re.compile(
    r"^\s*(?P<list>[A-Za-z][A-Za-z' ,-]{0,340}?)\s+"
    r"(?:(?:có|cho\s+(?:tôi|mình|tui)|xin)\s+)?"
    r"(?:phát\s*âm|phiên\s*âm|cách\s*đọc|nghĩa|"
    r"pronunciation|ipa|meaning)"
    r"(?:\s+(?:là\s*gì|như\s*thế\s*nào|ra\s*sao|của\s+chúng))?"
    r"\s*[?.!]*$",
    re.I,
)


def _explicit_inline_words(
    question: str, context: ConversationContext | None,
) -> tuple[str, ...]:
    """Parse word-name lists without indices using grammar, never a word table.

    Previously verified multi-word headwords in the session take precedence
    over splitting at whitespace (e.g. 'get up' stays one lexeme).
    A standalone ambiguous two-word phrase without punctuation/context is
    left for the ordinary single-term parser rather than guessed as 2 words.
    """
    match = _INLINE_WORDS_FACET.fullmatch(question)
    if not match:
        return ()
    raw = match.group("list").strip(" ,;-")
    if not re.fullmatch(r"[A-Za-z][A-Za-z' ,;-]*", raw):
        return ()
    chunks = [p.strip().casefold() for p in re.split(r"\s*[,;]\s*", raw) if p.strip()]
    if not chunks:
        return ()
    tokens = []
    for chunk in chunks:
        if not re.fullmatch(r"[a-z][a-z'-]*(?:\s+[a-z][a-z'-]*)*", chunk):
            return ()
        tokens.extend(chunk.split())
    if len(tokens) > _MAX_COUNT:
        return ()
    seen_terms = []
    known = {
        _normal(str(row.get("word", "")))
        for row in (context.lexical_batch if context else [])
        if _SOURCE_GRAPH_RE.fullmatch(str(row.get("graph", "")))
        and _HEAD.fullmatch(str(row.get("word", "")))
    }
    known_tokens = sorted(
        (tuple(term.split()) for term in known if " " in term),
        key=lambda item: -len(item),
    )
    pos = 0
    while pos < len(tokens):
        group = next(
            (item for item in known_tokens
             if tuple(tokens[pos:pos + len(item)]) == item),
            None,
        )
        if group:
            seen_terms.append(" ".join(group))
            pos += len(group)
        else:
            seen_terms.append(tokens[pos])
            pos += 1
    if len(seen_terms) == 2 and "," not in raw and ";" not in raw and not known:
        # Not enough information to distinguish two independent headwords
        # from a single two-word expression.
        return ()
    if not 2 <= len(seen_terms) <= _MAX_COUNT or len(set(seen_terms)) != len(seen_terms):
        return ()
    return tuple(seen_terms)

def parse_vocabulary_request(question: str, context: ConversationContext | None
                             ) -> VocabRequest | None:
    text = " ".join((question or "").strip().split())
    if not text or len(text) > 2400:
        return None
    wants_pron = bool(_PRON.search(text))
    wants_meaning = bool(_MEANING.search(text))
    facet = ("entry" if wants_pron and wants_meaning else
             "pronunciation" if wants_pron else
             "meaning" if wants_meaning else "entry")
    words = _explicit_numbered_words(text) or _explicit_inline_words(text, context)
    if len(words) >= 1 and (_PRON.search(text) or _MEANING.search(text)):
        return VocabRequest("explicit", len(words), facet, words=words)
    # Explicit fresh count + book scope always starts a NEW selection. A
    # previous vocabulary list must not override this turn's new constraints.
    # Leave numeric page requests to the page-specific query handler.
    new_count = _NUMBER.search(text)
    new_grade = _GRADE_FILTER.search(text)
    new_volume = _VOLUME_FILTER.search(text)
    if (new_count and _SAMPLE.search(text) and _VOCAB.search(text)
            and (new_grade or new_volume)
            # A letter-constrained request is a richer sampling operation;
            # do not consume it before the specialized initial-letter parser.
            and not _INITIAL_LETTER.search(text)
            # A Unit ordinal is a strict source scope, not a random
            # dictionary sample from the entire grade. Let typed SourceBlock
            # retrieval validate that Unit and return a provenance error
            # when the Unit is absent in the selected physical volume.
            and not re.search(r"\bunit\s*\d{1,3}\b", text, re.I)
            and not re.search(r"\b(?:trang|page)\s*(?:pdf\s*)?\d+\b", text, re.I)):
        return VocabRequest(
            "sample", int(new_count.group(1)), facet,
            grade=int(new_grade.group(1)) if new_grade else None,
            volume=int(new_volume.group(1)) if new_volume else None,
            include_source_page=bool(re.search(r"\b(?:trang|page)\s*(?:pdf)?\b", text, re.I)),
        )
    if _OTHER.fullmatch(text):
        count = (context.lexical_count or len(context.lexical_batch)
                 if context and context.lexical_batch else 10)
        return VocabRequest(
            "next", count, "entry",
            initial=context.lexical_initial if context else None,
            grade=context.lexical_filter_grade if context else None,
            volume=context.lexical_filter_volume if context else None,
        )
    if context and context.lexical_batch:
        # A referent-identity question should describe the already grounded
        # vocabulary list, not call a dictionary lookup for a person.
        if not context.lexical_term and (_REFERENT_IDENTITY.fullmatch(text)
                                             or _asks_which_previous_words(text)):
            return VocabRequest("referent", len(context.lexical_batch), "entry")
        if wants_pron or wants_meaning:
            plural = bool(_PLURAL_LIST_REF.search(text))
            implicit = bool(
                not context.lexical_term and (
                    _BARE_FACET.fullmatch(text) or
                    _ELLIPTICAL_FACET.fullmatch(text) or
                    _BATCH_PRONOUN_REF.search(text)
                )
            )
            # Explicit singular word reference wins after a newer
            # source-backed one-word lookup; explicit plural always wins.
            if plural or (not context.lexical_term and
                          (_LIST_REF.search(text) or implicit)):
                return VocabRequest("previous", len(context.lexical_batch), facet)
    # A scope-qualified vocabulary request is already handled by existing
    # Unit/Page/Lesson routing. Only unscoped source sampling uses this path.
    if re.search(r"\b(?:unit|lesson|bài\s*\d+|trang|page|review)\b", text, re.I):
        return None
    if re.search(r"bài\s*tập|bai\s*tap|exercises?",text,re.I):
        return None
    # Discourse ellipsis: a new letter replaces only the letter constraint
    # of the most recent grounded vocabulary selection. This must run BEFORE
    # the usual explicit-count/verb checks.
    if context and context.lexical_batch and not context.lexical_term:
        letter_only = (_SHORT_LETTER.fullmatch(text)
                       or _INITIAL_LETTER.fullmatch(text.rstrip(" ?!.")))
        if letter_only:
            return VocabRequest(
                "sample", context.lexical_count or len(context.lexical_batch),
                "entry", initial=letter_only.group(1).lower(),
                grade=context.lexical_filter_grade,
                volume=context.lexical_filter_volume,
            )
    # The query asks for a constrained KG selection, even when count < 10.
    initial = _INITIAL_LETTER.search(text)
    if initial and _VOCAB.search(text):
        if not (_SAMPLE.search(text) or _INITIAL_COUNT.search(text) or
                re.search(r"\b(?:words?|vocab(?:ulary)?)\b", text, re.I)):
            return None
        count_match = _INITIAL_COUNT.search(text)
        grade_match = _GRADE_FILTER.search(text)
        volume_match = _VOLUME_FILTER.search(text)
        return VocabRequest(
            "sample", int(count_match.group(1)) if count_match else 10,
            facet, initial=initial.group(1).lower(),
            grade=int(grade_match.group(1)) if grade_match else None,
            volume=int(volume_match.group(1)) if volume_match else None,
        )
    if not (_SAMPLE.search(text) and _VOCAB.search(text)):
        return None
    if not (_NUMBER.search(text) or _RANDOM.search(text)):
        return None
    # Prevent "10 từ ..." from intercepting 10 uses of an explicit word.
    if re.search(r"\b(?:đặt\s+câu|ví\s+dụ|sentences?\s+using)\b", text, re.I):
        return None
    count_match = _NUMBER.search(text)
    count = int(count_match.group(1)) if count_match else 10
    # Leave normal typed SPARQL 5-item/grade-scoped questions untouched.
    if not _RANDOM.search(text) and count < 10:
        return None
    if (re.search(r"\b(?:lớp|lop|grade)\s*(?:1[0-2]|[1-9])\b",text,re.I)
            and not _FIVE_GRADES.search(text)):
        return None
    if not 1 <= count <= _MAX_COUNT:
        return VocabRequest("sample", count, facet)
    books = _BOOK_COUNT.search(text)
    return VocabRequest(
        "sample", count, facet,
        books_count=int(books.group(1)) if books else None,
        by_grade=bool(_FIVE_GRADES.search(text)),
    )


def _selected_vocab_sources(service: QAService) -> list[tuple[str,int,int]]:
    index = service._graph_index()
    return sorted([
        (g, index.dataset_books[g][0].grade, index.dataset_books[g][0].volume)
        for g in index.dataset_graphs
        if _SOURCE_GRAPH_RE.fullmatch(g) and index.dataset_books.get(g)
        and 1 <= index.dataset_books[g][0].grade <= 12
    ], key=lambda s:(s[1],s[2],s[0]))


def _word_row(row: GlossaryRow) -> dict[str, Any]:
    meaning_fix, ipa_fix, _ = _visually_checked_overrides(row)
    return {
        "word": _normal(_checked_sample_headword(row)),
        "kind": "vocabulary",
        "label": row.word,
        "grade": str(row.grade), "volume": str(row.volume),
        "page": str(row.page), "graph": row.graph_uri,
        "block": row.parts[0][1],
        "pdf": row.pdf,
        "meaning": meaning_fix or row.meaning_ocr or "",
        "pronunciation": ipa_fix or row.ipa_ocr or "",
        "meaning_status": ("source_image_checked" if meaning_fix
                           else "source_ocr_unchecked"),
        "pronunciation_status": ("source_image_checked" if ipa_fix
                                 else "source_ocr_unchecked"),
        "source_type": "verified_glossary_row",
        "source_blocks": [block_id for _,block_id,_ in row.parts],
    }


def _verified_glossary(service: QAService, candidates: list[GlossaryRow]
                       ) -> tuple[dict[tuple[str,int,int], GlossaryRow], str | None]:
    if not candidates:
        return {}, None
    verified, sparql, _ = _validated_rows(service, candidates)
    return {
        (_normal(row.word), row.grade, row.volume): row
        for row in verified
    }, sparql


def _find_terms_in_source(service: QAService, terms: tuple[str,...],
                          sources: list[tuple[str,int,int]]) -> list[dict[str,Any]]:
    """One read-only exact headword query, never a generic pronunciation page."""
    if not terms or not sources:
        return []
    graph_values = " ".join(f"<{g}>" for g,_,_ in sources)
    words = ", ".join(json.dumps(w, ensure_ascii=True) for w in sorted(set(terms)))
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?blockId ?label ?pageNum WHERE {{
 VALUES ?g {{ {graph_values} }}
 GRAPH ?g {{
  ?block a ex:SourceBlock ; ex:sourceBlockId ?blockId ;
     ex:sourceContentType "vocabulary" ;
     ex:labelEn ?label ; ex:partOfPage ?page .
  ?page ex:pageNumber ?pageNum .
  FILTER(LCASE(STR(?label)) IN ({words}))
 }}
}} ORDER BY ?g ?pageNum ?blockId LIMIT 500"""
    index = {g:(grade,volume) for g,grade,volume in sources}
    raw = service._bindings_to_rows(
        service.fuseki.query(query).get("results", {}).get("bindings", []))
    found = []
    for x in raw:
        graph = x.get("g", "")
        word = x.get("label", "").strip().casefold()
        if graph not in index or word not in terms:
            continue
        grade, volume = index[graph]
        found.append({
            "word":word, "label":x["label"],"kind":"vocabulary",
            "grade":str(grade),"volume":str(volume),
            "page":x.get("pageNum",""),"graph":graph,
            "block":x.get("blockId",""),
            "source_type":"exact_vocabulary_source_block",
            "meaning":"","pronunciation":"",
            "meaning_status":"missing","pronunciation_status":"missing",
        })
    return found


def _provenance_query(rows: list[dict[str,Any]]) -> str | None:
    pairs = []
    for row in rows:
        graph, block = str(row.get("graph","")), str(row.get("block",""))
        if _SOURCE_GRAPH_RE.fullmatch(graph) and re.fullmatch(r"d[0-9a-z-]{10,100}",block):
            pairs.append((graph,block))
        for extra in row.get("source_blocks",[])[:5]:
            if re.fullmatch(r"d[0-9a-z-]{10,100}",str(extra)):
                pairs.append((graph,str(extra)))
        gloss_graph=str(row.get("glossary_graph",""))
        if _SOURCE_GRAPH_RE.fullmatch(gloss_graph):
            for extra in row.get("glossary_blocks",[])[:5]:
                if re.fullmatch(r"d[0-9a-z-]{10,100}",str(extra)):
                    pairs.append((gloss_graph,str(extra)))
    values = " ".join(
        f"(<{g}> {json.dumps(b,ensure_ascii=True)})"
        for g,b in sorted(set(pairs))
    )
    if not values:
        return None
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label WHERE {{
 VALUES (?g ?blockId) {{ {values} }}
 GRAPH ?g {{
  ?b a ex:SourceBlock ; ex:sourceBlockId ?blockId ;
    ex:partOfPage ?p ; ex:labelEn ?label .
  ?p ex:pageNumber ?pageNum .
 }}
}} ORDER BY ?g ?pageNum ?blockId"""


def _report_row(row: dict[str,Any], index:int, facet:str) -> str:
    """Short student-facing display; retain provenance and OCR status in rows."""
    fields = [f"{index}. **{row['word']}**"]
    if facet in ("meaning", "entry"):
        fields.append(str(row.get("meaning") or "—"))
    if facet in ("pronunciation", "entry"):
        fields.append(str(row.get("pronunciation") or "—"))
    return " — ".join(fields)


def _choose_glossary_sample(
    glossary: list[GlossaryRow], sources: list[tuple[str,int,int]],
    request: VocabRequest, seen: set[str],
    previous_books: set[tuple[int,int]] | None = None,
) -> list[GlossaryRow]:
    rng = secrets.SystemRandom()
    groups: dict[tuple[int,int],list[GlossaryRow]] = defaultdict(list)
    valid = {(grade,volume) for _,grade,volume in sources}
    for row in glossary:
        term = _normal(_checked_sample_headword(row))
        # Source OCR can produce strings such as /eav./ and unaccented
        # Vietnamese fragments. A populated field is NOT verified content.
        # Sampling must use both PDF/cross-source reviewed corrections;
        # individual lookup routes may still show explicitly labeled drafts.
        checked_meaning, checked_ipa, _ = _visually_checked_overrides(row)
        from .unit_vocab_display_v1 import valid_ipa
        from .unit_student_presentation_v5 import meaningful_gloss
        if ((row.grade,row.volume) not in valid
                or not _HEAD.fullmatch(term)
                or not meaningful_gloss(checked_meaning)
                or not valid_ipa(checked_ipa)
                or term in seen
                or (request.initial is not None and
                    not term.startswith(request.initial))):
            continue
        if previous_books and (row.grade,row.volume) not in previous_books:
            continue
        groups[(row.grade,row.volume)].append(row)
    if not groups:
        return []
    for key in list(groups):
        distinct={}
        for row in groups[key]:
            distinct.setdefault(_normal(_checked_sample_headword(row)),row)
        groups[key]=list(distinct.values())
        rng.shuffle(groups[key])
    if request.initial and not request.by_grade and request.books_count is None:
        # Include every eligible book for rare initials instead of enforcing
        # an artificial per-grade quota.
        selected_books=list(groups)
    elif request.by_grade or (request.books_count is None and len(groups)>=5):
        grade_groups=defaultdict(list)
        for book in groups:
            grade_groups[book[0]].append(book)
        grades=list(sorted(grade_groups))
        if len(grades)>=5:
            selected_books=[rng.choice(grade_groups[g]) for g in grades[:5]]
        else:selected_books=list(groups)
    elif request.books_count:
        keys=list(groups)
        rng.shuffle(keys)
        selected_books=keys[:request.books_count]
    else:
        selected_books=list(groups)
    # For an explicit "5 books", only return data from 5 distinct books.
    if request.books_count and len(selected_books)<request.books_count:
        return []
    rng.shuffle(selected_books)
    selected=[]
    # Round robin: 10 words / 5 books yields two per book.
    while len(selected)<request.count:
        progress=False
        for book in selected_books:
            if len(selected)>=request.count:break
            if groups[book]:
                candidate=groups[book].pop()
                if _normal(_checked_sample_headword(candidate)) not in {_normal(_checked_sample_headword(w)) for w in selected}:
                    selected.append(candidate)
                    progress=True
        if not progress:break
    return selected


def answer_vocabulary_sequence(service: QAService, question: str,
                               request: VocabRequest) -> QAResult:
    entities=link_entities(question)
    if request.mode == "referent":
        # A discourse description is grounded by the validated SourceBlock
        # references stored in THIS session, not by invented definitions.
        batch = [
            row for row in (service.context.lexical_batch if service.context else [])
            if _SOURCE_GRAPH_RE.fullmatch(str(row.get("graph", "")))
            and isinstance(row.get("word"), str)
            and _HEAD.fullmatch(row["word"])
            and re.fullmatch(r"d[0-9a-z-]{10,100}", str(row.get("block", "")))
        ]
        if not batch:
            return QAResult(
                question, IntentDecision("CLARIFICATION_NEEDED", 0.6,
                "discourse referent missing"), entities, None, None, [],
                "Chưa có danh sách từ vựng đã truy xuất để tham chiếu.",
                error="vocabulary_list_reference_missing", context=service.context,
            )
        if _asks_which_previous_words(question):
            # A singular pronoun cannot pick one headword from a multiword
            # selection. Explain that ambiguity, then return ALL grounded
            # entries with their own previously verified English examples.
            ctx = service.context
            lines = [
                ("Trong kết quả vừa rồi có "
                 f"{len(batch)} từ vựng. Từ “nó” chưa chỉ rõ một từ duy nhất:"
                 if len(batch) > 1 else
                 "Từ vựng đang được nhắc đến là:")
            ]
            examples = []
            selected = batch[:20]
            for n, entry in enumerate(selected, 1):
                word = str(entry["word"])
                lines.append(f"{n}. **{word}**")
                match = next((
                    item for item in ctx.sentence_last_rows
                    if str(item.get("word", "")).casefold() == word.casefold()
                    and item.get("sentence_origin") == "source_pdf"
                    and _SOURCE_GRAPH_RE.fullmatch(str(item.get("graph", "")))
                    and re.fullmatch(r"d[0-9a-z-]{10,100}",
                                     str(item.get("block", "")))
                    and isinstance(item.get("display_label"), str)
                    and item.get("display_label")
                ), None)
                if match:
                    lines.append(f"   Câu ví dụ: **{match['display_label']}**")
                    lines.append(
                        f"   Nguồn: Lớp {match['grade']}, tập {match['volume']}, "
                        f"trang PDF {match['page']}.")
                    examples.append(dict(match, translation_vi=""))
            if len(batch) > len(selected):
                lines.append(f"Còn {len(batch) - len(selected)} từ trong danh sách trước.")
            if len(batch) > 1:
                lines.append("Nếu muốn hỏi riêng một từ, hãy nêu tên từ đó.")
            return QAResult(
                question, IntentDecision(
                    "RESOLVE_REFERENCE", 0.99,
                    "source-grounded discourse: previous vocabulary headwords",
                    action="describe", content_type="vocabulary"),
                entities, None, None, selected + examples,
                "\n".join(lines), context=ctx,
            )
        names = ", ".join(str(row["word"]) for row in batch[:10])
        if len(batch) > 10:
            names += ", …"
        return QAResult(
            question, IntentDecision("RESOLVE_REFERENCE", 0.99,
            "grounded discourse entity: vocabulary list", action="describe",
            content_type="vocabulary"),
            entities, None, None, [],
            f"Trong cuộc trò chuyện này, “nó” đang chỉ danh sách "
            f"{len(batch)} từ vựng vừa liệt kê: {names}. "
            "Đây là danh sách từ vựng, không phải một người. "
            "Bạn có thể hỏi nghĩa hoặc phiên âm của các từ đó.",
            context=service.context,
        )
    intent_name={
        "sample":"GET_VOCAB","next":"GET_VOCAB",
        "previous":("GET_VOCAB_PRONUNCIATION" if request.facet=="pronunciation"
                    else "GET_VOCAB_MEANING"),
        "explicit":("GET_VOCAB_PRONUNCIATION" if request.facet=="pronunciation"
                    else "GET_VOCAB_MEANING"),
    }[request.mode]
    intent=IntentDecision(intent_name,0.97,"source-backed lexical list/context",
                          action="lookup",content_type="vocabulary")
    if not 1<=request.count<=_MAX_COUNT:
        return QAResult(question,intent,entities,None,None,[],
                        f"Mỗi lượt chỉ hỗ trợ 1–{_MAX_COUNT} từ vựng.",
                        error="vocabulary_count_limit",context=service.context)
    sources=_selected_vocab_sources(service)
    if request.grade is not None:
        sources=[source for source in sources if source[1]==request.grade]
    if request.volume is not None:
        sources=[source for source in sources if source[2]==request.volume]
    if not sources:
        return QAResult(question,intent,entities,None,None,[],
                        "Không tìm thấy sách Global Success trong Dataset đang chọn.",
                        error="source_scope_not_found",context=service.context)
    ctx=service.context
    rows=[]
    if request.mode == "previous":
        rows=[dict(row) for row in (ctx.lexical_batch if ctx else [])][:request.count]
        # Re-verify every referenced headword against immutable RDF SourceBlocks.
        if not rows:
            return QAResult(question,intent,entities,None,None,[],
                            "Chưa có danh sách từ vựng có nguồn xác minh trong phiên Chat này.",
                            error="vocabulary_list_reference_missing",context=ctx)
        verified=_find_terms_in_source(service,tuple(r["word"] for r in rows),sources)
        trusted={(r["graph"],r["block"]) for r in verified}
        # Verified glossary wordlists might store headword as "other" rather
        # than sourceContentType "vocabulary"; validate those exact blocks below.
        if rows and any(r.get("source_type")=="verified_glossary_row" for r in rows):
            from .source_glossary_v3 import _sparql_for_source_cells
            pairs=[r for r in rows if r.get("source_type")=="verified_glossary_row"]
            # All rows will be checked via the single provenance SELECT after
            # the facet is rehydrated from verified physical wordlist cells.
        valid_pairs={(r["graph"],r["block"]) for r in rows}
        q=_provenance_query(rows)
        if not q:
            return QAResult(question,intent,entities,None,None,[],
                            "Danh sách trước không còn SourceBlock hợp lệ.",
                            error="source_referent_invalid",context=ctx)
        raw=service._bindings_to_rows(service.fuseki.query(q)["results"]["bindings"])
        all_pairs={(r.get("g"),r.get("blockId")) for r in raw}
        rows=[r for r in rows if (r["graph"],r["block"]) in all_pairs]
        # An old GET_VOCAB turn may contain ONLY source words (without
        # Wordlist gloss/IPA); enrich those exact verified terms from the
        # physical Wordlist and check every joined cell against Fuseki.
        if rows and (request.facet == "meaning" or
                     any(not r.get("meaning") or not r.get("pronunciation") for r in rows)):
            glossary,_=_scoped_rows(service,EntityLinkingResult())
            targets={_normal(str(r["word"])) for r in rows}
            options=[r for r in glossary if _normal(r.word) in targets]
            validated,_=_verified_glossary(service,options)
            for row in rows:
                word=_normal(str(row["word"]))
                matches=[v for k,v in validated.items() if k[0]==word]
                if not matches:
                    if request.facet == "meaning":
                        # Do not reuse an old OCR gloss if current Fuseki
                        # SourceBlock verification finds no matching Wordlist.
                        row["meaning"] = ""
                        row["meaning_status"] = "missing_verified_source"
                    continue
                matches.sort(key=lambda v:(
                    0 if (str(v.grade),str(v.volume)) ==
                         (str(row["grade"]),str(row["volume"])) else 1,
                    v.grade,v.volume,v.page,
                ))
                gloss=_word_row(matches[0])
                row.update({name:gloss[name] for name in (
                    "meaning","pronunciation","meaning_status",
                    "pronunciation_status",
                )})
                row["glossary_graph"]=gloss["graph"]
                row["glossary_blocks"]=gloss["source_blocks"]
                row["glossary_source"]=(
                    f"Lớp {gloss['grade']}, tập {gloss['volume']}, "
                    f"trang {gloss['page']}"
                )
    else:
        glossary,_=_scoped_rows(service, EntityLinkingResult())
        if request.mode=="explicit":
            words=request.words
            scoped_sources=sources
            raw_source=_find_terms_in_source(service,words,scoped_sources)
            by_word=defaultdict(list)
            for r in raw_source:
                by_word[_normal(r["word"])].append(r)
            by_gloss=defaultdict(list)
            for r in glossary:
                if _normal(r.word) in words:
                    by_gloss[_normal(r.word)].append(r)
            candidates=[r for v in by_gloss.values() for r in v]
            verified_gloss,_=_verified_glossary(service,candidates)
            for w in words:
                source_matches=by_word.get(w,[])
                # Prefer the user's cited book when it applies to every item.
                m=re.search(r"(?:Lớp|Grade)\s*(\d)\s*,\s*tập\s*(\d)",question,re.I)
                if m and source_matches:
                    same=[r for r in source_matches if r["grade"]==m.group(1) and r["volume"]==m.group(2)]
                    if same:source_matches=same
                source_matches.sort(key=lambda x:(int(x["grade"]),int(x["volume"]),int(x["page"])))
                chosen=dict(source_matches[0]) if source_matches else None
                gloss_options=[r for key,r in verified_gloss.items() if key[0]==w]
                if gloss_options:
                    gloss_options.sort(key=lambda r:(
                        0 if chosen and (r.grade,r.volume)==(int(chosen["grade"]),int(chosen["volume"])) else 1,
                        r.grade,r.volume,r.page
                    ))
                    gloss=_word_row(gloss_options[0])
                    if chosen:
                        chosen.update({k:gloss[k] for k in (
                            "meaning","pronunciation","meaning_status","pronunciation_status"
                        )})
                        chosen["glossary_source"]=f"Lớp {gloss['grade']}, tập {gloss['volume']}, trang {gloss['page']}"
                        chosen["glossary_graph"]=gloss["graph"]
                        chosen["glossary_blocks"]=gloss["source_blocks"]
                    else:
                        chosen=gloss
                if chosen:
                    rows.append(chosen)
                else:
                    # A source-backed spelling proposal is not an asserted
                    # headword. The misspelling has no original SourceBlock.
                    from .source_spelling_v3 import checked_spelling_suggestions
                    scope_glossary = [
                        candidate for candidate in glossary
                        if (request.grade is None or candidate.grade == request.grade)
                        and (request.volume is None or candidate.volume == request.volume)
                    ]
                    proposals = checked_spelling_suggestions(
                        service, w, scope_glossary,
                    )
                    missing = {
                        "word":w,"label":w,"kind":"vocabulary",
                        "grade":"?","volume":"?","page":"?","graph":"","block":"",
                        "meaning":"","pronunciation":"",
                        "meaning_status":"missing","pronunciation_status":"missing",
                        "source_type":"not_found",
                    }
                    if len(proposals) == 1:
                        candidate = proposals[0]
                        missing.update({
                            "suggested_word":candidate["word"],
                            "suggested_pronunciation":candidate["pronunciation"],
                            "suggested_pronunciation_status":
                                candidate["pronunciation_status"],
                            "suggestion_source": (
                                f"Lớp {candidate['grade']}, tập {candidate['volume']}, "
                                f"trang PDF {candidate['page']}"
                            ),
                            "glossary_graph":candidate["graph"],
                            "glossary_blocks":candidate["source_blocks"],
                        })
                    elif proposals:
                        missing["spelling_alternatives"] = [
                            candidate["word"] for candidate in proposals
                        ]
                    rows.append(missing)
        else:
            exclude=set(ctx.lexical_seen if ctx else [])
            oldbooks={
                (int(row["grade"]),int(row["volume"]))
                for row in (ctx.lexical_batch if ctx else [])
                if str(row.get("grade","")).isdigit() and str(row.get("volume","")).isdigit()
            } if request.mode=="next" else None
            chosen=_choose_glossary_sample(
                glossary,sources,request,exclude,
                previous_books=oldbooks if oldbooks and len(oldbooks)>=5 else None
            )
            if request.mode=="next" and len(chosen)<request.count:
                # After exhausting a source set, allow the full 8-book pool
                # minus past selections; do not repeat the same list.
                chosen=_choose_glossary_sample(glossary,sources,request,exclude)
            if chosen:
                ver,_=_verified_glossary(service,chosen)
                rows=[_word_row(row) for row in chosen
                      if (_normal(row.word),row.grade,row.volume) in ver]
    if not rows:
        return QAResult(question,intent,entities,None,None,[],
                        ("Chưa có đủ mục từ đã đối chiếu nghĩa tiếng Việt và IPA "
                         "trong phạm vi yêu cầu. Không sử dụng OCR chưa duyệt "
                         "hay tự lấy từ lớp/sách khác để thay thế."),
                        error="vocabulary_verified_entries_not_found",context=ctx)
    lines=[(f"{len(rows)} từ vựng bắt đầu bằng chữ {request.initial.upper()}:"
            if request.initial else f"{len(rows)} từ vựng:")]
    for i,row in enumerate(rows,1):
        lines.append(_report_row(row,i,request.facet))
        if request.include_source_page and _SOURCE_GRAPH_RE.fullmatch(str(row.get("graph", ""))):
            lines.append(f"   Nguồn: Lớp {row['grade']}, tập {row['volume']}, trang PDF {row['page']}.")
        if request.mode == "explicit" and row.get("suggested_word"):
            lines.append(
                f"   Không thấy đúng từ này. Có phải bạn muốn hỏi "
                f"**{row['suggested_word']}** — "
                f"{row['suggested_pronunciation'] or 'chưa có IPA kiểm chứng'}?"
            )
            lines.append(f"   Nguồn gợi ý: {row['suggestion_source']}.")
            if row.get("suggested_pronunciation_status") == "source_ocr_unchecked":
                lines.append("   IPA gợi ý là OCR chưa đối chiếu PDF.")
            lines.append("   Chưa tự sửa từ đã nhập; hãy xác nhận nếu đúng.")
        elif request.mode == "explicit" and row.get("spelling_alternatives"):
            lines.append(
                "   Có nhiều từ gần chính tả trong Wordlist: "
                + ", ".join(row["spelling_alternatives"])
                + ". Vui lòng xác định từ cần tra."
            )
        if request.mode == "explicit" and request.facet in ("pronunciation", "entry"):
            origin = str(row.get("glossary_source") or "")
            if origin and row.get("pronunciation"):
                lines.append("   Nguồn IPA: " + origin.replace(", trang ", ", trang PDF ") + ".")
            elif not row.get("pronunciation") and not row.get("suggested_word"):
                lines.append("   Chưa khôi phục được phiên âm từ hàng Wordlist có nguồn; không tự suy đoán.")
            if (row.get("pronunciation")
                    and row.get("pronunciation_status") == "source_ocr_unchecked"):
                lines.append("   Lưu ý: bản phiên âm OCR chưa đối chiếu ảnh PDF.")
    valid=[r for r in rows if _SOURCE_GRAPH_RE.fullmatch(str(r.get("graph","")))]
    if ctx is not None and request.mode in ("sample","next","explicit"):
        # Keep only the verified SUGGESTED source pointer, never the typo.
        ctx.lexical_pending_spelling = [
            {"word":str(row["word"]), "suggested_word":str(row["suggested_word"]),
             "graph":str(row["glossary_graph"]),
             "block":str(row["glossary_blocks"][0])}
            for row in rows if row.get("suggested_word")
            and _SOURCE_GRAPH_RE.fullmatch(str(row.get("glossary_graph","")))
            and isinstance(row.get("glossary_blocks"), list)
            and bool(row["glossary_blocks"])
            and re.fullmatch(r"d[0-9a-z-]{10,100}", str(row["glossary_blocks"][0]))
        ][:20]
    if ctx is not None and request.mode in ("sample","next"):
        ctx.lexical_batch=[dict(row) for row in valid[:_MAX_COUNT]]
        ctx.lexical_seen=list(dict.fromkeys([
            *(ctx.lexical_seen or []),
            *(str(row["word"]).casefold() for row in valid)
        ]))[-240:]
        ctx.lexical_term=None
        ctx.lexical_grade=None
        ctx.lexical_volume=None
        ctx.lexical_initial=request.initial
        ctx.lexical_count=request.count
        ctx.lexical_filter_grade=request.grade
        ctx.lexical_filter_volume=request.volume
    if ctx is not None and request.mode in ("previous","explicit"):
        ctx.lexical_batch=[dict(row) for row in valid[:_MAX_COUNT]]
        ctx.lexical_term=None
        if request.mode == "explicit":
            ctx.lexical_count=request.count
            ctx.lexical_initial=None
            ctx.lexical_filter_grade=None
            ctx.lexical_filter_volume=None
    # Source status and partial-coverage diagnostics remain in QAResult metadata.
    query=_provenance_query(valid)
    return QAResult(
        question=question,intent=intent,entities=entities,planned=None,
        sparql_query=query,rows=rows,answer_text="\n".join(lines),
        graphs=sorted({str(r["graph"]) for r in valid}),
        context=ctx,error=None if len(valid)==request.count else "vocabulary_batch_partially_sourced",
    )


def recovered_vocab_referents(evidence: list[dict[str,Any]]
                              ) -> list[dict[str,Any]]:
    """Recover a verified prior listing from DB evidence, never assistant prose."""
    valid=[]
    for item in evidence[:_MAX_COUNT]:
        if not isinstance(item,dict):
            continue
        row=item.get("raw")
        if not isinstance(row,dict):continue
        graph=str(row.get("graph",""))
        block=str(row.get("block") or row.get("source_block_id") or "")
        word=str(row.get("word") or row.get("display_label") or row.get("label") or "").strip().lower()
        if (_SOURCE_GRAPH_RE.fullmatch(graph) and
                re.fullmatch(r"d[0-9a-z-]{10,100}",block) and
                _HEAD.fullmatch(word)):
            valid.append({
                "word":word,"label":word,"kind":"vocabulary",
                "grade":str(row.get("grade","")),
                "volume":str(row.get("volume","")),
                "page":str(row.get("page","")),
                "graph":graph,"block":block,
                "meaning":str(row.get("meaning","")),
                "pronunciation":str(row.get("pronunciation","")),
                "meaning_status":str(row.get("meaning_status","missing")),
                "pronunciation_status":str(row.get("pronunciation_status","missing")),
                "source_type":str(row.get("source_type","exact_vocabulary_source_block")),
            })
    return valid
