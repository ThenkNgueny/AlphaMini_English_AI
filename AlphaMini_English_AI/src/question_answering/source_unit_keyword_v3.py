"""Source-grounded search: find distinct textbook Units containing a word.

No hardcoded queried headwords or Unit lists. A source block is assigned to
a verified Unit section in the same physical PDF graph. Source sections
are checked against original heading/footers; Review/Fun-time never inherit
the previous Unit, and damaged RDF start pages may be reconciled from exact
unit title/header evidence.
No cross-book scope leaks, synthesized text, model-written SPARQL or stale
conversation scope.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import json
import re

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_sentence_quality_v3 import sentence_quality_score
from .source_typed_listing_v3 import _source_ranges

_SOURCE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_UNIT = re.compile(r"\b(?:units?|bài\s+học)\b", re.I)
_UNIT_COUNT = re.compile(r"(?<!\d)(\d{1,2})\s*(?:units?|bài\s+học)\b", re.I)
# Target phrase must explicitly designate a content word, not just mention
# "unit" or a grammatical preposition appearing in the Vietnamese request.
_CONTAINS_WORD = re.compile(
    r"\b(?:(?:có|chứa)\s+từ|(?:contains?|containing|with)\s+"
    r"(?:the\s+)?word)\s+['\"“”‘’]?([A-Za-z][A-Za-z'’-]{0,39})"
    r"['\"“”‘’]?(?!\w)", re.I,
)
# Queries asking WHERE a word occurs in Units are different from generic
# lexical occurrence/page queries, even if "contains the word" is not used.
_WORD_APPEARS_IN_UNITS = re.compile(
    r"\b(?:từ|word)\s*['\"“”‘’]?([A-Za-z][A-Za-z'’-]{0,39})"
    r"['\"“”‘’]?\s+(?:xuất\s+hiện|có\s+mặt|nằm\s+trong|"
    r"được\s+dùng|appear(?:s|ed|ing)?|occur(?:s|red|ring)?|"
    r"is\s+found|was\s+found)\b",
    re.I,
)
_WHICH_UNITS = re.compile(
    r"(?:\b(?:những|các)\s+units?\b|"
    r"\bunits?\s+(?:nào|gì|which|that|where)\b|"
    r"\bwhich\s+units?\b|"
    r"\ball\s+(?:the\s+)?units?\b)",
    re.I,
)
_GRADE_SPAN = re.compile(
    r"(?:lớp|grade|khối)\s*(1[0-2]|[1-9])\s*"
    r"(?:đến|tới|to|through|-)\s*"
    r"(?:(?:lớp|grade|khối)\s*)?(1[0-2]|[1-9])",
    re.I,
)
_MAX_ROWS = 9000
_UNIT_CAPTION = re.compile(
    r"(?<![A-Za-z])Unit\s*(\d{1,2})(?:\s*[-:–—]\s*|\s+)([^\r\n]{3,100})\s*$",
    re.I,
)
_NON_UNIT_SECTION = re.compile(
    r"(?:review|fun\s*time|self[- ]?check)(?:\s*\d+)?", re.I,
)


@dataclass(frozen=True)
class UnitKeywordRequest:
    word: str
    count: int
    grade: int | None = None
    volume: int | None = None
    # Unbounded queries: "which Units?" differs from "give me 10 Units".
    all_units: bool = False
    grades: tuple[int, ...] = ()
    unit_number: int | None = None


def parse_unit_keyword_request(question: str) -> UnitKeywordRequest | None:
    """Interpret an explicit word-occurrence request as Units, not LIST_UNITS."""
    text = " ".join((question or "").split())
    text = re.sub(r"""['"“‘]\s*([A-Za-z][A-Za-z'-]{0,39})\s*['"”’]""", r'"\1"', text)
    if len(text) > 700:
        return None
    numbered = re.findall(r"\bunit\s*(\d{1,2})\b", text, re.I)
    if len(set(numbered)) > 1:
        return None
    unit_number = int(numbered[0]) if numbered else None
    match = _CONTAINS_WORD.search(text) or _WORD_APPEARS_IN_UNITS.search(text)
    if match is None:
        # Standalone quoted/bare headword + explicit occurrence predicate.
        match = re.search(
            r"^(?:từ\s+|word\s+)?['\"“”‘’]?([A-Za-z][A-Za-z'’-]{0,39})"
            r"['\"“”‘’]?\s+(?:có\s+)?(?:xuất\s+hiện|có\s+ở|có\s+trong|nằm\s+trong)"
            r"\s+(?:ở\s+đâu|trong\s+unit|ở\s+(?:các\s+|những\s+)?unit|unit)",
            text, re.I)
    if match is None:
        return None
    if not _UNIT.search(text) and not re.search(r"xuất\s+hiện\s+ở\s+đâu", text, re.I):
        return None
    # Pronunciation/meaning combinations have their own facet handlers.
    if re.search(r"\b(?:phát\s+âm|phiên\s+âm|nghĩa|ipa|pronunciation|meaning)\b", text, re.I):
        return None
    count_match = None if unit_number is not None else _UNIT_COUNT.search(text)
    count = int(count_match.group(1)) if count_match else 10
    entities = link_entities(text)
    if len(entities.volumes) > 1:
        return None
    grades: tuple[int, ...] = ()
    grade = entities.grades[0] if entities.grades else None
    if len(entities.grades) > 1:
        span = _GRADE_SPAN.search(text)
        if not span:
            return None
        lower, upper = int(span.group(1)), int(span.group(2))
        if lower >= upper or set(entities.grades) != {lower, upper}:
            return None
        grades = tuple(range(lower, upper + 1))
        grade = None
    return UnitKeywordRequest(
        word=match.group(1), count=count, grade=grade,
        volume=entities.volumes[0] if entities.volumes else None,
        all_units=count_match is None,
        grades=grades, unit_number=unit_number,
    )



def _unit_sections(service, graphs: list[str], rdf_ranges: dict) -> dict:
    """Create documented page sections, with a trusted title where available.

    The RDF ex:sourcePage is a *candidate*, not an entitlement to all pages
    up to the next Unit: a Review/Fun-time section breaks that interval.
    A stronger source-page opener + matching footer caption repairs a damaged
    sourcePage without writing or changing the authoritative Fuseki graph.
    """
    if not graphs:
        return {}
    values = " ".join(f"<{g}>" for g in sorted(graphs))
    section_terms = r"(^|[^A-Za-z])unit\s*[0-9]+|review|fun\s*time|self[- ]?check|^unit$"
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?pageNum ?blockId ?label ?kind WHERE {{
 VALUES ?g {{ {values} }}
 GRAPH ?g {{
  ?b a ex:SourceBlock ;
     ex:sourceBlockId ?blockId ;
     ex:labelEn ?label ;
     ex:sourceContentType ?kind ;
     ex:partOfPage ?p .
  ?p ex:pageNumber ?pageNum .
  FILTER(?kind="heading" || REGEX(STR(?label), {json.dumps(section_terms)}, "i"))
 }}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT 12000"""
    raw = service._bindings_to_rows(
        service.fuseki.query(query).get("results", {}).get("bindings", []))
    if len(raw) == 12000:
        # Never make an unverified map if the structural scan is truncated.
        raise ValueError("Source heading scan truncated; cannot map Unit pages")
    pages_by_graph = {}
    for row in raw:
        graph, bid = row.get("g", ""), row.get("blockId", "")
        if graph not in graphs or not _BLOCK.fullmatch(str(bid)):
            continue
        try:
            page = int(row.get("pageNum", ""))
            block_num = int(str(bid).rsplit("-b", 1)[1])
        except (ValueError, TypeError, IndexError):
            continue
        if not 1 <= page <= 9999:
            continue
        pages_by_graph.setdefault(graph, {}).setdefault(page, {})[bid] = (
            block_num, str(row.get("label", "")).strip(),
            str(row.get("kind", "")),
        )

    result = {}
    for graph in graphs:
        numbered = {int(item["number"]): int(item["first"])
                    for item in rdf_ranges.get(graph, [])
                    if int(item.get("number", 0)) > 0
                    and int(item.get("first", 0)) > 0}
        if not numbered:
            continue
        headers = {}
        barriers = set()
        caption_by_page = {}
        # Find genuine top-of-page Unit openers and Review/Fun-time breaks.
        for page, blocks in pages_by_graph.get(graph, {}).items():
            fields = sorted(blocks.values(), key=lambda t: t[0])
            header = any(n <= 3 and re.fullmatch(r"unit", t, re.I)
                         for n, t, _ in fields)
            if any(n <= 3 and _NON_UNIT_SECTION.fullmatch(t)
                   for n, t, _ in fields):
                barriers.add(page)
            matches = []
            for _, text, _ in fields:
                m = _UNIT_CAPTION.search(text)
                if not m:
                    continue
                number = int(m.group(1))
                title = " ".join(m.group(2).split()).strip(" —–-:,")
                if number in numbered and len(title) >= 3:
                    matches.append((number, title))
            caption_by_page[page] = matches
            if header and not page in barriers:
                unique = {n for n, _ in matches}
                if len(unique) == 1:
                    number = next(iter(unique))
                    headers.setdefault(number, []).append(page)
                elif len(unique) == 0 and page in numbered.values():
                    for n, p in numbered.items():
                        if p == page:
                            headers.setdefault(n, []).append(page)

        actual_starts = {}
        for number, rdf_page in numbered.items():
            verified = sorted(set(headers.get(number, [])))
            if rdf_page in verified:
                start = rdf_page
            elif len(verified) == 1:
                # PDF page starts with "UNIT" and contains a footer/caption
                # naming the same Unit. It beats a corrupted RDF sourcePage.
                start = verified[0]
            elif rdf_page not in barriers and any(
                    n <= 3 and t.casefold() == "unit"
                    for n, t, _ in sorted(
                        pages_by_graph.get(graph, {}).get(rdf_page, {}).values()
                    )
            ):
                start = rdf_page
            else:
                # No reliable opening/number evidence. Do not attribute pages.
                continue
            titles = [title for n, title in caption_by_page.get(start, [])
                      if n == number]
            actual_starts[number] = (start, titles[0] if titles else None)

        # Recover title from the own Unit pages, never from book map or Review.
        segments = sorted((p, "unit", n, title)
                          for n, (p, title) in actual_starts.items())
        segments += [(p, "break", None, None) for p in barriers]
        segments.sort(key=lambda x: (x[0], x[1] != "break"))
        # The opener footer can be damaged by OCR (e.g. replacement glyph);
        # use a matching clean footer from ANOTHER page of the SAME Unit only.
        # Never borrow a title from adjacent Unit, Review or book map.
        titled_sections = []
        for index, (first, kind, number, title) in enumerate(segments):
            if kind == "unit":
                stop = (segments[index + 1][0]
                        if index + 1 < len(segments) else 100000)
                candidates = sorted(
                    ((page, candidate) for page, captions in caption_by_page.items()
                     if first <= page < stop
                     for n, candidate in captions if n == number
                     and "�" not in candidate),
                    key=lambda pair: pair[0],
                )
                title = candidates[0][1] if candidates else None
            titled_sections.append((first, kind, number, title))
        starts = tuple(x[0] for x in titled_sections)
        # Expose the exact heading SourceBlock as a citation anchor to
        # catalogue consumers (without adding extra Fuseki queries).
        heading_blocks = {}
        for start, kind, number, _ in titled_sections:
            if kind != "unit":
                continue
            candidates = []
            for block_id, (_, label, _) in pages_by_graph.get(graph, {}).get(
                    start, {}).items():
                caption = _UNIT_CAPTION.search(label)
                if caption and int(caption.group(1)) == number:
                    candidates.append((0, block_id))
                elif label.casefold() == "unit":
                    candidates.append((1, block_id))
            if candidates:
                heading_blocks[number] = sorted(candidates)[0][1]
        result[graph] = {
            "pages": starts, "sections": titled_sections,
            "heading_blocks": heading_blocks, "sparql": query,
        }
    # OCR scans of grades 6-12 often have split "Unit" artwork and titles,
    # so top-of-page "Unit N: title" caption matching can miss valid chapters.
    # The source RDF mapper independently cross-checks a printed contents
    # number+title against the actual chapter banner and source-page/block.
    # Consume those stronger RDF assertions instead of losing last Unit 10.
    verified_query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?num ?title ?headerText ?pageNum ?blockId WHERE {{
 VALUES ?g {{ {values} }}
 GRAPH ?g {{
  ?u a ex:Unit ;
     ex:unitNumber ?num ;
     ex:unitContentStatus "VERIFIED_CHAPTER" ;
     ex:unitVerifiedTitle ?title ;
     ex:unitTitleSourceBlock ?b ;
     ex:sourcePage ?p .
  ?b a ex:SourceBlock ; ex:sourceBlockId ?blockId ;
     ex:labelEn ?headerText ; ex:partOfPage ?p .
  ?p a ex:SourcePage ; ex:pageNumber ?pageNum .
 }}
}}
ORDER BY ?g ?pageNum ?num
LIMIT 300"""
    verified = service._bindings_to_rows(
        service.fuseki.query(verified_query).get("results", {}).get("bindings", []))
    recovered: dict[str, dict[int, tuple[int, str, str]]] = {}
    conflicted: set[tuple[str, int]] = set()
    for evidence in verified:
        g, bid = evidence.get("g", ""), evidence.get("blockId", "")
        if g not in graphs or not _BLOCK.fullmatch(str(bid)):
            continue
        try:
            number, page = int(evidence["num"]), int(evidence["pageNum"])
        except (ValueError, TypeError, KeyError):
            continue
        title = str(evidence.get("title") or "").strip()
        printed = str(evidence.get("headerText") or "").strip()
        # Both strings must be letter-identical after OCR spacing folding.
        # Prefer the physical chapter heading if it restores actual word
        # spaces/casing lost in the printed CONTENTS OCR. Never invent words.
        if (printed and
                re.sub(r"[^a-z0-9]", "", printed.casefold()) ==
                re.sub(r"[^a-z0-9]", "", title.casefold()) and
                (len(printed.split()) > len(title.split()) or
                 (title.isupper() and not printed.isupper()))):
            title = printed
        if not 1 <= number <= 99 or not 1 <= page <= 9999 or not title:
            continue
        by_number = recovered.setdefault(g, {})
        old = by_number.get(number)
        if old is not None and old != (page, title, bid):
            conflicted.add((g, number))
        else:
            by_number[number] = (page, title, bid)
    for graph, numbered in recovered.items():
        if not numbered:
            continue
        original = result.get(graph) or {
            "sections": [], "heading_blocks": {}, "sparql": query,
        }
        # A verified chapter graph cannot import phantom TOC-only Units.
        # Review barriers survive; only independently proven chapters remain.
        sections = [row for row in original["sections"]
                    if row[1] == "break"]
        for number, (page, title, block) in numbered.items():
            if (graph, number) in conflicted:
                continue  # Refuse conflicting start/title evidence.
            sections.append((page, "unit", number, title))
            original["heading_blocks"][number] = block
        # Reviews remain barriers; verified chapter title evidence cannot
        # cross into the next Review or unrelated Unit.
        sections.sort(key=lambda row: (row[0], row[1] != "break"))
        original["sections"] = sections
        original["pages"] = tuple(row[0] for row in sections)
        original["sparql"] = verified_query
        result[graph] = original
    return result

def answer_unit_keyword_request(service, question: str, request: UnitKeywordRequest) -> QAResult:
    entities = link_entities(question)  # Explicit turn only: never inherit stale grade.
    intent = IntentDecision("FIND_UNITS_BY_WORD", 0.97)
    def build(rows, answer, error=None, sparql=None, graphs=None):
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=sparql, rows=rows,
            graphs=graphs or [], answer_text=answer,
            error=error, context=service.context,
        )

    if not request.all_units and not 1 <= request.count <= 20:
        return build([], "Khi yêu cầu số lượng, mỗi lượt chỉ hỗ trợ tối đa 20 Unit có chứng cứ.",
                     error="invalid_unit_keyword_count")
    if not re.fullmatch(r"[A-Za-z][A-Za-z'’-]{0,39}", request.word):
        return build([], "Từ khóa tìm kiếm không hợp lệ.", error="invalid_unit_keyword")
    idx = service._graph_index()
    books = {g: idx.dataset_books[g][0] for g in idx.dataset_graphs
             if _SOURCE.fullmatch(g) and idx.dataset_books.get(g)
             and (request.grade is None or idx.dataset_books[g][0].grade == request.grade)
             and (not request.grades or idx.dataset_books[g][0].grade in request.grades)
             and (request.volume is None or idx.dataset_books[g][0].volume == request.volume)}
    if not books:
        return build([], "Không tìm thấy sách trong lớp/tập đã yêu cầu.",
                     error="source_scope_not_found")

    # RDF start pages are cross-checked with source PDF Unit headers and
    # section boundaries; a Review/Fun-time block cannot belong to a Unit.
    ranged = _source_ranges(service, sorted(books))
    anchors = _unit_sections(service, sorted(books), ranged)
    anchors = {g: info for g, info in anchors.items()
               if info["sections"] and any(x[1] == "unit"
                                           for x in info["sections"])}
    if not anchors:
        return build([], "Không thể xác minh ranh giới Unit từ nguồn PDF.",
                     error="unit_page_ranges_not_found")

    # Only URI-validated Fuseki book graphs are interpolated; word is regex-
    # escaped then JSON-quoted to prevent arbitrary SPARQL construction.
    term_pattern = r"(^|[^A-Za-z])" + re.escape(request.word) + r"($|[^A-Za-z])"
    quoted = json.dumps(term_pattern, ensure_ascii=True)
    values = " ".join(f"<{g}>" for g in sorted(anchors))
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label ?sourceKind WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?b a ex:SourceBlock ;
       ex:sourceBlockId ?blockId ;
       ex:partOfPage ?page ;
       ex:labelEn ?label .
    ?page ex:pageNumber ?pageNum .
    OPTIONAL {{ ?b ex:sourceContentType ?sourceKind . }}
    FILTER(REGEX(STR(?label), {quoted}, "i"))
  }}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT {_MAX_ROWS}"""
    matches = service._bindings_to_rows(
        service.fuseki.query(query).get("results", {}).get("bindings", []))
    actual = re.compile(r"(?<![A-Za-z])" + re.escape(request.word)
                        + r"(?![A-Za-z])", re.I)
    evidence = {}
    evidence_rank = {}
    for m in matches:
        graph, block = m.get("g", ""), m.get("blockId", "")
        text = m.get("label", "")
        if graph not in anchors or not _BLOCK.fullmatch(str(block)) or not isinstance(text, str):
            continue
        if not actual.search(text):
            continue
        token_count = len(re.findall(r"[A-Za-z]{2,}", text))
        kind = str(m.get("sourceKind") or "").strip().lower()
        if token_count < 3 and (
            token_count == 0 or len(text) > 130
            or kind not in {"vocabulary", "exercise", "example_sentence",
                            "sentence_pattern", "dialogue"}
        ):
            # Standalone/short words count only when the physical source block
            # is positively typed as lesson content, inside a verified Unit.
            # Unknown/needs_review OCR is not promoted into Unit evidence.
            continue
        try:
            page = int(m.get("pageNum", ""))
        except (ValueError, TypeError):
            continue
        if not 1 <= page <= 9999:
            continue
        info = anchors[graph]
        position = bisect_right(info["pages"], page) - 1
        if position < 0:
            continue  # TOC/book map before first Unit is not Unit evidence.
        start_page, section_kind, number, title = info["sections"][position]
        if request.unit_number is not None and number != request.unit_number:
            continue
        if section_kind != "unit":
            continue  # Review/Fun-time contents never inherit previous Unit.
        key = (graph, number)
        # Prefer a verifiable complete sentence over a tiny worksheet/OCR
        # fragment. Still accept authentic phrases, because the user asks
        # whether a Unit CONTAINS a word, not for full grammar sentences.
        score = sentence_quality_score(text)
        quality = (100 + score if score is not None else
                   min(len(re.findall(r"[A-Za-z]{2,}", text)), 24))
        if key in evidence and quality <= evidence_rank[key]:
            continue
        evidence_rank[key] = quality
        book = books[graph]
        evidence[key] = {
            "kind": "source_unit_keyword", "word": request.word,
            "unit": f"Unit {number}" + (f" – {title}" if title else ""),
            "unit_title": title or "", "unit_number": str(number),
            "grade": str(book.grade), "volume": str(book.volume),
            "page": str(page), "graph": graph, "block": block,
            "label": text, "display_label": text,
            "unit_start_page": str(start_page),
            "source_type": "verified_source_block",
            "source_kind": kind,
        }
    # Cross-check the exact forward Wordlist relation, not LLM interpretation.
    # A printed headword and an incidental occurrence are different facts.
    from pathlib import Path
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    for key, row in evidence.items():
        graph, number = key
        sha = graph.rsplit(":", 1)[-1]
        profile_path = Path("data/working/unit_profiles_v1") / sha / f"unit-{number:02d}.json"
        row["wordlist_membership"] = "unknown"
        try:
            profile = json.loads(profile_path.read_text(encoding="utf8"))
            if (profile.get("source_graph"), int(profile["unit"]), int(profile["grade"]), int(profile["volume"])) != (
                    graph, number, int(row["grade"]), int(row["volume"])):
                continue
            printed = unit_wordlist_terms(profile, maximum=10000)
            entry = next((x for x in printed if x["word"].casefold() == request.word.casefold()), None)
            if entry:
                row["wordlist_membership"] = "listed"
                row["wordlist_page"] = str(entry["wordlist_page"])
                row["wordlist_block"] = entry["source"]["block"]
            elif printed:
                row["wordlist_membership"] = "not_found"
        except (OSError, ValueError, TypeError, KeyError):
            pass
    def membership_note(row):
        status = row.get("wordlist_membership")
        if status == "listed":
            return f" Có trong Wordlist của Unit (trang PDF {row['wordlist_page']})."
        if status == "not_found":
            return " Có trong nội dung bài; chưa tìm thấy trong Wordlist của Unit."
        return " Chưa xác định được danh sách Wordlist của Unit."
    ordered_rows = sorted(
        evidence.values(), key=lambda row: (
            int(row["grade"]), int(row["volume"]),
            int(row["unit_number"]), int(row["page"]),
        ))
    rows = ordered_rows if request.all_units else ordered_rows[:request.count]
    if request.unit_number is not None and not rows:
        return build([], f"Chưa tìm thấy từ “{request.word}” trong nội dung Unit {request.unit_number}"
                     + (f" lớp {request.grade}" if request.grade else "")
                     + " từ dữ liệu đã xác minh. Không khẳng định từ không có trong sách.",
                     sparql=query, graphs=[])
    if request.all_units:
        grade_count = len({book.grade for book in books.values()})
        lines = [
            f"Đã tra cứu {len(books)} tập sách thuộc {grade_count} lớp trong "
            f"phạm vi yêu cầu. Tìm thấy {len(rows)} Unit có bằng chứng chứa "
            f"từ “{request.word}” trong nội dung bài học:",
        ]
        current_grade = None
        for row in rows:
            if row["grade"] != current_grade:
                current_grade = row["grade"]
                lines.append(f"**Lớp {current_grade}:**")
            snippet = " ".join(row["display_label"].split())
            if len(snippet) > 120:
                snippet = snippet[:117].rstrip() + "…"
            lines.append(
                f"- Tập {row['volume']}, **{row['unit']}** "
                f"— trang PDF {row['page']}. Trích: “{snippet}”" + membership_note(row)
            )
        lines.append(
            "Chỉ tính văn bản nằm trong phạm vi Unit đã xác minh từ sách gốc; "
             "Wordlist được kiểm tra riêng theo tiêu đề Unit; danh sách từ vựng không bao gồm mọi từ xuất hiện trong bài. "
            "Trùng mặt chữ không có nghĩa là mọi ngữ cảnh đều dùng cùng một nghĩa."
        )
    else:
        lines = [
            f"Tìm thấy {len(rows)}/{request.count} Unit có từ “{request.word}” "
            "trong nội dung PDF Global Success:"
        ]
        for number, row in enumerate(rows, 1):
            snippet = " ".join(row["display_label"].split())
            if len(snippet) > 180:
                snippet = snippet[:180].rstrip() + "…"
            lines.append(
                f"{number}. **Lớp {row['grade']}, tập {row['volume']} — "
                f"{row['unit']}** (trang PDF {row['page']}; "
                f"Unit bắt đầu trang {row['unit_start_page']})."
            )
            lines.append(f"   Trích đoạn nguồn: {snippet}" + membership_note(row))
        if len(rows) < request.count:
            lines.append(
                f"Chỉ có {len(rows)}/{request.count} Unit được xác minh trong phạm vi "
                "truy vấn; không lấy các Unit không có chứng cứ để lấp số lượng."
            )
    if len(matches) == _MAX_ROWS:
        lines.append("Lưu ý: truy vấn đạt giới hạn đọc trích đoạn, có thể còn Unit khác.")
    return build(rows, "\n".join(lines), sparql=query,
                 graphs=sorted({r["graph"] for r in rows}))
