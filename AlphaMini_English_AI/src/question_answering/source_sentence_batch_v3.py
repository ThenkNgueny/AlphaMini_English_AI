"""English sentence requests sourced from Global Success RDF SourceBlocks.

The request type (sentence vs vocabulary) is resolved before generic word
sampling. A verified lexical_batch is never replaced on a sentence follow-up.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import json
from pathlib import Path

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_glossary_v3 import _examples_sparql, _source_example_translations, SOURCE_GRAPH_PREFIX
from .source_usage_examples_v3 import _source_sentence
from .source_sentence_quality_v3 import sentence_quality_score, sentence_term_usage_score
from .vocabulary_sequence_v3 import parse_vocabulary_request, answer_vocabulary_sequence

_SENTENCE = re.compile(
    r"(?:\b\d{1,3}\s*(?:câu|cau)\b|\b(?:câu|cau)\s+(?:tiếng\s+anh|ví\s+dụ|có|chứa|dùng|với|về|ve|từ|tu)\b|"
    r"\b(?:english\s+sentences?|sentences?\s+(?:with|using|containing|about|for)|"
    r"\d{1,2}\s+sentences?|example\s+sentences?)\b)", re.I)
_ACTION = re.compile(r"\b(?:đặt|viết|tạo|lấy|tìm|cho|liệt\s+kê|give|find|write|create|list|show)\b", re.I)
_EXCLUDE = re.compile(r"\bcâu\s+hỏi\b|\bmẫu\s+câu\b", re.I)
_COUNT = re.compile(r"(?<!\w)(\d{1,3})\s*(?:câu|cau|(?:(?:English|example|sourced|source-backed)\s+){0,3}sentences?)\b", re.I)
_COUNT_WORD = re.compile(
    r"(?<!\w)(?P<number>một|hai|ba|bốn|năm|one|two|three|four|five)"
    r"\s+(?:(?:sourced|source-backed|english|example|tiếng\s+anh|ví\s+dụ)\s+){0,3}"
    r"(?:câu|sentences?)\b", re.I,
)
_COUNT_VALUES = {
    "một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
}
# Quantifiers such as "mỗi từ lấy 1 câu" count per headword,
# not as a total sentence request. The instruction may follow pasted output.
_PER_WORD_FIRST = re.compile(
    r"(?:mỗi|từng)\s+từ(?:\s+vựng)?\s+"
    r"(?:(?:lấy|cho|tìm|viết|đặt)\s+)?"
    r"(?P<amount>\d{1,2}|một|hai|ba)\s+câu"
    r"(?:\s+(?:có|chứa|dùng|sử\s+dụng)\s+từ\s+(?:đó|này))?"
    r"\s*[?.!]*$", re.I,
)
_PER_WORD_LAST = re.compile(
    r"(?P<amount>\d{1,2}|một|hai|ba)\s+câu\s+(?:cho|với)\s+"
    r"(?:mỗi|từng)\s+từ(?:\s+vựng)?\s*[?.!]*$", re.I,
)


def _per_word_count(text: str) -> int | None:
    match = _PER_WORD_FIRST.search(text[-240:]) or _PER_WORD_LAST.search(text[-240:])
    if match is None:
        return None
    amount = match.group("amount").casefold()
    return int(amount) if amount.isdigit() else {"một": 1, "hai": 2, "ba": 3}[amount]


_WORD_AMOUNT = re.compile(
    r"(?<!\w)(\d{1,2})\s*(?:từ(?:\s+vựng)?|words?|vocab(?:ulary)?)\b", re.I)
_JOIN = re.compile(r"\b(?:và|kèm|cùng|với|and|with|plus)\b", re.I)
_CORRECT = re.compile(r"\b(?:không\s+phải|thay\s+vì|chứ\s+không|"
                      r"chỉ|thôi|sửa|đổi\s+thành|mà)\b", re.I)
_CORRECT_TO = re.compile(
    r"\b(?:mà|thành|sang)\s*(\d{1,2})\s*(?:từ(?:\s+vựng)?|words?)\b", re.I)
_NO_TRANSLATE = re.compile(
    r"\b(?:chưa|không|đừng|khỏi|bỏ|skip|without)\s*"
    r"(?:(?:cần|phần|bản)\s+)*(?:dịch|translation|translate)\b", re.I)
_YES_TRANSLATE = re.compile(
    r"\b(?:dịch|translation|translate)\b", re.I)
_COMBINED = re.compile(
    r"(?:^|\b(?:lấy|cho|liệt\s+kê|chọn|list|give)\s+)"
    r"\s*\d{1,2}\s*(?:từ\s*vựng|words?|vocab(?:ulary)?)\s*(?:và|kèm|and|with)\b", re.I)
_REFERENT = re.compile(
    r"các\s+từ|những\s+từ|từ\s*vựng\s*(?:này|đó|vừa)|"
    r"từ\s*(?:này|đó|trên)|these\s+words|those\s+words", re.I)
_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_WORD = re.compile(r"[a-z][a-z' -]{1,49}\Z", re.I)
_ANY = re.compile("[A-Za-z]")


@dataclass(frozen=True)
class SentenceRequest:
    mode: str
    count: int
    per_word: int | None = None
    target_word: str | None = None
    grade: int | None = None
    volume: int | None = None
    unit: int | None = None
    count_explicit: bool = True


def _explicit_batch_targets(text: str, context) -> list[str]:
    """Detect source-verified headwords explicitly named in a short new turn.

    Exact word boundaries prevent 'teach' from matching 'teacher'. The model
    and the prior list position never decide an explicitly named target.
    """
    if not context or not getattr(context, "lexical_batch", None):
        return []
    present = []
    for item in context.lexical_batch:
        word = str(item.get("word", "")).strip() if isinstance(item, dict) else ""
        if (not _WORD.fullmatch(word) or not _GRAPH.fullmatch(str(item.get("graph", "")))
                or not _BLOCK.fullmatch(str(item.get("block", "")))):
            continue
        if re.search(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", text, re.I):
            if word.casefold() not in {w.casefold() for w in present}:
                present.append(word)
    return present


def parse_sentence_preference(question: str) -> bool | None:
    """Short presentation instruction, not a request for a new word/meaning."""
    text = " ".join((question or "").split())
    if not 1 <= len(text) <= 100 or _COUNT.search(text) or _WORD_AMOUNT.search(text):
        return None
    if _NO_TRANSLATE.search(text):
        return False
    # Positive requests must explicitly concern displaying the previous
    # example-sentence translations, not a new single-word translation.
    if (_YES_TRANSLATE.search(text)
            and re.search(r"\b(?:luôn|thêm|kèm|các\s+câu|câu\s+trên|"
                          r"chúng|những\s+câu|also|them)\b", text, re.I)
            and not re.search(r"\b(?:từ\s+\w+|word\s+\w+)\b", text, re.I)):
        return True
    return None


def primary_request_clause(question: str) -> str:
    """Extract the requested task ahead of a subordinate 'if/not enough' limit.

    This clause is only for intent/trigger assessment. The raw user question
    and its restrictions remain available to the entity and source planners.
    """
    text = " ".join((question or "").split())
    conditional = re.search(r"(?<!\w)(?:nếu|if)\s+", text, re.I)
    if conditional and conditional.start() > 0:
        main = text[:conditional.start()].strip(" \t\r\n.!?;,")
        if main and re.search(
                r"\b(?:lấy|tìm|cho|liệt\s+kê|danh\s+sách|"
                r"đặt|viết|tạo|list|find|give|show|write)\b",
                main, re.I):
            return main
    return text



# A lexical relation does not require an imperative verb or quotation marks.
_NAMED_RELATION = re.compile(
    r"\b(?:câu|cau)(?:\s+(?:mẫu|mau|ví\s+dụ|vi\s+du|tiếng\s+anh|tieng\s+anh)){0,2}"
    r"\s+(?:có|co|chứa|chua|dùng|dung|sử\s+dụng|su\s+dung|với|voi|về|ve|cho)"
    r"\s+(?:(?:(?:cụm|cum)\s+)?(?:từ|tu)(?:\s+(?:vựng|vung))?\s+)?"
    r"|\b(?:câu|cau)\s+(?:từ|tu)\s+"
    r"|\bsentences?\s+(?:with|using|containing|about|for)\s+(?:(?:the\s+)?word\s+)?", re.I)
_NAMED_SUFFIX = re.compile(
    r"\s+(?:(?:(?:trong|thuộc|thuoc|ở|của|cua|of|from|in)\s+)?"
    r"(?:(?:sách|sach|sgk|book)\s+)?"
    r"(?=(?:lớp|lop|khối|khoi|grade|class|unit|lesson|tập|tap|quyển|quyen|volume|trang|page|global\s+success)\s*\d)"
    r"|(?=(?:nhé|nhe|nha|đi|please|với\s+ạ|voi\s+a)\s*[.!?]*$))", re.I)


def _named_relation_target(text: str) -> tuple[bool, str | None]:
    """Resolve the entire target; never silently take the first word."""
    match = _NAMED_RELATION.search(text)
    if not match:
        # Fronted lexical target: "cross đặt 1 câu", "từ cross viết một câu".
        # Match only a short English phrase before a sentence-writing verb.
        front = re.fullmatch(
            r"(?:(?:từ|tu|word)\s+)?[\"']?([A-Za-z][A-Za-z -]{0,39}?)[\"']?\s+"
            r"(?:đặt|dat|viết|viet|lấy|lay|tạo|tao)\s+"
            r"(?:(?:\d+|một|mot|hai|ba)\s+)?(?:câu|cau)(?:\s+(?:nhé|nhe|đi))?[.!?]*",
            text, re.I)
        if front:
            value=" ".join(front.group(1).casefold().split())
            if value not in {"hay","cho","toi","tui","minh","ban"}:
                return True, value
        # Explicit word/quote in a sentence request is a constraint even
        # if its connector is unsupported. Fail closed rather than sample.
        if _SENTENCE.search(text) and re.search(r"\b(?:từ|tu|word)\s+[\"']",text,re.I):
            return True, None
        return False, None
    tail = text[match.end():].strip()
    # "câu có nguồn" specifies provenance, not an English headword.
    if re.match(r"^(?:nguồn|nguon|source|sources|citations?|bằng\s+chứng)\b",tail,re.I):
        return False, None
    quote = re.match(r"^([\"'])\s*(.*?)\s*\1(?=\s|[.!?,;:]|$)", tail)
    if quote:
        value = quote.group(2).strip()
        suffix = tail[quote.end():].strip()
        if suffix and not re.fullmatch(r"[.!?,;:]+", suffix) and not _NAMED_SUFFIX.match(" "+suffix):
            return True, None
    else:
        value = _NAMED_SUFFIX.split(tail, maxsplit=1)[0].strip(" \t.!?,;:")
    value = " ".join(value.casefold().split())
    if not re.fullmatch(r"[a-z][a-z -]{0,39}", value):
        return True, None
    if value in {"nay","do","tren","these","those","this word","that word","it"} and not quote:
        return True, None
    if not quote and re.search(r"\b(?:va|and|or|hoac|hay)\b",value):
        return True, None
    return True, value


def explicitly_creative(question: str) -> bool:
    """Creation must be requested in the original utterance, not inferred by LLM."""
    from .lexical_intent_v3 import normalize_question
    text = normalize_question(primary_request_clause(question))
    verb = r"(?:đặt|dat|viết|viet|tạo|tao|sáng\s+tác|sang\s+tac|write|create|compose|generate)"
    # Quoted vocabulary must not authorize generation.
    text = re.sub(r"""["'][^"']*["']""", "", text)
    if re.search(r"\b(?:không|khong|đừng|dung|chưa|chua|khỏi|khoi|not|never|no|don't|do not)\s+(?:(?:cần|can|tự|tu|phải|phai)\s+)*"+verb+r"\b",text,re.I):
        return False
    # A word such as "write" or "create" after the lexical relation is
    # the target, not an instruction. Only verbs before that relation
    # authorize creation (fronted targets are handled by the parser).
    relation = _NAMED_RELATION.search(text)
    if relation:
        text = text[:relation.start()]
    return bool(re.search(r"\b"+verb+r"\b",text,re.I))


def explicit_sentence_term(text: str) -> str | None:
    """Resolve quoted and unquoted lexical constraints consistently."""
    from .lexical_intent_v3 import normalize_question, parse_lexical_question
    text = normalize_question(primary_request_clause(text))
    matched, term = _named_relation_target(text)
    if matched:
        return term
    if not _SENTENCE.search(text):
        return None
    if not (_ACTION.search(text) or _COUNT.search(text) or _COUNT_WORD.search(text)):
        return None
    lex = parse_lexical_question(text)
    if lex and lex.intent == "GET_WORD_USAGE" and lex.term and not _REFERENT.search(text):
        return lex.term
    return None


def parse_sentence_request(question, context):
    from .lexical_intent_v3 import normalize_question
    text = normalize_question(question)
    if not text or len(text) > 5000:
        return None
    # The main requested output takes precedence over a secondary quantity
    # condition. In particular, "list all Units; if fewer than 10 sentences..."
    # is not a sentence request nor a reference to an old vocabulary batch.
    text = primary_request_clause(text)
    # Story/dialogue requests use source-backed multi-speaker evidence; they
    # must not be reinterpreted as isolated example sentences because a user
    # said "mỗi lớp ... 1 câu chuyện đối thoại".
    from .intent_classifier import classify_intent
    if classify_intent(text).intent == "GET_DIALOGUE":
        return None
    each = _per_word_count(text)
    if each is not None:
        if not 1 <= each <= 20:
            return SentenceRequest("invalid", each, per_word=each)
        fresh = _WORD_AMOUNT.search(text)
        if context and context.lexical_batch and not fresh:
            total = each * len(context.lexical_batch)
            mode = "previous"
        elif fresh and len(text) <= 900 and _ACTION.search(text):
            total = each * int(fresh.group(1))
            mode = "combined"
        else:
            return SentenceRequest("missing", 0, per_word=each)
        return SentenceRequest(
            mode if 1 <= total <= 20 else "invalid", total, per_word=each,
        )
    if len(text) > 900 or _EXCLUDE.search(text):
        return None
    # A query asking where a QUOTED source sentence came from belongs to
    # reverse provenance, not to example-sentence collection. Resolve the
    # more specific existing typed intent before considering this general one.
    from .source_reverse_provenance_v3 import parse_reverse_source_request
    if parse_reverse_source_request(text) is not None:
        return None
    sentences = _SENTENCE.search(text)
    words = _WORD_AMOUNT.search(text)
    # A short correction reuses the VERIFIED previous vocabulary/sentence
    # selection instead of sampling a fresh ten-word list.
    if (not sentences and words and context
            and context.sentence_last_mode in ("corpus", "combined", "previous")
            and _CORRECT.search(text)):
        desired = _CORRECT_TO.search(text)
        count = int(desired.group(1) if desired else words.group(1))
        return SentenceRequest("correct" if 1 <= count <= 20 else "invalid", count)
    relation, relation_term = _named_relation_target(text)
    if not (sentences or relation) or not (_ACTION.search(text) or _REFERENT.search(text)
                              or relation):
        return None
    # A compound request is 'N words ... [and/with] ... sentences',
    # regardless of whether the speaker says 'từ' or 'từ vựng'.
    # A reversed phrase ('10 sentences with these 10 words') is a referent,
    # NOT a fresh vocabulary request.
    compound = bool(
        words and sentences and words.end() <= sentences.start()
        and _JOIN.search(text[words.end():sentences.start()])
    )
    from .lexical_intent_v3 import parse_lexical_question
    lex = parse_lexical_question(text)
    if lex and lex.intent == "GET_WORD_ENTRY" and not compound:
        return None
    named = explicit_sentence_term(text) if not compound else None
    sentence_amount = _COUNT.search(text)
    written_amount = _COUNT_WORD.search(text) if not sentence_amount else None
    count = (int(words.group(1)) if compound else
             int(sentence_amount.group(1)) if sentence_amount else
             _COUNT_VALUES[written_amount.group('number').casefold()] if written_amount else
             1 if named else len(context.lexical_batch) if context and context.lexical_batch else 10)
    if not 1 <= count <= 20:
        return SentenceRequest("invalid", count, target_word=named)
    if (compound and sentence_amount
            and int(sentence_amount.group(1)) != count):
        return SentenceRequest("conflicting", count)
    if compound:
        return SentenceRequest("combined", count)
    if named:
        explicit_count = bool(sentence_amount or written_amount)
        # A bare lexical lookup has no requested quota. Use a bounded
        # retrieval limit, not a requirement to produce that many sentences.
        creative = explicitly_creative(text)
        if not explicit_count and not creative:
            count = 20
        return SentenceRequest("named", count, target_word=named,
                               count_explicit=explicit_count)
    # Reject unresolved lexical constraints, except genuine anaphora.
    if (relation or (re.search(r"""["'][A-Za-z][^"']*["']""",text)
                         and re.search(r"\b(?:từ|tu|word)\b",text,re.I))) and not _REFERENT.search(text):
        return SentenceRequest("missing_term",count)
    # A named headword takes precedence over the plural/anaphoric batch.
    # E.g. 'teacher lấy 2 câu có từ này' targets teacher, not the first
    # two entries of the preceding five-word list.
    explicit = _explicit_batch_targets(text, context)
    if len(explicit) == 1:
        return SentenceRequest("target", count, target_word=explicit[0])
    if len(explicit) > 1:
        return SentenceRequest("ambiguous_target", count)
    if context and context.lexical_batch and not context.lexical_term:
        return SentenceRequest("previous", count)
    if _REFERENT.search(text):
        return SentenceRequest("missing", count)
    # Source-scoped corpus retrieval must preserve each explicit textbook
    # constraint. An omitted scope is not allowed to inherit a random grade.
    extracted = link_entities(text)
    return SentenceRequest(
        "corpus", count,
        grade=extracted.grades[0] if len(extracted.grades) == 1 else None,
        volume=extracted.volumes[0] if len(extracted.volumes) == 1 else None,
        unit=extracted.units[0] if len(extracted.units) == 1 else None,
    )


def _source_books(service):
    index = service._graph_index()
    books = {g: index.dataset_books[g][0] for g in index.dataset_graphs
             if _GRAPH.fullmatch(g) and index.dataset_books.get(g)}
    return sorted(books), books


def _scoped_source_books(service, scope):
    """Constrain sentence corpus to selected PDF SHA and printed Unit pages.

    Unit profiles are derived from source RDF and verified PDF page bounds.
    If a requested Unit cannot be located, fail closed (no fallback to an
    unrelated grade). This is generic for any grade/volume/unit combination.
    """
    graphs, books = _source_books(service)
    if scope is None:
        return graphs, books, None
    graphs = [
        graph for graph in graphs
        if (scope.grade is None or books[graph].grade == scope.grade)
        and (scope.volume is None or books[graph].volume == scope.volume)
    ]
    if scope.unit is None:
        return graphs, books, None
    ranges = []
    root = Path(__file__).resolve().parents[2]
    for graph in graphs:
        sha = graph.rsplit(":", 1)[-1]
        profile_path = (
            root / "data/working/unit_profiles_v1" / sha
            / f"unit-{scope.unit:02d}.json"
        )
        if not profile_path.is_file():
            continue
        profile = json.loads(profile_path.read_text(encoding="utf8"))
        pages = profile.get("pdf_pages") or {}
        start = int(pages.get("start") or 0)
        stop = int(pages.get("exclusive_end") or 0)
        if (profile.get("source_graph") != graph
                or int(profile.get("unit") or 0) != scope.unit
                or not 1 <= start < stop <= 100000):
            continue
        ranges.append((graph, start, stop))
    chosen = {graph for graph, _, _ in ranges}
    return [graph for graph in graphs if graph in chosen], books, ranges


def _sentence_row(found, book, word, matching, seen, translations):
    graph, block = found.get("g", ""), found.get("blockId", "")
    if not _GRAPH.fullmatch(graph) or not _BLOCK.fullmatch(block):
        return None
    raw = found.get("label", "")
    sentence = _source_sentence(raw, matching)
    if (not sentence or sentence.casefold() in seen or
            sentence_term_usage_score(sentence, word) is None):
        return None
    # Some OCR SourceBlocks contain an entire dialogue or repeated phrases.
    # They are not one independent sentence per requested vocabulary word.
    if len(re.findall(r"[.!?]", sentence)) != 1:
        return None
    try:
        page = int(found.get("pageNum", ""))
    except (ValueError, TypeError):
        return None
    if page < 1 or page > 9999:
        return None
    # Only claim the sentence after ranking all verified candidates. Other
    # candidates in this book must not be invalidated by an early weak match.
    return {
        "word": word, "kind": "usage_example", "label": raw,
        "display_label": sentence, "graph": graph, "block": block,
        "page": str(page), "grade": str(book.grade), "volume": str(book.volume),
        "sentence_origin": "source_pdf", "source_type": "verified_source_block",
        "translation_vi": "",  # No translations for example sentences.
    }


def _lookup_source_sentences(service, requested_words, count, *, per_word=1,
                             scope: SentenceRequest | None = None):
    graphs, books, page_ranges = _scoped_source_books(service, scope)
    if not graphs:
        return [], list(requested_words or []), None
    seen, rows, missing = set(), [], []
    translations = {}  # Sentence translations are permanently disabled.
    first_query = None
    if requested_words is None:
        # Scope the RDF query to the requested Unit's physical PDF pages.
        query = _examples_sparql(
            "", graphs, max_candidates=500, page_ranges=page_ranges,
            include_other_sentence_sources=(scope is not None and scope.unit is not None),
        )
        raw = service.fuseki.query(query)
        candidates = service._bindings_to_rows(raw.get("results", {}).get("bindings", []))
        ranks = {}
        explicitly_scoped = scope is not None and scope.unit is not None and len(graphs) == 1
        if explicitly_scoped:
            graph = graphs[0]
            book = books[graph]
            path = (Path(__file__).resolve().parents[2] / "data/working/unit_profiles_v1"
                    / graph.rsplit(":", 1)[-1] / f"unit-{scope.unit:02d}.json")
            try:
                profile = json.loads(path.read_text(encoding="utf8"))
                if (profile.get("source_graph") == graph
                        and profile.get("grade") == book.grade
                        and profile.get("volume") == book.volume
                        and profile.get("unit") == scope.unit):
                    for rank, ex in enumerate(profile.get("language_examples", [])):
                        if ex.get("status") != "source_verbatim":
                            continue
                        for ref in ex.get("evidence", []):
                            if ref.get("graph") == graph:
                                key = (graph, str(ref.get("page")), ref.get("block"),
                                       str(ex.get("text") or "").strip())
                                ranks.setdefault(key, rank)
            except (OSError, ValueError, KeyError, TypeError):
                pass  # No inferred answer if a ranked profile is unavailable.
        ranked_rows = []
        # A source paragraph can contain a complete printed sentence plus
        # other dialogue. Extract only exact verbatim spans from its SAME
        # verified SourceBlock; never join blocks, correct OCR or invent text.
        if explicitly_scoped:
            from .source_sentence_fallback_v3 import verified_sentence_spans
            from .source_reviewed_pattern_v1 import verified_pattern,records as reviewed_patterns
            from src.rag.kb_adapter import KBDataReader
            reader=KBDataReader()
            # Editorial source review chooses a reusable textbook example;
            # it only takes priority in an unconstrained, scoped one-sentence
            # retrieval, and never substitutes a word-specific or creative answer.
            reviewed_keys={(x.get("source_sha256"),x.get("unit"),str(x.get("page")),x.get("block_id")) for x in reviewed_patterns() if isinstance(x,dict)} if count==1 else set()
        else:
            reviewed_keys=set()
        for index, candidate in enumerate(candidates):
            graph = candidate.get("g", "")
            if graph not in books:
                continue
            original = str(candidate.get("label") or "")
            source_rows = []
            key=(graph.rsplit(":",1)[-1],scope.unit if scope else None,str(candidate.get("pageNum")),candidate.get("blockId"))
            if explicitly_scoped and key in reviewed_keys:
                registered=reader.registered_source(books[graph].grade,books[graph].volume)
                review=verified_pattern(reader,registered,scope.unit,candidate.get("pageNum"),candidate.get("blockId"),original)
                if review and original.casefold() not in seen:
                    # The exact raw RDF text is returned unchanged, not the
                    # pronoun-expanded text used to check syntactic completeness.
                    reviewed_row={"word":"","kind":"usage_example","label":original,"display_label":original,
                        "graph":graph,"block":candidate["blockId"],"page":str(candidate["pageNum"]),
                        "grade":str(registered.grade),"volume":str(registered.volume),"unit_number":str(scope.unit),
                        "sentence_origin":"source_pdf","source_type":"verified_source_block","translation_vi":"",
                        "sentence_form":review["form"],"pattern_provenance":review["provenance"]}
                    ranked_rows.append((-1,index,reviewed_row))
            row = _sentence_row(candidate, books[graph], "", _ANY, seen, translations)
            if row:
                source_rows.append(row)
            if explicitly_scoped:
                for span in verified_sentence_spans(original, _ANY):
                    if row and span == row.get("display_label"):
                        continue
                    fragment = _sentence_row(
                        dict(candidate, label=span), books[graph], "", _ANY, seen, translations)
                    if fragment is None or span not in original:
                        continue
                    fragment["label"] = original
                    fragment["source_fragment_of_block"] = True
                    source_rows.append(fragment)
            for item in source_rows:
                # Profile preference is only a rank, not new evidence: the
                # answer and its provenance still come from this RDF query.
                key = (graph, str(candidate.get("pageNum")), candidate.get("blockId"),
                       item["display_label"].strip())
                ranked_rows.append((ranks.get(key, len(ranks) + 1), index, item))
        if explicitly_scoped:
            ranked_rows.sort(key=lambda item: (item[0], item[1]))
        for _, _, row in ranked_rows:
            key = row["display_label"].casefold()
            if key in seen:
                continue
            rows.append(row)
            seen.add(key)
            if len(rows) >= count:
                break
        return rows, [], query
    words = requested_words
    for item in words[:count]:
        word = str(item.get("word", "")).casefold().strip() if item else ""
        if item and (not _WORD.fullmatch(word)
                     or item.get("graph") not in books
                     or not _BLOCK.fullmatch(str(item.get("block", "")))):
            missing.append(word or "[không hợp lệ]")
            continue
        query = _examples_sparql(word, graphs, max_candidates=500 if not item else 120)
        first_query = first_query or query
        result = service.fuseki.query(query)
        candidates = service._bindings_to_rows(result.get("results", {}).get("bindings", []))
        if item:
            # Look in the word's own book first; other verified books remain valid.
            candidates.sort(key=lambda r: (0 if r.get("g") == item["graph"] else 1,
                                           int(r.get("pageNum", "0")) if str(r.get("pageNum", "")).isdigit() else 9999))
        matcher = (re.compile(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", re.I)
                   if item else _ANY)
        ranked = []
        for candidate in candidates:
            graph = candidate.get("g", "")
            if graph not in books:
                continue
            row = _sentence_row(candidate, books[graph], word, matcher, seen, translations)
            if not row:
                continue
            score = sentence_term_usage_score(row["display_label"], word)
            if score is None:
                continue
            rank = (score, int(graph == item["graph"]), -int(row["page"]))
            ranked.append((rank, row))
        if len(ranked) < per_word:
            # Some COMPLETE source sentences are in sentence_pattern, other or
            # exercise blocks. Only take verbatim, punctuation-complete spans
            # from the same SHA-scoped RDF SourceBlock; never synthesize.
            from .source_sentence_fallback_v3 import source_candidate_fragments
            extended = source_candidate_fragments(service, graphs, word)
            for candidate in extended:
                graph = candidate.get("g", "")
                if graph not in books:
                    continue
                row = _sentence_row(candidate, books[graph], word, matcher, seen, translations)
                if not row:
                    continue
                row["label"] = candidate["source_label"]
                row["source_fragment_of_block"] = True
                score = sentence_term_usage_score(row["display_label"], word)
                if score is None:
                    continue
                rank = (score, int(graph == item["graph"]), -int(row["page"]))
                ranked.append((rank, row))
        taken = 0
        for _, candidate in sorted(ranked, key=lambda pair: pair[0], reverse=True):
            sentence_key = candidate["display_label"].casefold()
            if sentence_key in seen:
                continue
            rows.append(candidate)
            seen.add(sentence_key)
            taken += 1
            if taken >= per_word:
                break
        if taken < per_word:
            missing.append(word)
    return rows, missing, first_query


def _sentence_lines(rows, count, include_translation=False):
    """English examples are NEVER translated: only verified text and provenance.

    The argument stays for compatibility with earlier callers, but it does
    not enable machine, manual, or fallback sentence translations.
    """
    lines = [f"Tìm thấy {len(rows)}/{count} câu tiếng Anh có nguồn Global Success:"]
    for n, row in enumerate(rows, 1):
        title = f" ({row['word']})" if row.get("word") else ""
        lines.append(f"{n}.{title} **{row['display_label']}**")
        lines.append(f"   Nguồn: Lớp {row['grade']}, tập {row['volume']}, trang PDF {row['page']}.")
    return lines


def _vocabulary_lines(words, show_translation=False):
    from .vocabulary_sequence_v3 import _report_row
    if show_translation:
        return ([f"{len(words)} từ vựng có nguồn:"]
                + [_report_row(row, n, "entry") for n, row in enumerate(words, 1)])
    return [f"{len(words)} từ vựng:"] + [
        f"{n}. **{row['word']}**" for n, row in enumerate(words, 1)
    ]


def answer_sentence_preference(service, question, enabled):
    """Change a presentation preference, re-rendering only verified source."""
    ctx = service.context
    ctx.sentence_include_translation = False
    rows = [dict(row, translation_vi="") for row in ctx.sentence_last_rows[:20]]
    ctx.sentence_last_rows = rows
    prefix = ("AlphaMini không dịch câu tiếng Anh. Để tra nghĩa từ vựng, hãy hỏi "
              "“Dịch nghĩa các từ vựng này”; nghĩa sẽ được truy xuất từ Fuseki."
              if enabled else
              "Các câu ví dụ chỉ hiển thị tiếng Anh và nguồn sách, không có bản dịch.")
    if rows:
        segments = [prefix]
        if ctx.sentence_last_mode == "combined" and ctx.lexical_batch:
            grounded_words = [
                w for w in ctx.lexical_batch
                if any(w.get("word") == x.get("word") for x in rows)
            ]
            if grounded_words:
                segments.append("\n".join(
                    _vocabulary_lines(grounded_words, False)))
        segments.append("\n".join(_sentence_lines(rows, len(rows))))
        text = "\n\n".join(segments)
    else:
        text = prefix
    return _answer(service, question, SentenceRequest("preference", len(rows)),
                   rows, text)


def _answer(service, question, request, rows, text, error=None, query=None):
    return QAResult(
        question=question,
        intent=IntentDecision(
            "SET_SENTENCE_PRESENTATION" if request.mode == "preference"
            else "GET_VOCAB_AND_SENTENCES" if request.mode in ("combined", "correct")
            else "GET_ENGLISH_SENTENCES",
            .98, "sentence output / source-backed batch",
            action="list", content_type="example_sentence"),
        entities=link_entities(question), planned=None, sparql_query=query,
        rows=rows, answer_text=text, error=error, context=service.context,
        graphs=sorted({r["graph"] for r in rows if r.get("graph")}),
    )


def answer_sentence_request(service, question, request):
    ctx = service.context
    if _NO_TRANSLATE.search(question):
        ctx.sentence_include_translation = False
    if request.mode == "named":
        from .source_usage_examples_v3 import answer_word_usage
        entities = link_entities(question)
        entities.requested_count = request.count
        result = answer_word_usage(service, question, term=request.target_word,
            intent=IntentDecision("GET_ENGLISH_SENTENCES", .99, "explicit lexical constraint",
                                  action="list", content_type="example_sentence"),
            entities=entities, ignore_context=True,
            count_explicit=request.count_explicit)
        if result.rows:
            ctx.sentence_last_mode = "named"
            ctx.sentence_last_rows = [dict(r) for r in result.rows[:20]]
        return result
    if request.mode == "missing_term":
        return _answer(service, question, request, [],
                       "Hãy nêu rõ từ hoặc cụm từ tiếng Anh cần tìm trong câu.",
                       error="sentence_target_missing")
    if request.mode == "invalid":
        return _answer(service, question, request, [], "Tối đa 20 câu có nguồn mỗi lượt.",
                       error="sentence_count_limit")
    if request.mode == "conflicting":
        return _answer(service, question, request, [],
                       "Bạn đang yêu cầu số từ và số câu khác nhau. "
                       "Hãy chọn cùng số lượng để có đúng một câu nguồn cho mỗi từ.",
                       error="inconsistent_word_sentence_count")
    if request.mode == "missing":
        return _answer(service, question, request, [],
                       "Chưa có danh sách từ vựng có nguồn trong phiên Chat này.",
                       error="vocabulary_list_reference_missing")
    if request.mode == "ambiguous_target":
        return _answer(service, question, request, [],
                       "Bạn nêu nhiều từ khác nhau. Hãy chọn một từ cụ thể để lấy câu nguồn.",
                       error="multiple_explicit_sentence_targets")

    if request.mode == "correct":
        # Fix the COUNT of the previous verified paired list without silently
        # drawing fresh random vocabulary. Never trust previous assistant prose.
        old_words = list(ctx.lexical_batch)
        old_sentences = [dict(row, translation_vi="") for row in ctx.sentence_last_rows]
        wanted = request.count
        if (ctx.sentence_last_mode == "combined"
                and len(old_words) >= wanted and len(old_sentences) >= wanted
                and all(str(w.get("word", "")).casefold() ==
                        str(s.get("word", "")).casefold()
                        for w, s in zip(old_words[:wanted], old_sentences[:wanted]))):
            chosen, examples = old_words[:wanted], old_sentences[:wanted]
            ctx.lexical_batch = chosen
            ctx.lexical_count = wanted
            ctx.sentence_last_rows = examples
            ctx.sentence_last_mode = "combined"
            text = "\n".join(
                _vocabulary_lines(chosen, False))
            text += "\n\n" + "\n".join(
                _sentence_lines(examples, wanted))
            return _answer(service, question, request, chosen + examples, text)
        # A standalone corpus sentence list had no verified vocabulary batch,
        # so the correction must obtain a NEW verified paired list from the KB.
        request = SentenceRequest("combined", wanted)

    vocabulary = None
    if request.mode == "combined":
        vocab_request = parse_vocabulary_request(question, service.context)
        if not vocab_request or vocab_request.mode not in ("sample", "next"):
            # A short '5 từ và câu ...' still expresses a complete semantic
            # selection: number of source-backed headwords + one source
            # sentence for each. Existing vocabulary parsing intentionally
            # sends some <10-word requests to other query paths.
            from .vocabulary_sequence_v3 import VocabRequest, _INITIAL_LETTER
            extracted = link_entities(question)
            initial = _INITIAL_LETTER.search(question)
            vocab_request = VocabRequest(
                "sample", request.count, "entry",
                initial=initial.group(1).lower() if initial else None,
                grade=extracted.grades[0] if len(extracted.grades) == 1 else None,
                volume=extracted.volumes[0] if len(extracted.volumes) == 1 else None,
            )
        else:
            from dataclasses import replace
            vocab_request = replace(vocab_request, count=request.count)
        vocabulary = answer_vocabulary_sequence(service, question, vocab_request)
        if not vocabulary.rows:
            return vocabulary

    batch = list(service.context.lexical_batch) if service.context else []
    if request.mode != "corpus" and not batch:
        return _answer(service, question, request, [],
                       "Không tìm thấy danh sách từ vựng đã xác minh của phiên này.",
                       error="vocabulary_list_reference_missing")
    words = None if request.mode == "corpus" else batch
    if request.mode == "target":
        # Resolve only the source-backed headword explicitly named THIS turn.
        # Keep the full remembered vocabulary batch intact for later requests.
        selected = [item for item in batch
                    if str(item.get("word", "")).casefold() ==
                    str(request.target_word or "").casefold()]
        if len(selected) != 1:
            return _answer(service, question, request, [],
                           "Từ được yêu cầu không còn là mục từ đã xác minh trong phiên.",
                           error="explicit_sentence_target_unverified")
        examples, missing, query = _lookup_source_sentences(
            service, selected, request.count, per_word=request.count)
    elif request.mode == "corpus":
        examples, missing, query = _lookup_source_sentences(
            service, None, request.count, scope=request)
    elif request.per_word is None:
        examples, missing, query = _lookup_source_sentences(
            service, words, request.count,
            )
    else:
        examples, missing, query = _lookup_source_sentences(
            service, words, request.count, per_word=request.per_word)
    if vocabulary and len(examples) < request.count:
        # For a NEW combined request only, sample additional verified words
        # until we have an actual sentence for each chosen headword. Never
        # perform this replacement for a follow-up referring to existing words.
        from dataclasses import replace
        from .vocabulary_sequence_v3 import _report_row
        original_batch = [dict(row) for row in batch]
        original_seen = list(service.context.lexical_seen)
        candidates = list(vocabulary.rows)
        paired = []
        seen_sentences = set()
        for example in examples:
            if example["display_label"].casefold() not in seen_sentences:
                word = next((row for row in candidates if row.get("word") == example["word"]), None)
                if word:
                    paired.append((word, example))
                    seen_sentences.add(example["display_label"].casefold())
        for _ in range(3):
            if len(paired) >= request.count:
                break
            extra_req = replace(vocab_request, mode="next", count=request.count)
            extra = answer_vocabulary_sequence(service, question, extra_req)
            if not extra.rows:
                break
            fresh, _, _ = _lookup_source_sentences(service, extra.rows, len(extra.rows))
            for example in fresh:
                if example["display_label"].casefold() in seen_sentences:
                    continue
                matched_word = next((r for r in extra.rows if r.get("word") == example["word"]), None)
                if matched_word:
                    paired.append((matched_word, example))
                    seen_sentences.add(example["display_label"].casefold())
        if len(paired) >= request.count:
            paired = paired[:request.count]
            chosen = [dict(word) for word, _ in paired]
            examples = [sentence for _, sentence in paired]
            vocabulary.rows = chosen
            vocabulary.answer_text = "\n".join(
                [f"{len(chosen)} từ vựng có ví dụ xác minh từ sách:"]
                + [_report_row(row, n, "entry") for n, row in enumerate(chosen, 1)]
            )
            service.context.lexical_batch = chosen
            service.context.lexical_count = len(chosen)
            missing = []
        else:
            # Incomplete coverage cannot silently replace the user's list.
            service.context.lexical_batch = original_batch
            service.context.lexical_seen = original_seen
            service.context.lexical_count = len(original_batch)
    lines = _sentence_lines(examples, request.count)
    suggested_examples = []
    if (request.mode == "previous" and request.per_word is not None
            and ctx and ctx.lexical_pending_spelling):
        # A misspelled entry is NOT a verified lexical target. Offer one
        # separate, source-backed example for the proposed word, explicitly
        # marked tentative. Never silently count it among confirmed results.
        for proposed in ctx.lexical_pending_spelling[:20]:
            original = str(proposed.get("word", ""))
            corrected = str(proposed.get("suggested_word", ""))
            graph = str(proposed.get("graph", ""))
            block = str(proposed.get("block", ""))
            if (not _WORD.fullmatch(original)
                    or not _WORD.fullmatch(corrected)
                    or not _GRAPH.fullmatch(graph)
                    or not _BLOCK.fullmatch(block)):
                continue
            possible, _, _ = _lookup_source_sentences(
                service, [{
                    "word":corrected, "graph":graph, "block":block,
                }], request.per_word, per_word=request.per_word)
            lines.append(
                f"Trong danh sách trước, **{original}** chưa phải mục từ "
                f"được xác minh. Có phải bạn muốn hỏi **{corrected}**?"
            )
            if possible:
                for i, item in enumerate(possible, 1):
                    lines.append(
                        f"   Câu gợi ý {i} (chưa xác nhận từ): "
                        f"**{item['display_label']}**"
                    )
                    lines.append(
                        f"   Nguồn: Lớp {item['grade']}, tập {item['volume']}, "
                        f"trang PDF {item['page']}."
                    )
                    suggested_examples.append(dict(
                        item, kind="usage_example_suggestion",
                        requested_word=original, is_confirmed=False,
                    ))
            else:
                lines.append(
                    f"   Chưa tìm thấy câu hoàn chỉnh có nguồn cho từ gợi ý "
                    f"**{corrected}**."
                )
    if missing:
        lines.append("Chưa có câu nguồn hoàn chỉnh cho: " + ", ".join(missing) + ".")
    if request.mode != "corpus" and len(batch) < request.count:
        lines.append(f"Phiên chỉ có {len(batch)} từ nguồn, không tự lấy từ mới.")
    if len(examples) < request.count:
        lines.append("Không tự bịa câu hay gắn nguồn giả để đủ số lượng.")
    if request.mode == "corpus":
        lines.append("Các câu trên được trích từ sách, không phải câu mới do AI tự sáng tác.")
    text = "\n".join(lines)
    if vocabulary:
        # The old sampling display includes OCR-derived Vietnamese meanings.
        # Respect the user's explicit 'no translations' preference throughout
        # the combined answer, not just in the sentence section.
        # Vietnamese glossary meanings are shown ONLY when explicitly
        # requested; sentence translation is never shown in any mode.
        show_word_meaning = bool(
            re.search(r"\b(?:dịch|nghĩa|meaning|translate)\b", question, re.I)
            and re.search(r"\b(?:từ|vựng|word|vocab)\b", question, re.I)
            and not _NO_TRANSLATE.search(question)
        )
        word_lines = _vocabulary_lines(vocabulary.rows, show_word_meaning)
        text = "\n".join(word_lines) + "\n\n" + text
    if examples:
        ctx.sentence_last_mode = "combined" if vocabulary else request.mode
        ctx.sentence_last_rows = [dict(row) for row in examples[:20]]
    return _answer(service, question, request,
                   (list(vocabulary.rows) if vocabulary else []) + examples + suggested_examples,
                   text, error=None if len(examples)==request.count else "source_sentences_partial",
                   query=query)
