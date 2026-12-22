"""Reverse source provenance for quoted textbook content.

Natural-language -> quoted/elliptical evidence target -> Fuseki SourceBlock ->
physical Book/Page/Block. This is a retrieval operation, not a hardcoded
question->answer, a vocabulary meaning lookup or a guessed answer key.

The entire lookup is read-only, restricted to the current QA service's indexed
physical SHA-256 source graphs, with exact original block readback. Approximate
OCR matches must be described as approximate; never silently correct the PDF.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
import unicodedata
from typing import Any

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .lexical_intent_v3 import normalize_question
from .service import QAResult, QAService
from .source_typed_listing_v3 import _SOURCE_GRAPH_RE

_LOCATION = re.compile(
    r"(?:ở\s+đâu|trang\s+nào|nằm\s+(?:ở|trong)|"
    r"có\s+(?:ở|trong)\s+(?:sách|bài|unit|lớp|trang)\s+nào|"
    r"ở\s+(?:sách|bài|unit|trang)\s+nào|"
    r"thuộc\s+(?:sách|bài|unit|lớp)|"
    r"được\s+lấy\s+(?:từ|ở|trong|đâu)|lấy\s+(?:ở|từ)\s+đâu|"
    r"được\s+trích|trích\s+(?:từ|ở|đâu)|nguồn\s+(?:gốc|của|ở|từ)|"
    r"xuất\s+hiện|tìm\s+nguồn|tra\s+ngược|truy\s+vấn\s+ngược|"
    r"which\s+(?:book|page|unit|lesson)|where\s+(?:is|does|did|can)|"
    r"pdf\s+page|source\s*block|khối\s+nguồn|khoi\s+nguon|"
    r"source\s+(?:of|for)|come\s+from|taken\s+from|found\s+in|appear\s+in)",
    re.I,
)
_KIND = re.compile(
    r"(?:câu(?:\s+tiếng\s+anh|\s+trên|\s+này|\s+đó|\s+hỏi)?|"
    r"từ(?:\s+vựng)?|mẫu\s+câu|ngữ\s+pháp|cấu\s+trúc|"
    r"bài\s+tập|hoạt\s+động|đoạn\s+văn|"
    r"sentence|phrase|word|vocabulary|grammar|pattern|exercise|passage)",
    re.I,
)
_ANAPHORA = re.compile(
    r"\b(?:câu|bài|bài\s+tập|mẫu\s+câu|từ|ngữ\s+pháp)\s+"
    r"(?:trên|này|đó|vừa\s+nêu|vừa\s+hiển\s+thị)|"
    r"\b(?:this|that|previous|above)\s+(?:sentence|exercise|word|example|pattern)\b|"
    r"^\s*(?:nó|câu\s+đó|bài\s+đó|ở\s+đâu|trang\s+nào)\s*[?.!]*$",
    re.I,
)
_QUOTED = re.compile(r'"([^"\n]{2,300})"')
# The closing single quote must not be an apostrophe inside a contraction
# (e.g. 'What's your name?').
_SINGLE_QUOTED = re.compile(r"(?<!\w)'(.{3,230}?)'(?!\w)")
_SOURCE_TYPE = {
    "vocabulary": "từ vựng",
    "grammar": "ngữ pháp trích từ nguồn",
    "sentence_pattern": "mẫu câu",
    "example_sentence": "câu ví dụ",
    "exercise": "nội dung bài tập",
    "instruction": "chỉ dẫn hoạt động",
    "dialogue": "hội thoại",
    "heading": "tiêu đề/chỉ dẫn",
}
_MAX_MATCHES = 15
_MAX_RESULT_ROWS = 800


@dataclass(frozen=True)
class ReverseSourceRequest:
    text: str | None
    relative: bool = False
    exercise_index: int | None = None


def parse_reverse_source_request(question: str) -> ReverseSourceRequest | None:
    """Resolve the *operation* and quoted value, not book-specific fixtures."""
    q = normalize_question(question)
    if not q or len(q) > 1200 or not _LOCATION.search(q):
        return None
    # 'Do the occurrences of word "book" have the same meaning?' is a
    # Word Sense comparison, NOT a request to locate the quoted text.
    # Preserve dictionary/IPA/meaning/usage semantics before source routing.
    from .lexical_intent_v3 import parse_lexical_question
    lexical = parse_lexical_question(q)
    if lexical is not None and lexical.intent not in ("FIND_WORD_OCCURRENCES",):
        return None
    quoted = [m.group(1).strip() for m in _QUOTED.finditer(q)]
    if not quoted:
        quoted = [m.group(1).strip() for m in _SINGLE_QUOTED.finditer(q)]
    quoted = [v for v in quoted if 2 <= len(v) <= 290]
    if len(quoted) == 1:
        return ReverseSourceRequest(text=quoted[0])
    if len(quoted) > 1:
        # Multiple values are explicitly ambiguous in a single-source request.
        return ReverseSourceRequest(text=None)
    # Explicit references such as "câu này" must use verified previous
    # evidence; they are not new English content to match by substring.
    if _ANAPHORA.search(q):
        number = re.search(r"\bbài\s+(?:số\s*)?(\d{1,2})\b", q, re.I)
        return ReverseSourceRequest(
            text=None, relative=True,
            exercise_index=int(number.group(1)) if number else None,
        )
    # Unquoted "Câu How ...? được lấy ở đâu" and
    # "Where is the sentence How ...? from?" must not be lexical anaphora.
    m = re.search(
        r"\b(?:câu(?:\s+tiếng\s+anh)?|sentence|phrase|mẫu\s+câu|"
        r"cấu\s+trúc|đoạn\s+văn)\s*[:\-]?\s*"
        r"([A-Za-z][^?]{8,230}\?)",
        q, re.I,
    )
    if m and len(re.findall(r"[A-Za-z]{2,}", m.group(1))) >= 3:
        return ReverseSourceRequest(text=m.group(1).strip())
    # An explicit single vocabulary headword, in any book, also has
    # physical provenance; lexical translation/IPA without a source cue
    # continues to the unchanged dictionary route.
    m = re.search(
        r"\b(?:từ|word|vocabulary)\s+([A-Za-z][A-Za-z\-]{1,49})"
        r"\s+(?:được\s+lấy|được\s+trích|lấy\s+từ|có\s+ở)",
        q, re.I,
    )
    if m:
        return ReverseSourceRequest(text=m.group(1))
    if _ANAPHORA.search(q) or re.search(r"\bbài\s+(?:số\s*)?\d{1,2}\b", q, re.I):
        number = re.search(r"\bbài\s+(?:số\s*)?(\d{1,2})\b", q, re.I)
        return ReverseSourceRequest(
            text=None, relative=True,
            exercise_index=int(number.group(1)) if number else None,
        )
    # An ordinary lexical occurrence query stays on the established
    # dictionary route; only a genuinely sourced phrase/word enters here.
    from .lexical_intent_v3 import parse_lexical_question
    if parse_lexical_question(q) is not None:
        return None
    # "Nguồn của ngữ pháp?" with no content is underdetermined.
    if _KIND.search(q):
        return ReverseSourceRequest(text=None, relative=True)
    return None


def _key(value: str) -> str:
    """Aggressive comparison only; original OCR remains unchanged in output."""
    nfkd = unicodedata.normalize("NFKD", value)
    plain = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    plain = re.sub(r"^\s*(?:\d{1,2}|[a-e])[.):]\s*", "", plain, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", plain.casefold())


def _similarity(needle: str, actual: str) -> float:
    a, b = _key(needle), _key(actual)
    if not a or not b:
        return 0.
    if a == b:
        return 1.
    # The user may cite a sentence embedded inside a paragraph.
    if len(a) >= 12 and a in b:
        return 0.96
    # Do not accept common three-word false positives.
    if min(len(a), len(b)) < 15:
        return 0.
    return SequenceMatcher(a=a, b=b, autojunk=False).ratio()


def _literal(s: str) -> str:
    return json.dumps(s, ensure_ascii=True)


def _anchors(text: str) -> list[str]:
    """Distinctive natural substrings; SPARQL search is only a candidate stage."""
    tokens = re.findall(r"[A-Za-z]+|[0-9]+", text.casefold())
    grams: list[str] = []
    if len(tokens) >= 4:
        sizes = (3, 2)
        # Sample from both ends + centre. A few misspelled OCR tokens need
        # not prevent nearby exact spans such as 'Ho Chi Minh City' matching.
        for n in sizes:
            for i in range(0, len(tokens) - n + 1):
                gram = " ".join(tokens[i:i+n])
                if (len(gram) >= 7 and
                        sum(len(t) >= 4 for t in tokens[i:i+n]) >= 1
                        and gram not in grams):
                    grams.append(gram)
    if not grams:
        grams = [text.strip().casefold()[:64]]
    # Favor longer, distinctive suffixes, not "what is the" prefixes.
    grams.sort(key=lambda s: (sum(len(t) >= 5 for t in s.split()),
                             len(s)), reverse=True)
    chosen: list[str] = []
    for gram in grams:
        if all(len(set(gram.split()) & set(old.split())) < 2 for old in chosen):
            chosen.append(gram)
        if len(chosen) >= 3:
            break
    # Keep the complete literal too: punctuation and one-letter words can
    # separate all distinctive grams, but must not hide an exact match.
    exact=" ".join(text.strip().casefold().split())
    return list(dict.fromkeys(([exact] if exact else []) + (chosen or grams[:1])))


def _query_candidates(text: str, graph_uris: list[str],
                      *, exact_blocks: list[tuple[str, str]] | None = None) -> str:
    if not graph_uris or not all(_SOURCE_GRAPH_RE.fullmatch(g) for g in graph_uris):
        raise ValueError("No verified QA physical source graph")
    values = " ".join(f"<{g}>" for g in sorted(set(graph_uris)))
    if exact_blocks:
        valid = [(g, b) for g, b in exact_blocks
                 if g in graph_uris and re.fullmatch(r"d[0-9a-z-]{10,100}", b)]
        pairs = " ".join(
            f"(<{g}> {_literal(b)})" for g, b in valid[:64]
        )
        if not pairs:
            raise ValueError("No verified prior SourceBlock anchor")
        pref = f"VALUES (?g ?blockId) {{ {pairs} }}"
        predicate = ""
    else:
        pref = f"VALUES ?g {{ {values} }}"
        spans = _anchors(text)
        predicate = "FILTER (" + " || ".join(
            f"CONTAINS(LCASE(STR(?label)), {_literal(word)})" for word in spans
        ) + ")"
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?blockId ?pageNum ?label ?kind ?pdf WHERE {{
  {pref}
  GRAPH ?g {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:labelEn ?label ;
           ex:sourceContentType ?kind ;
           ex:partOfPage ?page .
    ?page ex:pageNumber ?pageNum .
    OPTIONAL {{ ?page ex:pdfFilename ?pdf }}
    {predicate}
  }}
}} ORDER BY ?g ?pageNum ?blockId LIMIT {_MAX_RESULT_ROWS}"""


def _extract_previous_reference(service: QAService, request: ReverseSourceRequest
                                ) -> tuple[str | None, list[tuple[str, str]]]:
    ctx = getattr(service, "context", None)
    earlier = getattr(ctx, "source_referents", []) if ctx else []
    if not isinstance(earlier, list):
        earlier = []
    if request.text:
        exact = [
            (r.get("graph", ""), r.get("block", ""))
            for r in earlier
            if _similarity(request.text, str(r.get("text", ""))) >= 0.95
        ]
        return request.text, list(dict.fromkeys(exact))[:64]
    if request.exercise_index is not None:
        chosen = [r for r in earlier
                  if r.get("exercise_index") == request.exercise_index]
        if not chosen:
            return None, []
        # 'Bài 10 ở đâu?' refers to the cited exercise, not one arbitrary
        # question inside it. The original instruction block proves its page.
        first = chosen[0]
        return str(first.get("text", "")), [(
            str(first.get("graph", "")), str(first.get("block", "")),
        )]
    else:
        chosen = earlier
    unique = {_key(str(r.get("text", ""))) for r in chosen
              if str(r.get("text", "")).strip()}
    if len(unique) != 1:
        return None, []  # Ambiguous "câu đó" after a multi-exercise answer.
    text = str(chosen[0].get("text", ""))
    pairs = list(dict.fromkeys(
        (r.get("graph", ""), r.get("block", "")) for r in chosen
    ))[:64]
    return text, pairs



_PAGE_SECTION = re.compile(
    r"^\s*(Review\s*\d{1,2}|Self[- ]check|Fun\s*time\s*\d{0,2})\b",
    re.I,
)
_PAGE_UNIT = re.compile(r"^\s*Unit\s+([0-9]{1,2})\b", re.I)
_PAGE_LESSON = re.compile(r"^\s*Lesson\s*([1-3])\b", re.I)


def _enrich_source_page_context(service: QAService,
                                matches: list[dict[str, Any]]) -> None:
    """Attach ONLY evidence visible on the actual SourcePage.

    The SourceBlock may be a 'sentence_pattern' yet occur inside an exercise:
    source taxonomy != educational role. The nearest preceding instruction
    is an OCR-order hint, not a formally asserted OWL belongsToExercise edge.
    """
    from .source_exercise_v3 import _exercise_blocks_query
    cache: dict[tuple[str, int], list[dict[str, str]]] = {}
    for item in matches:
        graph, page = str(item["graph"]), int(item["page"])
        key = (graph, page)
        if key not in cache:
            data = service.fuseki.query(_exercise_blocks_query(page, [graph]))
            cache[key] = service._bindings_to_rows(
                data.get("results", {}).get("bindings", [])
            )
        blocks = cache[key]
        anchors = [
            index for index, row in enumerate(blocks)
            if (row.get("blockId") == item.get("block")
                and row.get("label", "").strip() == item.get("text", "").strip()
                and row.get("g") == graph)
        ]
        if len(anchors) != 1:
            continue
        position = anchors[0]
        section_marks = []
        unit_marks = []
        lesson_marks = []
        for row in blocks:
            value = " ".join((row.get("label") or "").split())
            part = _PAGE_SECTION.match(value)
            if part:
                section_marks.append(part.group(1).strip())
            elif _PAGE_UNIT.match(value):
                unit_marks.append(value[:95])
            elif _PAGE_LESSON.match(value):
                lesson_marks.append(value[:65])
        if section_marks:
            # Same-page Review heading/footer is stronger than a distant
            # Unit start; Review is not an official publisher Test.
            item["section"] = section_marks[0]
            item["section_evidence"] = "printed_source_page_heading_or_footer"
        elif unit_marks:
            item["section"] = unit_marks[0]
            item["section_evidence"] = "printed_source_page_heading_or_footer"
        if lesson_marks and not section_marks:
            item["lesson"] = lesson_marks[0]
        if (item.get("kind") or "") != "instruction":
            earlier = [
                row for row in blocks[max(0, position - 35):position]
                if row.get("sourceKind") in ("instruction", "heading")
                and re.match(
                    r"^\s*(?:read|write|listen|look|let['’]?s|ask|"
                    r"answer|fill|complete|circle|tick|match|draw|choose)"
                    r"\b", row.get("label") or "", re.I,
                )
            ]
            if earlier:
                instruction = earlier[-1]
                item["nearby_activity"] = instruction["label"].strip()
                item["nearby_activity_block"] = instruction["blockId"]
                item["activity_link_status"] = "OCR_ORDER_HINT_NOT_VERIFIED_MEMBERSHIP"

def answer_reverse_source(service: QAService, question: str,
                          request: ReverseSourceRequest) -> QAResult:
    idx = service._graph_index()
    entities = link_entities(question)
    decision = IntentDecision(
        "FIND_SOURCE_PROVENANCE", 0.99,
        "quoted_or_contextual_source_text_reverse_lookup",
        action="lookup", content_type="source_evidence",
    )
    explicit_scope = bool(entities.grades or entities.volumes or entities.pages)
    graphs = [
        g for g in idx.dataset_graphs if _SOURCE_GRAPH_RE.fullmatch(g)
        and idx.dataset_books.get(g)
        and (not entities.grades or
             any(book.grade in entities.grades for book in idx.dataset_books[g]))
        and (not entities.volumes or
             any(book.volume in entities.volumes for book in idx.dataset_books[g]))
    ]
    if not graphs:
        return QAResult(question=question, intent=decision, entities=entities,
                        planned=None, sparql_query=None, rows=[], graphs=[],
                        context=service.context, error="source_scope_not_found",
                        answer_text="Không có PDF phù hợp với phạm vi lớp/tập đã nêu.")
    sought, anchored = _extract_previous_reference(service, request)
    if not sought:
        return QAResult(
            question=question, intent=decision, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            context=service.context, error="source_referent_ambiguous",
            answer_text=(
                "Bạn muốn truy nguồn câu, từ, mẫu ngữ pháp hoặc bài tập nào? "
                "Hãy đặt nguyên văn trong dấu ngoặc kép; nếu hỏi “câu trên”, "
                "hãy chọn rõ câu/bài vì câu trả lời trước có thể chứa nhiều mục."
            ),
        )
    if len(sought) < 2 or len(sought) > 290:
        raise ValueError("Invalid text to locate")
    scope_pages = set(entities.pages)
    if anchored:
        anchored = [(g, b) for g, b in anchored if g in graphs]
    if request.relative and not anchored:
        return QAResult(
            question=question, intent=decision, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            context=service.context, error="source_referent_ambiguous",
            answer_text="Chưa có khối nguồn xác thực của câu/bài trước trong hội thoại này. "
                        "Hãy trích nguyên văn hoặc chọn bài cần truy nguồn.",
        )
    # Anaphoric 'câu này' and an explicit ordinal ('Bài 10 lấy từ đâu')
    # resolve only to their verified per-session block, not every book's
    # identically named exercise. A quoted text searches the whole corpus.
    sparql = _query_candidates(
        sought, graphs,
        exact_blocks=anchored if request.relative else None,
    )
    payload = service.fuseki.query(sparql)
    found = service._bindings_to_rows(payload.get("results", {}).get("bindings", []))
    evidence = []
    for item in found:
        graph = item.get("g", "")
        if graph not in graphs:
            continue
        try:
            page = int(item.get("pageNum", ""))
        except ValueError:
            continue
        if scope_pages and page not in scope_pages:
            continue
        label = item.get("label", "")
        score = _similarity(sought, label)
        if score < (0.88 if len(_key(sought)) >= 18 else 0.96):
            continue
        book = idx.dataset_books[graph][0]
        evidence.append({
            "grade": int(book.grade), "volume": int(book.volume),
            "page": page,
            "text": label, "kind": item.get("kind", ""),
            "block": item.get("blockId", ""), "graph": graph,
            "match_score": round(score, 4),
            "source": "EXACT_SOURCEBLOCK_OCR_UNREVIEWED",
            "context_match": (graph, item.get("blockId", "")) in anchored,
        })
    evidence.sort(key=lambda row: (
        -int(row["context_match"]), -row["match_score"],
        row["grade"], row["volume"], row["page"],
    ))
    unique: dict[tuple[str, str], dict] = {}
    for row in evidence:
        unique.setdefault((row["graph"], row["block"]), row)
    rows = list(unique.values())[:_MAX_MATCHES]
    if rows:
        _enrich_source_page_context(service, rows)
    answer_lines: list[str]
    if rows:
        answer_lines = [
            f"Đã tìm thấy **{len(unique)}** vị trí nguồn khớp với "
            f"“{sought}” trong các PDF Global Success.",
        ]
        for i, row in enumerate(rows, 1):
            score = row["match_score"]
            tag = ("trùng văn bản sau chuẩn hóa khoảng trắng/ký tự" if
                   score >= 0.999 else
                   "khớp gần đúng, cần đối chiếu PDF gốc")
            label = _SOURCE_TYPE.get(row["kind"], row["kind"] or "SourceBlock")
            answer_lines += [
                f"\n**Vị trí {i} — Lớp {row['grade']}, tập {row['volume']}, "
                f"trang PDF {row['page']}**",
                f"Nguyên văn trong sách: {row['text']}",
                f"SourceBlock: {row['block']}.",
            ]
            if row.get("section"):
                answer_lines.append(f"**Phần trong sách:** {row['section']}.")
            if row.get("lesson"):
                answer_lines.append(f"Bài học được ghi trên trang: {row['lesson']}.")
            if row.get("nearby_activity"):
                answer_lines.append(
                    "**Chỉ dẫn hoạt động gần nhất:** "
                    f"{row['nearby_activity']} "
                    "(theo thứ tự khối OCR; quan hệ với câu cần đối chiếu PDF)."
                )
            answer_lines.append(f"Loại block nguồn: {label}; mức khớp: {tag}.")
        if len(unique) > _MAX_MATCHES:
            answer_lines.append(
                f"Chỉ hiển thị {_MAX_MATCHES} kết quả; có thể chỉ rõ lớp/tập "
                "để thu hẹp phạm vi.")
        answer_lines.append(
            "\nMã graph, SourceBlock và SPARQL nằm trong "
            "**Truy vấn & nguồn dữ liệu**, không phải nội dung bài tập."
        )
        answer_lines.append(
            "Nhãn nội dung lấy từ SourceBlock của PDF/OCR; không tự suy diễn "
            "rằng câu này là quy tắc ngữ pháp được duyệt hay đáp án chính thức."
        )
    else:
        answer_lines = [
            f"Chưa tìm được SourceBlock khớp đủ tin cậy với “{sought}” "
            "trong phạm vi PDF đã chọn. Có thể nguồn chứa lỗi OCR, "
            "đoạn văn bị cắt hoặc chỉ xuất hiện trong hình/âm thanh. "
            "Tôi không gán câu sang một trang khác theo suy đoán."
        ]
    if len(found) >= _MAX_RESULT_ROWS:
        answer_lines.append(
            "Giới hạn truy vấn đạt 800 kết quả ứng viên; "
            "nên thêm lớp/tập để kiểm chứng hết các lần xuất hiện.")
    return QAResult(
        question=question, intent=decision, entities=entities, planned=None,
        sparql_query=sparql, rows=rows, answer_text="\n".join(answer_lines),
        graphs=sorted({r["graph"] for r in rows}),
        context=service.context,
        error=None if rows else "source_text_not_found",
        raw_bindings=payload.get("results", {}).get("bindings", []),
    )


def referents_from_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recover only provenance from source-backed result rows in this session.

    No assistant prose is used. SourceBlock IDs, physical graph and page are
    checked again by Fuseki before an answer is returned.
    """
    result: list[dict[str, Any]] = []
    for index, item in enumerate(evidence[:24], 1):
        if not isinstance(item, dict):
            continue
        raw = item.get("raw")
        if not isinstance(raw, dict):
            continue
        graph = str(raw.get("graph") or raw.get("g") or "")
        if not _SOURCE_GRAPH_RE.fullmatch(graph):
            continue
        label = str(raw.get("text") or raw.get("label") or "")
        block = str(raw.get("block") or raw.get("source_block_id") or raw.get("blockId") or "")
        if label and block and len(label) <= 300:
            result.append(dict(text=label, block=block, graph=graph, exercise_index=index))
        contents = raw.get("content") or []
        blocks = raw.get("source_blocks") or []
        if isinstance(contents, list) and isinstance(blocks, list):
            for text, bid in zip(contents[:20], blocks[:20]):
                if (isinstance(text, str) and isinstance(bid, str)
                        and len(text) <= 300):
                    result.append(dict(text=text, graph=graph, block=bid,
                                       exercise_index=index))
    return result[:200]
