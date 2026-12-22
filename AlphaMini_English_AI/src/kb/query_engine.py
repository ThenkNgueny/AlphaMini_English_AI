"""Query engine: natural-language (VI/EN) → SPARQL template → Fuseki → text rows.

Phase 7.1 (2026-09-13). KHÔNG dùng LLM/RAG — pure keyword/template matching.
Dùng chung cho `scripts/query_kb.py` CLI.

Supported patterns (case-insensitive, Vietnamese + English):
  - "vocabulary grade 3" / "từ vựng lớp 3"     → list VocabularyItem GS-GN
  - "unit N grade M" / "unit N lớp M"           → list entities of Unit N, Grade M
  - "book grade 3" / "sách lớp 3"               → list Book GS-GN-B*
  - "list grades" / "danh sách lớp"             → list 5 Grade instances
  - "list units grade 3" / "danh sách unit lớp 3" → list Unit thuộc GS-GN
  - "topic X" / "chủ đề X"                       → find Topic theo label
  - "raw SPARQL: ..."                            → pass-through (escape hatch)

Output: list of dict rows (var name → value), hoặc dict với keys: rows, columns, count, query.
"""
from __future__ import annotations

__version__ = "1.2.0"

import re
from dataclasses import dataclass

from .fuseki_client import FusekiClient

EX = "https://alphamini.edu.vn/ontology#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"

#: The catalogue graph that holds the grade / book / vocabulary index.
CATALOGUE_GRAPH = "urn:alphamini:tonghop:global-success"

#: Prefix of the per-dataset KB graphs written by the sync service.
KB_GRAPH_PREFIX = "urn:alphamini:kb:"

# Patterns (regex → handler)
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # raw SPARQL escape hatch
    (re.compile(r"^\s*raw\s+sparql\s*:\s*(.+)$", re.I), "raw"),
    # list units grade N
    (re.compile(r"\b(list|danh\s*sách)\s+(units?|unit)\s+(grade|lớp|g)\s*(\d)\b", re.I), "list_units_grade"),
    # list grades
    (re.compile(r"\b(list|danh\s*sách)\s+(grades?|lớp)\b", re.I), "list_grades"),
    # unit N grade M
    (re.compile(r"\b(unit|bài)\s*(\d+)\s+(grade|lớp|g)\s*(\d)\b", re.I), "unit_grade"),
    # vocabulary grade N
    (re.compile(r"\b(vocabulary|từ\s*vựng|vocab)\s+(grade|lớp|g)\s*(\d)\b", re.I), "vocab_grade"),
    # book grade N
    (re.compile(r"\b(book|sách)\s+(grade|lớp|g)\s*(\d)\b", re.I), "book_grade"),
    # topic X
    (re.compile(r"\b(topic|chủ\s*đề)\s+(.+)$", re.I), "topic"),
    # free-text search with source evidence (dataset scope)
    (re.compile(r"^\s*(search|tìm|tra cứu)\s+(.+)$", re.I), "search"),
    # sentences / examples of one unit inside a dataset
    (re.compile(
        r"\b(sentences?|examples?|câu|câu\s*hỏi|ví\s*dụ)\s+"
        r"(?:của\s+|trong\s+|of\s+|in\s+)?"
        r"(unit|bài|lesson)\s*(\d+)",
        re.I,
    ), "unit_sentences"),
]


@dataclass
class QueryResult:
    query: str          # SPARQL đã chạy
    columns: list[str]  # variable names
    rows: list[dict[str, str]]
    count: int
    pattern: str        # pattern matched

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "columns": self.columns,
            "rows": self.rows,
            "count": self.count,
            "pattern": self.pattern,
        }


def _sparql_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _vocab_grade(grade_n: int) -> tuple[str, list[str]]:
    """List VocabularyItem thuộc GS-GN (qua Book.partOfGrade).

    Books/Vocab/Topic đều ở TongHop named graph. Book link tới Grade qua
    ``ex:partOfGrade``. VocabularyItem link tới Unit (không phải Book)
    qua ``ex:partOfUnit`` — phải traverse: Grade → Book → Unit → Vocab.
    """
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?vocab ?lemma ?pos ?ipa ?unit WHERE {{
  GRAPH <urn:alphamini:tonghop:global-success> {{
    ?grade a ex:Grade ;
           ex:slug "gs-g{grade_n}" .
    ?book ex:partOfGrade ?grade ;
          a ex:Book .
    ?unit ex:partOfBook ?book ;
          a ex:Unit .
    ?vocab ex:partOfUnit ?unit ;
           a ex:VocabularyItem ;
           rdfs:label ?lemma .
    OPTIONAL {{ ?vocab ex:pos ?pos }}
    OPTIONAL {{ ?vocab ex:ipa ?ipa }}
  }}
}}
ORDER BY ?unit ?lemma
LIMIT 200
""".strip()
    return sparql, ["vocab", "lemma", "pos", "ipa", "unit"]


def _unit_grade(unit_n: int, grade_n: int) -> tuple[str, list[str]]:
    """List entities của Unit N trong GS-GN."""
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?unit ?title ?book WHERE {{
  GRAPH <urn:alphamini:tonghop:global-success> {{
    ?grade a ex:Grade ;
           ex:slug "gs-g{grade_n}" .
    ?book ex:partOfGrade ?grade ;
          a ex:Book .
    ?unit ex:partOfBook ?book ;
          a ex:Unit ;
          ex:unitNumber {unit_n} .
    OPTIONAL {{ ?unit ex:unitTitle ?title }}
  }}
}}
ORDER BY ?book
LIMIT 50
""".strip()
    return sparql, ["unit", "title", "book"]


def _list_units_grade(grade_n: int) -> tuple[str, list[str]]:
    """List tất cả Unit thuộc GS-GN (qua any Book trong Grade)."""
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?unit ?unitNumber ?title ?book WHERE {{
  GRAPH <urn:alphamini:tonghop:global-success> {{
    ?grade a ex:Grade ;
           ex:slug "gs-g{grade_n}" .
    ?book ex:partOfGrade ?grade ;
          a ex:Book .
    ?unit ex:partOfBook ?book ;
          a ex:Unit ;
          ex:unitNumber ?unitNumber .
    OPTIONAL {{ ?unit ex:unitTitle ?title }}
  }}
}}
ORDER BY ?book ?unitNumber
LIMIT 100
""".strip()
    return sparql, ["unit", "unitNumber", "title", "book"]


def _list_grades() -> tuple[str, list[str]]:
    """List 5 Grade instances GS-G1..GS-G5.

    Grade instances ở default graph (đã upload standalone trong TBox loader).
    """
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?grade ?label WHERE {{
  ?grade a ex:Grade ;
         ex:slug ?slug .
  FILTER (STRSTARTS(?slug, 'gs-g'))
  OPTIONAL {{ ?grade rdfs:label ?label }}
}}
ORDER BY ?slug
""".strip()
    return sparql, ["grade", "label"]


def _book_grade(grade_n: int) -> tuple[str, list[str]]:
    """List Book thuộc GS-GN.

    Book identifier ở TongHop là ``ex:slug`` (vd ``gs-g1-b1``), không có
    ``ex:bookId`` (predicate này chỉ dùng cho Book instances mới ingest).
    """
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?book ?slug WHERE {{
  GRAPH <urn:alphamini:tonghop:global-success> {{
    ?grade a ex:Grade ;
           ex:slug "gs-g{grade_n}" .
    ?book ex:partOfGrade ?grade ;
          a ex:Book ;
          ex:slug ?slug .
  }}
}}
ORDER BY ?slug
""".strip()
    return sparql, ["book", "slug"]


def _resolve_dataset_graph(
    fc: FusekiClient,
    dataset_hint: str | None = None,
) -> str | None:
    """Find the KB named graph of a dataset.

    The sync service writes one named graph per Dataset + KB version.
    When the caller does not name a dataset, the most recently written
    graph of this project is used, so a plain question still answers
    from the freshly ingested content.

    Args:
        fc: a Fuseki client.
        dataset_hint: optional dataset id (``ds-...``) or a substring.

    Returns:
        The graph URI, or ``None`` when no KB graph exists.
    """
    try:
        graphs = fc.list_graphs()
    except Exception:
        return None

    candidates = [g for g in graphs if g.startswith(KB_GRAPH_PREFIX)]
    if not candidates:
        return None
    if dataset_hint:
        hinted = [g for g in candidates if dataset_hint in g]
        if not hinted:
            # Explicit scopes must never silently fall back to another book.
            return None
        candidates = hinted
    # The graph URI ends with the timestamp of the content change, so a
    # plain string sort is a chronological sort: the last one is the
    # most recent dataset.
    #
    # The URI is ``<prefix><dataset_id>:<kb_version>:<timestamp>``, so a
    # string sort orders by the **dataset id** first and the timestamp
    # only breaks a tie — that picked a *different* dataset, not the
    # newest one.  The timestamp is therefore extracted and compared
    # numerically.
    def _stamp(graph: str) -> tuple[str, str]:
        tail = graph.rsplit(":", 1)[-1]
        return (tail, graph)

    candidates.sort(key=_stamp)
    for graph in reversed(candidates):
        try:
            if fc.count_triples(graph) > 0:
                return graph
        except Exception:
            continue
    # A graph whose size could not be verified is not a safe evidence source.
    return None


def _search_in_graph(graph: str, term: str) -> tuple[str, list[str]]:
    """Search the learning material of one dataset graph.

    Returns the sentences / vocabulary / headings that contain the
    term, together with the page they come from, so the answer can be
    traced back to the PDF.

    Two label carriers are searched:

    * ``rdfs:label`` — the *entities* (SentencePattern, VocabularyItem,
      Lesson, Unit, Activity).  Only 11 of the 266 records of a real
      book become entities, so this alone misses almost everything.
    * ``ex:labelEn`` on a ``SourceBlock`` — the *content* itself.  The
      book text ("I have a school bag. It is brown.") lives here, and
      searching only the entities made ``search school bag`` answer
      "not found" while the sentence was right there in the graph.

    The entity kind is derived with ``OPTIONAL`` + ``COALESCE`` instead
    of ``IF(EXISTS ...)``: Jena does not accept ``EXISTS`` inside an
    expression, so the previous form was a parse error.
    """
    safe = _sparql_escape(term.strip())
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?kind ?label ?page ?pageNumber ?unit ?block WHERE {{
  GRAPH <{graph}> {{
    {{ ?subject rdfs:label ?label . }}
    UNION
    {{ ?subject a ex:SourceBlock ; ex:labelEn ?label . }}
    FILTER (regex(str(?label), "{safe}", "i"))
    OPTIONAL {{ ?subject a ex:VocabularyItem . BIND("vocabulary" AS ?isVocab) }}
    OPTIONAL {{ ?subject a ex:SentencePattern . BIND("sentence_pattern" AS ?isPattern) }}
    OPTIONAL {{ ?subject a ex:Activity . BIND("activity" AS ?isActivity) }}
    OPTIONAL {{ ?subject a ex:Lesson . BIND("lesson" AS ?isLesson) }}
    OPTIONAL {{ ?subject a ex:Unit . BIND("unit" AS ?isUnit) }}
    OPTIONAL {{ ?subject a ex:SourceBlock . BIND("content" AS ?isContent) }}
    BIND (COALESCE(?isVocab, ?isPattern, ?isActivity, ?isLesson, ?isUnit, ?isContent, "other") AS ?kind)
    OPTIONAL {{ ?subject ex:sourcePage ?page }}
    OPTIONAL {{ ?subject ex:partOfPage ?page }}
    OPTIONAL {{ ?page ex:pageNumber ?pageNumber }}
    OPTIONAL {{ ?subject ex:pageNumber ?pageNumber }}
    OPTIONAL {{ ?subject ex:partOfUnit ?unit }}
    OPTIONAL {{ ?subject ex:sourceBlock ?block }}
  }}
}}
ORDER BY ?pageNumber
LIMIT 50
""".strip()
    return sparql, ["kind", "label", "page", "pageNumber", "unit", "block"]


def _unit_sentences_in_graph(
    graph: str, unit_number: int
) -> tuple[str, list[str]]:
    """List the sentences / examples that belong to one unit."""
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?label ?kind ?pageNumber ?block WHERE {{
  GRAPH <{graph}> {{
    ?unit a ex:Unit ;
          ex:unitNumber {int(unit_number)} .
    ?entity ex:partOfUnit ?unit ;
            rdfs:label ?label .
    OPTIONAL {{ ?entity a ex:VocabularyItem . BIND("vocabulary" AS ?isVocab) }}
    OPTIONAL {{ ?entity a ex:SentencePattern . BIND("sentence_pattern" AS ?isPattern) }}
    BIND (COALESCE(?isVocab, ?isPattern, "example") AS ?kind)
    OPTIONAL {{ ?entity ex:sourcePage ?page }}
    OPTIONAL {{ ?page ex:pageNumber ?pageNumber }}
    OPTIONAL {{ ?entity ex:sourceBlock ?block }}
  }}
}}
ORDER BY ?pageNumber ?label
LIMIT 100
""".strip()
    return sparql, ["label", "kind", "pageNumber", "block"]


def _topic(topic_text: str) -> tuple[str, list[str]]:
    """Find Topic entities theo label substring match (case-insensitive)."""
    safe = _sparql_escape(topic_text.strip())
    sparql = f"""
PREFIX ex: <{EX}>
PREFIX rdfs: <{RDFS}>
SELECT ?topic ?label WHERE {{
  GRAPH <urn:alphamini:tonghop:global-success> {{
    ?topic a ex:Topic ;
           rdfs:label ?label .
    FILTER (regex(?label, "{safe}", "i"))
  }}
}}
LIMIT 20
""".strip()
    return sparql, ["topic", "label"]


def parse_and_query(
    question: str,
    fc: FusekiClient | None = None,
    dataset: str | None = None,
) -> QueryResult:
    """Parse natural-language question → SPARQL → execute → return text rows.

    Args:
        question: User query (VI/EN, case-insensitive).
        fc: Optional FusekiClient (default tạo mới với AlphaminiEnglishAi).
        dataset: Optional dataset id (or a substring of it) that scopes the
            question to one Dataset's KB graph.  Without it the most
            recently published dataset graph is used.

    Returns:
        QueryResult với query/columns/rows/count/pattern.
    """
    if fc is None:
        fc = FusekiClient(dataset="AlphaminiEnglishAi")

    question = question.strip()
    if not question:
        return QueryResult(
            query="", columns=[], rows=[], count=0,
            pattern="empty",
        )

    # The dataset scope is resolved once and reused by every pattern.
    scoped_graph = _resolve_dataset_graph(fc, dataset)

    # Try patterns
    for pat, name in _PATTERNS:
        m = pat.search(question)
        if not m:
            continue
        if name == "raw":
            sparql = m.group(1).strip()
            cols = _extract_columns(sparql)
        elif name == "list_units_grade":
            grade_n = int(m.group(4))
            sparql, cols = _list_units_grade(grade_n)
        elif name == "list_grades":
            sparql, cols = _list_grades()
        elif name == "unit_grade":
            unit_n = int(m.group(2))
            grade_n = int(m.group(4))
            sparql, cols = _unit_grade(unit_n, grade_n)
        elif name == "vocab_grade":
            grade_n = int(m.group(3))
            sparql, cols = _vocab_grade(grade_n)
        elif name == "book_grade":
            grade_n = int(m.group(3))
            sparql, cols = _book_grade(grade_n)
        elif name == "topic":
            topic_text = m.group(2).strip()
            sparql, cols = _topic(topic_text)
        elif name == "search":
            term = m.group(2).strip()
            if not scoped_graph:
                return QueryResult(
                    query="", columns=[], rows=[], count=0,
                    pattern="search:no_dataset_graph",
                )
            sparql, cols = _search_in_graph(scoped_graph, term)
        elif name == "unit_sentences":
            unit_n = int(m.group(3))
            if not scoped_graph:
                return QueryResult(
                    query="", columns=[], rows=[], count=0,
                    pattern="unit_sentences:no_dataset_graph",
                )
            sparql, cols = _unit_sentences_in_graph(scoped_graph, unit_n)
        else:
            continue

        # Execute
        try:
            res = fc.query(sparql)
            bindings = res.get("results", {}).get("bindings", [])
            rows = []
            for b in bindings:
                row = {k: b[k]["value"] for k in b}
                rows.append(row)
            return QueryResult(
                query=sparql,
                columns=cols,
                rows=rows,
                count=len(rows),
                pattern=name,
            )
        except Exception as e:
            return QueryResult(
                query=sparql, columns=cols, rows=[], count=0,
                pattern=f"{name}:error:{e}",
            )

    # Fallback: không match pattern nào → truy vấn qua QA pipeline mới
    # (PHASE 20).  Intent + entity + graph scope của ``src/question_answering``
    # hiểu câu hỏi tự nhiên ("trang 68", "Unit 10", "từ vựng lớp 3") tốt hơn
    # regex ở trên; path cũ vẫn được giữ nguyên cho các pattern riêng.
    qa_result = _qa_fallback(question, fc, dataset)
    if qa_result is not None:
        return qa_result

    # Không match pattern nào → trả hint
    return QueryResult(
        query="", columns=[], rows=[], count=0,
        pattern="nomatch",
    )


def _qa_fallback(
    question: str,
    fc: FusekiClient,
    dataset: str | None,
) -> QueryResult | None:
    """Run the question through the PHASE 20 QA pipeline.

    Returns ``None`` when the QA layer has no plan for the question, so
    the caller can keep its own "nomatch" behaviour.
    """
    try:
        from src.question_answering.service import QAService
    except Exception:  # pragma: no cover - import guard
        return None

    try:
        qa = QAService(fuseki_client=fc)
        result = qa.ask(question)
    except Exception as exc:  # noqa: BLE001 - never break the CLI chat
        return QueryResult(
            query="", columns=[], rows=[], count=0,
            pattern=f"qa:error:{exc}",
        )

    if result.error is not None or not result.sparql_query:
        return None
    return QueryResult(
        query=result.sparql_query,
        columns=list(result.rows[0].keys()) if result.rows else [],
        rows=result.rows,
        count=len(result.rows),
        pattern=f"qa:{result.planned.template_id}" if result.planned else "qa",
    )


def _extract_columns(sparql: str) -> list[str]:
    """Best-effort extract ?var từ SELECT clause (cho raw passthrough)."""
    m = re.search(r"SELECT\s+(.+?)\s+WHERE", sparql, re.I | re.S)
    if not m:
        return []
    select_part = m.group(1)
    return re.findall(r"\?(\w+)", select_part)


# Convenience formatter cho terminal/UI
def format_result_table(result: QueryResult) -> str:
    """Format QueryResult thành text table (cho terminal)."""
    if result.pattern == "empty":
        return "(empty query)"
    if result.pattern == "nomatch":
        return (
            "(không match pattern nào. Thử:\n"
            '  - "vocabulary grade 3" / "từ vựng lớp 3"\n'
            '  - "unit 5 grade 3" / "bài 5 lớp 3"\n'
            '  - "book grade 3" / "sách lớp 3"\n'
            '  - "list grades" / "danh sách lớp"\n'
            '  - "list units grade 3"\n'
            '  - "topic X" / "chủ đề X"\n'
            '  - "raw sparql: SELECT ..." (escape hatch)\n)'
        )
    if result.count == 0:
        return f"(0 rows — pattern={result.pattern})"

    # Text table
    col_widths = {c: len(c) for c in result.columns}
    for row in result.rows:
        for c in result.columns:
            v = row.get(c, "")
            # Strip URI prefix cho dễ đọc
            if v.startswith("https://"):
                v = v.rsplit("/", 1)[-1].replace("-", " ")
            col_widths[c] = max(col_widths[c], min(len(v), 60))

    lines = []
    header = " | ".join(c.ljust(col_widths[c]) for c in result.columns)
    sep = "-+-".join("-" * col_widths[c] for c in result.columns)
    lines.append(header)
    lines.append(sep)
    for row in result.rows:
        cells = []
        for c in result.columns:
            v = row.get(c, "")
            if v.startswith("https://"):
                v = v.rsplit("/", 1)[-1].replace("-", " ")
            cells.append(v[:60].ljust(col_widths[c]))
        lines.append(" | ".join(cells))
    lines.append("")
    lines.append(f"({result.count} rows, pattern={result.pattern})")
    return "\n".join(lines)
