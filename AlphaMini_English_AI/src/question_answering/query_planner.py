"""QA query planner — Phase 5 + Phase 11.9 + PHASE 20.

Intent + entities -> SPARQL template + parameters.

PHASE 20 changes
-----------------
The planner used to know **seven** templates, all of them about Units,
Grades and vocabulary counts.  A question about *the content of a page*
had no template at all, so the only plan it could produce was a Unit
list — and the answer was a list of Unit names.

The planner now derives the template from **both** the intent (what the
user wants) and the scope (which page / lesson / unit / book), and it
keeps every constraint the user stated:

* the book (grade + volume) filters the Book,
* the unit filters ``ex:unitNumber``,
* the lesson filters ``ex:orderInUnit``,
* the page filters ``ex:pageNumber``,
* the content type filters the entity class.

Every template only uses predicates and classes that exist in
``ontology/education.ttl`` and that are actually published in Fuseki —
the shapes were verified against the live dataset graphs before the
templates were written.

Layer: src/question_answering/query_planner.py
"""

from __future__ import annotations

__version__ = "2.1.0"

import re
from dataclasses import dataclass, field
from typing import Any

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .graph_scope import CATALOGUE_GRAPH


@dataclass
class PlannedQuery:
    """Mot query SPARQL da duoc len ke hoach."""

    sparql: str
    template_id: str
    confidence: float
    params: dict[str, Any]
    description: str
    #: The named graphs the query reads from.
    graphs: list[str] = field(default_factory=list)


# Phase 11.9 B: GRAPH wrapper de query TongHop data graph (co 511 vocab, 76 unit, 7 book).
# Multi-graph: mac dinh chi TongHop. App/web co the inject them graphs tu
# ingest_job.fuseki_graph_uri de hoi dap ca tren du lieu upload.
_DEFAULT_GRAPHS: list[str] = ["urn:alphamini:tonghop:global-success"]

_EX_PREFIX = "PREFIX ex: <https://alphamini.edu.vn/ontology#>"
_RDFS_PREFIX = "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>"


def _catalogue_only(graphs: list[str]) -> list[str]:
    """The catalogue graph alone.

    The catalogue is the **index of the series**: one entry per Book,
    per Unit and per vocabulary item of the whole series.  The Dataset
    graphs hold the content that was *extracted from the page text* of
    one PDF.  A query that asks for "the units of grade 3" or "the
    vocabulary of grade 3" must therefore read the catalogue only —
    mixing the two sources lists the same Unit twice (once from the
    catalogue, once from the Dataset) and mixes OCR noise into the
    vocabulary.
    """
    catalogue = [g for g in graphs if g == CATALOGUE_GRAPH]
    return catalogue or [CATALOGUE_GRAPH]


def _wrap_graph(sparql_body: str, graphs: list[str] | None = None) -> str:
    """Wrap phan SELECT/WHERE vao GRAPH block(s).

    Su dung regex xac dinh body cua WHERE block (giu nguyen indent goc).
    Neu ``graphs`` co 1 URI: ``GRAPH <g> { ... }``.
    Neu nhieu URI: ``GRAPH ?g { ... } FILTER (?g IN (<a>, <b>, ...))``.
    """
    graphs = graphs or _DEFAULT_GRAPHS
    import re as _re
    # Match WHERE { ... } - greedy den } cuoi cung truoc ORDER BY / LIMIT / EOF.
    pat = _re.compile(
        r"(WHERE\s*\{\s*\n)(.*?)(\})\s*(ORDER\s+BY|LIMIT|OFFSET|\Z)",
        _re.DOTALL | _re.IGNORECASE,
    )

    def _indent_block(text: str) -> str:
        lines = text.split("\n")
        out: list[str] = []
        for ln in lines:
            out.append("  " + ln if ln.strip() else ln)
        return "\n".join(out)

    def _sub(m: _re.Match[str]) -> str:
        head, body, close, tail = m.group(1), m.group(2), m.group(3), m.group(4)
        indented = _indent_block(body).rstrip("\n")
        if len(graphs) == 1:
            inner = f"GRAPH <{graphs[0]}> {{\n{indented}\n}}\n{close}"
        else:
            values = ", ".join(f"<{g}>" for g in graphs)
            # Dung bien ?__kg (khong trung ?g cua templates LIST_UNITS_BY_GRADE)
            # de tranh shadowing. FILTER phai nam trong WHERE group (Jena).
            inner = (
                f"GRAPH ?__kg {{\n{indented}\n}}\n"
                f"  FILTER (?__kg IN ({values}))\n{close}"
            )
        return f"{head}{inner} {tail}"

    return pat.sub(_sub, sparql_body)


def _wrap_cross_graph(
    sparql_body: str,
    graphs: list[str] | None = None,
    catalogue_block: str = "",
) -> str:
    """Wrap a body that must read from **two** kinds of graph.

    The catalogue graph holds the *series index* (the title of a Unit, the
    vocabulary of a whole book); the Dataset graph holds the *page
    content* of one ingested PDF.  A question about "Unit 10" needs both:
    the Unit node of the Dataset (to find its lessons and activities)
    and the title of that Unit from the catalogue.

    The two patterns therefore live in **separate** ``GRAPH`` blocks —
    a single ``GRAPH ?g { ... }`` would force both halves into the same
    graph, and the join would never match.

    Args:
        sparql_body: the Dataset-side pattern (without the WHERE).
        graphs: the Dataset graphs to read.
        catalogue_block: a complete SPARQL fragment that reads the
            catalogue, e.g. ``OPTIONAL { GRAPH <cat> { ... } }``.  When
            empty the body is wrapped exactly like :func:`_wrap_graph`.
    """
    graphs = graphs or _DEFAULT_GRAPHS
    if not catalogue_block:
        return _wrap_graph(sparql_body, graphs=graphs)

    import re as _re
    pat = _re.compile(
        r"(WHERE\s*\{\s*\n)(.*?)(\})\s*(ORDER\s+BY|LIMIT|OFFSET|\Z)",
        _re.DOTALL | _re.IGNORECASE,
    )

    def _indent_block(text: str) -> str:
        return "\n".join(
            ("  " + ln if ln.strip() else ln) for ln in text.split("\n")
        )

    def _sub(m: _re.Match[str]) -> str:
        head, body, close, tail = m.group(1), m.group(2), m.group(3), m.group(4)
        indented = _indent_block(body).rstrip("\n")
        catalogue = _indent_block(catalogue_block.strip()).rstrip("\n")
        if len(graphs) == 1:
            dataset = f"GRAPH <{graphs[0]}> {{\n{indented}\n}}"
        else:
            values = ", ".join(f"<{g}>" for g in graphs)
            dataset = (
                f"GRAPH ?__kg {{\n{indented}\n}}\n"
                f"  FILTER (?__kg IN ({values}))"
            )
        inner = f"{catalogue}\n{dataset}\n{close}"
        return f"{head}{inner} {tail}"

    return pat.sub(_sub, sparql_body)


# ---------------------------------------------------------------------------
# Legacy templates (Phase 11.9) — catalogue index
# ---------------------------------------------------------------------------

# --- LIST_GRADES — list all Grade entities ---
_T_LIST_GRADES = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?grade ?num ?label WHERE {
  ?grade a ex:Grade .
  ?grade ex:gradeNumber ?num .
  OPTIONAL { ?grade ex:labelEn ?label }
}
ORDER BY ?num
"""


# --- BOOK_INFO — the overview of one Book ---
# The Unit list of a Book comes from the **catalogue** only: the
# catalogue is the index of the series and carries the *title* of every
# Unit.  A Dataset graph only holds the Units that were ingested, and
# its Unit nodes have no title — reading both would list the same Unit
# twice (once titled, once untitled).
_T_BOOK_INFO = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?unit ?num ?label ?bookLabel WHERE {
  ?unit a ex:Unit ;
        ex:partOfBook ?book .
  ?book ex:slug ?slug .
  OPTIONAL { ?unit ex:unitNumber ?num }
  OPTIONAL { ?unit ex:labelEn ?label }
  OPTIONAL { ?book ex:labelVi ?bookLabel }
  FILTER (?slug = "{book_slug}")
}
ORDER BY ?num
LIMIT 100
"""


# --- LIST_UNITS_BY_GRADE — units theo grade ---
# The volume filter is optional: a grade can have more than one book
# ("Grade 3" = Tap 1 + Tap 2), so a question that names a volume must
# be able to narrow the list down to that book.
#
# The query reads the **catalogue** graph only: the catalogue is the
# index of the series (one Unit per Unit of the whole book), while a
# Dataset graph holds only the Units that were *ingested* — mixing the
# two would list a Unit twice.
_T_LIST_UNITS_BY_GRADE = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?unit ?num ?label ?bookLabel WHERE {
  ?unit a ex:Unit .
  ?unit ex:partOfGrade ?g .
  ?g ex:gradeNumber ?gn .
  ?unit ex:unitNumber ?num .
  ?unit ex:partOfBook ?book .
  OPTIONAL { ?book ex:labelVi ?bookLabel }
  OPTIONAL { ?unit ex:labelEn ?label }
  FILTER (?gn = {grade})
{volume_filter}}
ORDER BY ?bookLabel ?num
"""


# --- LIST_UNITS_NO_FILTER — fallback khi LIST_UNITS khong co entities ---
_T_LIST_UNITS_NO_FILTER = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?unit ?num ?label WHERE {
  ?unit a ex:Unit .
  ?unit ex:unitNumber ?num .
  OPTIONAL { ?unit ex:labelEn ?label }
}
ORDER BY ?num
LIMIT 50
"""


# --- LIST_UNITS_BY_NUMBER — the same query, filtered to one unit ---
# The filter has to live *inside* the WHERE block: a FILTER after the
# closing brace is not part of the group graph pattern and makes the
# whole query a SPARQL parse error.
_T_LIST_UNITS_BY_NUMBER = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?unit ?num ?label WHERE {
  ?unit a ex:Unit .
  ?unit ex:unitNumber ?num .
  OPTIONAL { ?unit ex:labelEn ?label }
  FILTER (?num = {unit_number})
}
ORDER BY ?num
LIMIT 50
"""


# --- COUNT_UNITS_BY_GRADE ---
_T_COUNT_UNITS_BY_GRADE = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT (COUNT(DISTINCT ?unit) AS ?n) WHERE {
  ?unit a ex:Unit .
  ?unit ex:partOfGrade ?g .
  ?g ex:gradeNumber ?gn .
  FILTER (?gn = {grade})
}
"""


# --- LIST_VOCAB_ALL — fallback list vocab ---
# The vocabulary of a book lives in the **catalogue** graph, joined
# through ``ex:partOfUnit`` -> ``ex:partOfBook``.  The Dataset graphs
# hold the vocabulary that was *extracted from the page text*, which is
# OCR noise for a question that asks for "the vocabulary of grade 3" —
# so the catalogue is the right source here, and the grade / volume
# filter narrows it to the book the question names.
_T_LIST_VOCAB_ALL = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?vocab ?label ?bookLabel WHERE {
  ?vocab a ex:VocabularyItem .
  ?vocab ex:partOfUnit ?unit .
  ?unit ex:partOfBook ?book .
  OPTIONAL { ?book ex:labelVi ?bookLabel }
  OPTIONAL { ?vocab ex:labelEn ?label }
{book_filters}}
ORDER BY ?bookLabel ?label
LIMIT 100
"""


# --- LIST_VOCAB_BY_PAGE — KB co SourcePage (Phase 13 PAGE PROVENANCE) ---
# Phase 12 truocdung chain ``?vocab ex:sourceBlock ?block ; ex:partOfPage ?page``
# nhung ``ex:partOfPage`` chua duoc khai bao trong TBox -> chain broken.
# Phase 13 da them ``ex:partOfPage`` (FunctionalProperty SourceBlock->SourcePage)
# VA link truc tiep ``VocabularyItem ex:sourcePage SourcePage``. Hai cau truc
# cung ton tai; query dung OPTIONAL chain de tuong thich ca 2 cach:
_T_LIST_VOCAB_BY_PAGE = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?vocab ?label WHERE {
  {
  ?vocab a ex:VocabularyItem .
  # The word may be printed on several pages (M03.3): the pages it
  # appears on are published through ex:appearsOnPage.
  {
    ?vocab ex:appearsOnPage ?page .
  }
  UNION
  {
    # Path truc tiep vocab -> SourcePage (Phase 13, uu tien).
    ?vocab ex:sourcePage ?page .
  }
  UNION
  {
    # Path chain qua SourceBlock (fallback cho du lieu cu).
    ?vocab ex:sourceBlock ?block .
    ?block ex:partOfPage ?page .
  }
  }
  UNION
  {
    # Vocabulary classified in the PDF remains retrievable as SourceBlock
    # even without a safely grounded Unit/Lesson mapped VocabularyItem.
    ?vocab a ex:SourceBlock ;
           ex:sourceContentType "vocabulary" ;
           ex:partOfPage ?page .
    ?vocab ex:labelEn ?blockLabel .
    # Only suppress source text when a mapped vocabulary entity preserves
    # the EXACT full label; split alternatives must remain visible.
    FILTER NOT EXISTS {
      ?mapped a ex:VocabularyItem ; ex:sourceBlock ?vocab ; ex:labelEn ?mappedLabel .
      FILTER(LCASE(STR(?mappedLabel)) = LCASE(STR(?blockLabel)))
    }
  }
  ?page ex:pageNumber ?pn .
  OPTIONAL { ?vocab ex:labelEn ?label }
  FILTER (?pn = {page})
}
ORDER BY ?label
LIMIT 100
"""


# ---------------------------------------------------------------------------
# PHASE 20 templates — page / lesson / unit content
# ---------------------------------------------------------------------------

#: The entity classes the content templates may return.  Every class in
#: this list exists in ``ontology/education.ttl``.
_CONTENT_CLASSES = (
    "ex:VocabularyItem",
    "ex:Activity",
    "ex:Lesson",
    "ex:Track",
    "ex:SentencePattern",
    "ex:Section",
    "ex:Unit",
    "ex:Exercise",
    "ex:Dialogue",
)

#: ``content type -> entity classes``.  A *dialogue* in this corpus is
#: published as a ``SentencePattern`` (the textbook prints the exchange
#: line by line); ``ex:Dialogue`` stays in the list so a future Dataset
#: that publishes real Dialogue nodes is answered without a code change.
_CONTENT_TYPE_CLASSES: dict[str, tuple[str, ...]] = {
    "vocabulary": ("ex:VocabularyItem",),
    "activity": ("ex:Activity",),
    "exercise": ("ex:Exercise",),
    "dialogue": ("ex:SentencePattern", "ex:Dialogue"),
    "track": ("ex:Track",),
    "review": ("ex:Section",),
    "lesson": ("ex:Lesson",),
    "unit": ("ex:Unit",),
}

#: The page blocks *and* the entities that live on that page.
#
# A page is the one scope where both the raw text and the typed
# entities are needed: the question "describe the lesson content and
# activities on page 68" needs the sentences ("It's break time.") and
# the entities (Lesson 1, the four vocabulary items) of that page.
#
# ``{unit_constraint}`` is the **Unit filter** of the question.  A page
# belongs to a Unit through three relations — the Unit starts there
# (``ex:sourcePage``), or an entity of the Unit is published there
# (``ex:partOfUnit`` + ``ex:sourcePage`` / ``ex:appearsOnPage``).  The
# filter therefore keeps the Unit a *condition* of the retrieval, as
# the question asked for, instead of dropping it once the page is
# known.
#
# The owning Unit is also reported back (OPTIONAL) so the answer can
# say which Unit the page belongs to.
_T_PAGE_CONTENT = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT DISTINCT ?kind ?label ?text ?uri ?pageNum ?pdf ?unitNum ?unitTitle WHERE {
  ?page a ex:SourcePage ;
        ex:pageNumber ?pageNum .
  FILTER (?pageNum = {page})
  OPTIONAL { ?page ex:pdfFilename ?pdf }
{unit_constraint}
  OPTIONAL {
    ?owner a ex:Unit ;
           ex:unitNumber ?ownerNum ;
           ex:partOfBook ?book .
    OPTIONAL { ?owner ex:labelEn ?ownerLabel }
{book_filters}
    { ?owner ex:sourcePage ?page }
    UNION
    { ?own1 ex:partOfUnit ?owner ; ex:sourcePage ?page }
    UNION
    { ?own2 ex:partOfUnit ?owner ; ex:appearsOnPage ?page }
    BIND(?ownerNum AS ?unitNum)
    BIND(?ownerLabel AS ?unitTitle)
  }
  {
    ?block ex:partOfPage ?page ;
           ex:labelEn ?text .
    BIND("0" AS ?ord)
    BIND("SourceBlock" AS ?kind)
    BIND(?text AS ?label)
    BIND(?block AS ?uri)
  }
  UNION
  {
    ?ent a ?etype ;
         ?link ?page .
    FILTER (?etype IN ({types}))
    FILTER (?link IN (ex:sourcePage, ex:appearsOnPage))
    OPTIONAL { ?ent rdfs:label ?rdfsLabel }
    OPTIONAL { ?ent ex:labelEn ?labelEn }
    BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
    BIND("1" AS ?ord)
    BIND(?etype AS ?kind)
    BIND(?ent AS ?uri)
    BIND("" AS ?text)
  }
}
ORDER BY ?ord ?uri
LIMIT 300
"""


#: Source-backed dialogue lookup. A+B utterances in exercises may be
#: classified as grammar rather than dialogue by OCR; we include those
#: SPEAKER-LABELED utterances only, not arbitrary grammar text.
_T_DIALOGUE_SOURCE_BY_PAGE = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?kind ?label ?uri ?pageNum ?pdf WHERE {
  ?page a ex:SourcePage ;
        ex:pageNumber ?pageNum .
  FILTER(?pageNum = {page})
  OPTIONAL { ?page ex:pdfFilename ?pdf }
  ?block a ex:SourceBlock ;
         ex:partOfPage ?page ;
         ex:labelEn ?label ;
         ex:sourceContentType ?sourceKind .
  FILTER(
    (
      ?sourceKind = "dialogue" &&
      (
        CONTAINS(STR(?label), "A:") || CONTAINS(STR(?label), "B:") ||
        CONTAINS(STR(?label), ".") || CONTAINS(STR(?label), "?") ||
        CONTAINS(STR(?label), "!")
      )
    ) ||
    (
      ?sourceKind = "grammar" &&
      (CONTAINS(STR(?label), "A:") || CONTAINS(STR(?label), "B:"))
    )
  )
  # Filter OCR fragments such as 'Lesson 1' misclassified as dialogue.
  FILTER(!STRSTARTS(LCASE(STR(?label)), "lesson "))
  FILTER(!STRSTARTS(LCASE(STR(?label)), "unit "))
  FILTER(!STRSTARTS(LCASE(STR(?label)), "review "))
  BIND(ex:Dialogue AS ?kind)
  BIND(?block AS ?uri)
}
ORDER BY ?uri
LIMIT 200
"""

#: Entities of a given content type that live on a given page.
_T_CONTENT_BY_PAGE = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT DISTINCT ?kind ?label ?uri ?pageNum ?pdf ?unitNum ?unitTitle WHERE {
  ?page a ex:SourcePage ;
        ex:pageNumber ?pageNum .
  FILTER (?pageNum = {page})
  OPTIONAL { ?page ex:pdfFilename ?pdf }
{unit_constraint}
  OPTIONAL {
    ?owner a ex:Unit ;
           ex:unitNumber ?ownerNum ;
           ex:partOfBook ?book .
    OPTIONAL { ?owner ex:labelEn ?ownerLabel }
{book_filters}
    { ?owner ex:sourcePage ?page }
    UNION
    { ?own1 ex:partOfUnit ?owner ; ex:sourcePage ?page }
    UNION
    { ?own2 ex:partOfUnit ?owner ; ex:appearsOnPage ?page }
    BIND(?ownerNum AS ?unitNum)
    BIND(?ownerLabel AS ?unitTitle)
  }
  ?ent a ?etype ;
       ?link ?page .
  FILTER (?etype IN ({types}))
  FILTER (?link IN (ex:sourcePage, ex:appearsOnPage))
  OPTIONAL { ?ent rdfs:label ?rdfsLabel }
  OPTIONAL { ?ent ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  BIND(?etype AS ?kind)
  BIND(?ent AS ?uri)
}
ORDER BY ?label ?uri
LIMIT 200
"""


#: Entities of a given content type inside one Unit of one Book.
_T_CONTENT_BY_UNIT = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?kind ?label ?uri ?unitNum ?pageNum WHERE {
  ?unit a ex:Unit ;
        ex:unitNumber ?unitNum ;
        ex:partOfBook ?book .
  FILTER (?unitNum = {unit_number})
{book_filters}  {
    ?ent a ?etype ;
         ex:partOfUnit ?unit .
    FILTER (?etype IN ({types}))
  }
  UNION
  {
    ?ent a ex:VocabularyItem ;
         ex:relatedTo ?track .
    ?track ex:partOfUnit ?unit .
    BIND(ex:VocabularyItem AS ?etype)
  }
  UNION
  {
    ?unit ex:hasVocabulary ?ent .
    ?ent a ex:VocabularyItem .
    BIND(ex:VocabularyItem AS ?etype)
  }
  OPTIONAL { ?ent rdfs:label ?rdfsLabel }
  OPTIONAL { ?ent ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  BIND(?etype AS ?kind)
  BIND(?ent AS ?uri)
  OPTIONAL {
    ?ent ex:sourcePage ?page .
    ?page ex:pageNumber ?pageNum .
  }
}
ORDER BY ?kind ?label
LIMIT 300
"""


#: Entities of a given content type inside one Lesson of one Unit.
_T_CONTENT_BY_LESSON = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?kind ?label ?uri ?unitNum ?lessonOrd ?pageNum WHERE {
  ?unit a ex:Unit ;
        ex:unitNumber ?unitNum ;
        ex:partOfBook ?book .
  FILTER (?unitNum = {unit_number})
{book_filters}  ?lesson a ex:Lesson ;
          ex:partOfUnit ?unit ;
          ex:orderInUnit ?lessonOrd .
  FILTER (?lessonOrd = {lesson_number})
  {
    ?ent a ?etype ;
         ex:belongsTo ?lesson .
    FILTER (?etype IN ({types}))
  }
  UNION
  {
    ?ent a ?etype ;
         ex:relatedTo ?track .
    ?track ex:belongsTo ?lesson .
    FILTER (?etype IN ({types}))
  }
  OPTIONAL { ?ent rdfs:label ?rdfsLabel }
  OPTIONAL { ?ent ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  BIND(?etype AS ?kind)
  BIND(?ent AS ?uri)
  OPTIONAL {
    ?ent ex:sourcePage ?page .
    ?page ex:pageNumber ?pageNum .
  }
}
ORDER BY ?kind ?label
LIMIT 300
"""


#: Entities of a given content type inside one Lesson whose Unit is
#: **not** named by the question.  ``ex:orderInUnit`` is the ordering
#: *inside* the Unit, so the Lesson is found by its own number first and
#: the Unit is resolved afterwards.
_T_CONTENT_BY_LESSON_ONLY = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?kind ?label ?uri ?unitNum ?lessonOrd ?pageNum WHERE {
  ?lesson a ex:Lesson ;
          ex:orderInUnit ?lessonOrd .
  FILTER (?lessonOrd = {lesson_number})
  ?unit ex:hasLesson ?lesson ;
        ex:unitNumber ?unitNum ;
        ex:partOfBook ?book .
{book_filters}  {
    ?ent a ?etype ;
         ex:belongsTo ?lesson .
    FILTER (?etype IN ({types}))
  }
  UNION
  {
    ?ent a ?etype ;
         ex:relatedTo ?track .
    ?track ex:belongsTo ?lesson .
    FILTER (?etype IN ({types}))
  }
  OPTIONAL { ?ent rdfs:label ?rdfsLabel }
  OPTIONAL { ?ent ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  BIND(?etype AS ?kind)
  BIND(?ent AS ?uri)
  OPTIONAL {
    ?ent ex:sourcePage ?page .
    ?page ex:pageNumber ?pageNum .
  }
}
ORDER BY ?unitNum ?kind ?label
LIMIT 300
"""


#: The catalogue-side half of :data:`_T_UNIT_SUMMARY`: the title of the
#: Unit, read from the series index.  The join key is
#: ``(ex:partOfBook, ex:unitNumber)`` — the same key the mapping layer
#: uses, because the catalogue and the Dataset describe the same Unit
#: with different IRIs.  It is an ``OPTIONAL`` so a Unit that the
#: catalogue does not know still answers with its lessons.
_CATALOGUE_UNIT_TITLE = f"""
OPTIONAL {{
  GRAPH <{CATALOGUE_GRAPH}> {{
    ?catUnit a ex:Unit ;
            ex:partOfBook ?book ;
            ex:unitNumber ?unitNum ;
            rdfs:label ?unitTitle .
  }}
}}
"""


#: The overview of one Unit: its title (from the catalogue), its
#: lessons, its vocabulary, its activities and the pages it spans.
_T_UNIT_SUMMARY = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?kind ?label ?uri ?unitNum ?ord ?pageNum ?unitTitle WHERE {
  ?unit a ex:Unit ;
        ex:unitNumber ?unitNum ;
        ex:partOfBook ?book .
  FILTER (?unitNum = {unit_number})
{book_filters}  {
    ?child a ?ctype ;
           ex:partOfUnit ?unit .
    FILTER (?ctype IN ({types}))
    BIND(?ctype AS ?kind)
    BIND(?child AS ?uri)
    OPTIONAL { ?child ex:orderInUnit ?ord }
  }
  UNION
  {
    ?child a ex:VocabularyItem ;
           ex:relatedTo ?track .
    ?track ex:partOfUnit ?unit .
    BIND(ex:VocabularyItem AS ?kind)
    BIND(?child AS ?uri)
    BIND("" AS ?ord)
  }
  UNION
  {
    ?unit ex:hasVocabulary ?child .
    ?child a ex:VocabularyItem .
    BIND(ex:VocabularyItem AS ?kind)
    BIND(?child AS ?uri)
    BIND("" AS ?ord)
  }
  UNION
  {
    # Child sentences and grammar excerpts are attached through Activity,
    # not necessarily directly through ex:partOfUnit.
    ?activity ex:partOfUnit ?unit .
    ?child ex:relatedTo ?activity ; a ?ctype .
    FILTER (?ctype IN (ex:SentencePattern, ex:GrammarPoint))
    BIND(?ctype AS ?kind)
    BIND(?child AS ?uri)
    BIND("" AS ?ord)
  }
  OPTIONAL { ?child rdfs:label ?rdfsLabel }
  OPTIONAL { ?child ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  OPTIONAL {
    ?child ex:sourcePage ?page .
    ?page ex:pageNumber ?pageNum .
  }
}
ORDER BY ?kind ?ord ?label
LIMIT 400
"""


#: The overview of one Lesson: its unit, its activities, its tracks and
#: the vocabulary that belongs to it.
_T_LESSON_SUMMARY = """
PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?kind ?label ?uri ?unitNum ?lessonOrd ?pageNum WHERE {
  ?unit a ex:Unit ;
        ex:unitNumber ?unitNum ;
        ex:partOfBook ?book .
  FILTER (?unitNum = {unit_number})
{book_filters}  ?lesson a ex:Lesson ;
          ex:partOfUnit ?unit ;
          ex:orderInUnit ?lessonOrd .
  FILTER (?lessonOrd = {lesson_number})
  {
    ?child a ?ctype ;
           ex:belongsTo ?lesson .
    FILTER (?ctype IN ({types}))
  }
  UNION
  {
    ?child a ?ctype ;
           ex:relatedTo ?track .
    ?track ex:belongsTo ?lesson .
    FILTER (?ctype IN ({types}))
  }
  OPTIONAL { ?child rdfs:label ?rdfsLabel }
  OPTIONAL { ?child ex:labelEn ?labelEn }
  BIND(COALESCE(?rdfsLabel, ?labelEn, "") AS ?label)
  BIND(?ctype AS ?kind)
  BIND(?child AS ?uri)
  OPTIONAL {
    ?child ex:sourcePage ?page .
    ?page ex:pageNumber ?pageNum .
  }
}
ORDER BY ?kind ?label
LIMIT 300
"""


def _types_clause(entities: EntityLinkingResult) -> str:
    """The entity classes the question asks about.

    The result is a comma-separated list that fits into
    ``FILTER (?etype IN (a, b, c))`` — SPARQL needs the commas, so the
    list cannot be built with a plain ``" ".join``.

    The Unit the question names is always part of the answer: the
    question "which Unit is this page of?" has to be answerable, and
    the Unit node of the Dataset carries its own ``ex:sourcePage``.
    """
    wanted: list[str] = []
    for content_type in entities.content_types:
        for cls in _CONTENT_TYPE_CLASSES.get(content_type, ()):
            if cls not in wanted:
                wanted.append(cls)
    if not wanted:
        # No explicit content type: return every class that can carry
        # learning content on a page / in a unit.
        wanted = list(_CONTENT_CLASSES)
    if entities.units and "ex:Unit" not in wanted:
        wanted.append("ex:Unit")
    return ", ".join(wanted)


def _unit_constraint(entities: EntityLinkingResult) -> tuple[str, dict[str, Any]]:
    """The Unit constraint of the question, for a **page** scope.

    A page belongs to a Unit in three ways in the published data:
    the Unit *starts* there (``ex:sourcePage``), or an entity of the
    Unit is published there (``ex:partOfUnit`` + ``ex:sourcePage`` /
    ``ex:appearsOnPage``).  All three are accepted, so the filter
    keeps the Unit a condition of the retrieval — as the question
    asked — without inventing a relation that does not exist.

    Returns:
        A (sparql_fragment, params) pair; the fragment is empty when
        the question names no Unit.
    """
    unit = entities.units[0] if entities.units else None
    if unit is None:
        return "", {}
    fragment = (
        "  ?unitOwner a ex:Unit ;\n"
        "           ex:unitNumber ?unitFilterNum .\n"
        "  FILTER (?unitFilterNum = {unit_number})\n"
        "  {\n"
        "    ?unitOwner ex:sourcePage ?page .\n"
        "  }\n"
        "  UNION\n"
        "  {\n"
        "    ?own1 ex:partOfUnit ?unitOwner ; ex:sourcePage ?page .\n"
        "  }\n"
        "  UNION\n"
        "  {\n"
        "    ?own2 ex:partOfUnit ?unitOwner ; ex:appearsOnPage ?page .\n"
        "  }\n"
    )
    return fragment, {"unit_number": unit}


def _book_filters(entities: EntityLinkingResult) -> tuple[str, dict[str, Any]]:
    """The Book constraints of the question.

    The fragment is the SPARQL that constrains ``?book``; it is empty
    only when the question names neither a grade nor a volume.  A
    *volume* without a grade still filters, because ``ex:bookNumber``
    is a property of the Book itself.

    Returns:
        A (sparql_fragment, params) pair.
    """
    grade = entities.grades[0] if entities.grades else None
    volume = entities.volumes[0] if entities.volumes else None
    if grade is None and volume is None:
        return "", {}
    fragment = ""
    params: dict[str, Any] = {}
    if grade is not None:
        fragment += (
            "  ?book ex:partOfGrade ?gradeEnt .\n"
            "  ?gradeEnt ex:gradeNumber ?gn .\n"
            "  FILTER (?gn = {grade})\n"
        )
        params["grade"] = grade
    if volume is not None:
        fragment += "  ?book ex:bookNumber ?bn .\n  FILTER (?bn = {volume})\n"
        params["volume"] = volume
    return fragment, params


def _render(template: str, values: dict[str, Any]) -> str:
    """Fill the ``{placeholder}`` slots of a template.

    A placeholder that is **not** in ``values`` is a bug in the caller:
    it would reach Fuseki verbatim and the query would fail to parse.
    Raising here turns that into a local error instead of a silent
    "the question is not understood".
    """
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    leftover = re.findall(r"\{(\w+)\}", out)
    if leftover:
        raise ValueError(
            "unfilled SPARQL placeholder(s): " + ", ".join(sorted(set(leftover)))
        )
    return out


def _plan_content_scope(
    intent: IntentDecision,
    entities: EntityLinkingResult,
    graphs: list[str],
    *,
    content_type: str,
) -> PlannedQuery | None:
    """Plan a *content* query for a page / lesson / unit scope."""
    types = _types_clause(entities)
    book_fragment, params = _book_filters(entities)

    page = entities.pages[0] if entities.pages else None
    lesson = entities.lessons[0] if entities.lessons else None
    unit = entities.units[0] if entities.units else None

    # --- page scope -------------------------------------------------------
    if page is not None:
        unit_fragment, unit_params = _unit_constraint(entities)
        values = {
            "page": page,
            "types": types,
            "book_filters": book_fragment,
            "unit_constraint": unit_fragment,
            **params,
            **unit_params,
        }
        if content_type:
            sparql = _render(_T_CONTENT_BY_PAGE, values)
            template_id = "CONTENT_BY_PAGE"
            description = (
                f"Lay noi dung '{content_type}' o trang {page}."
            )
        else:
            sparql = _render(_T_PAGE_CONTENT, values)
            template_id = "PAGE_CONTENT"
            description = f"Lay toan bo noi dung cua trang {page}."
        params = {"page": page, **params, **unit_params}
        return PlannedQuery(
            sparql=_wrap_graph(sparql.strip(), graphs=graphs),
            template_id=template_id,
            confidence=intent.confidence,
            params={**params, "graphs": list(graphs)},
            description=description,
            graphs=list(graphs),
        )

    # --- lesson scope -----------------------------------------------------
    if lesson is not None and unit is not None and book_fragment:
        sparql = _render(
            _T_CONTENT_BY_LESSON,
            {
                "lesson_number": lesson,
                "unit_number": unit,
                "types": types,
                "book_filters": book_fragment,
                **params,
            },
        )
        return PlannedQuery(
            sparql=_wrap_graph(sparql.strip(), graphs=graphs),
            template_id="CONTENT_BY_LESSON",
            confidence=intent.confidence,
            params={
                "lesson_number": lesson,
                "unit_number": unit,
                **params,
                "graphs": list(graphs),
            },
            description=(
                f"Lay noi dung lesson {lesson} cua Unit {unit}."
            ),
            graphs=list(graphs),
        )

    # --- lesson scope, Unit not named -------------------------------------
    if lesson is not None:
        sparql = _render(
            _T_CONTENT_BY_LESSON_ONLY,
            {
                "lesson_number": lesson,
                "types": types,
                "book_filters": book_fragment,
                **params,
            },
        )
        return PlannedQuery(
            sparql=_wrap_graph(sparql.strip(), graphs=graphs),
            template_id="CONTENT_BY_LESSON_ONLY",
            confidence=intent.confidence,
            params={"lesson_number": lesson, **params, "graphs": list(graphs)},
            description=f"Lay noi dung lesson {lesson}.",
            graphs=list(graphs),
        )

    # --- unit scope -------------------------------------------------------
    # The Book filter is **optional** here: when the question names no
    # book, every Dataset graph is queried and the answer says which
    # books it came from.  Refusing to answer would be worse than
    # answering with the provenance attached.
    if unit is not None:
        sparql = _render(
            _T_CONTENT_BY_UNIT,
            {
                "unit_number": unit,
                "types": types,
                "book_filters": book_fragment,
                **params,
            },
        )
        return PlannedQuery(
            sparql=_wrap_graph(sparql.strip(), graphs=graphs),
            template_id="CONTENT_BY_UNIT",
            confidence=intent.confidence,
            params={"unit_number": unit, **params, "graphs": list(graphs)},
            description=f"Lay noi dung Unit {unit}.",
            graphs=list(graphs),
        )

    return None


def plan(
    intent: IntentDecision,
    entities: EntityLinkingResult,
    graphs: list[str] | None = None,
    *,
    book_slug: str | None = None,
) -> PlannedQuery | None:
    """Tra ve PlannedQuery hoac None neu khong the lap ke hoach.

    Strategy (PHASE 20):
    - LIST_GRADES                  -> _T_LIST_GRADES
    - LIST_UNITS + grade           -> _T_LIST_UNITS_BY_GRADE
    - LIST_UNITS + unit            -> _T_LIST_UNITS_BY_NUMBER
    - LIST_UNITS (no grade)        -> _T_LIST_UNITS_NO_FILTER
    - COUNT + grade                -> _T_COUNT_UNITS_BY_GRADE
    - GET_PAGE_CONTENT             -> _T_PAGE_CONTENT (blocks + entities)
    - GET_VOCAB + page             -> _T_LIST_VOCAB_BY_PAGE (KB co SourcePage)
    - GET_VOCAB (no params)        -> _T_LIST_VOCAB_ALL
    - GET_* (content type)         -> content template, scoped by page /
      lesson / unit
    - GET_UNIT_INFO                -> _T_UNIT_SUMMARY
    - GET_BOOK_INFO                -> _T_BOOK_INFO
    - khac                         -> None

    ``graphs``: optional list named graph URIs de query. Mac dinh la TongHop.
    App/web co the pass them graphs tu upload PDF de hoi dap tren du lieu
    upload (Phase 12 multi-graph).

    ``book_slug``: the catalogue slug of the Book the question names
    (``gs-g3-b1``).  It is read from the catalogue by
    :mod:`src.question_answering.graph_scope`, never guessed here.
    """
    g = graphs or _DEFAULT_GRAPHS
    intent_name = intent.intent

    if intent_name == "LIST_GRADES":
        return PlannedQuery(
            sparql=_wrap_graph(_T_LIST_GRADES.strip(), graphs=g),
            template_id="LIST_GRADES",
            confidence=intent.confidence,
            params={"graphs": list(g)},
            description="Lay danh sach cac khoi/lop co trong KB.",
            graphs=list(g),
        )

    if intent_name == "LIST_UNITS":
        if entities.grades:
            grade = entities.grades[0]
            volume = entities.volumes[0] if entities.volumes else None
            volume_filter = ""
            params: dict[str, Any] = {"grade": grade}
            if volume is not None:
                volume_filter = (
                    "  ?book ex:bookNumber ?bn .\n"
                    "  FILTER (?bn = {volume})\n"
                )
                params["volume"] = volume
            sparql = _render(
                _T_LIST_UNITS_BY_GRADE,
                {"grade": grade, "volume_filter": volume_filter, **params},
            )
            return PlannedQuery(
                sparql=_wrap_graph(sparql.strip(), graphs=_catalogue_only(g)),
                template_id="LIST_UNITS_BY_GRADE",
                confidence=intent.confidence,
                params={**params, "graphs": list(g)},
                description=f"Lay danh sach cac Unit trong khoi {grade}.",
                graphs=list(g),
            )
        if entities.units:
            unit_num = entities.units[0]
            return PlannedQuery(
                sparql=_wrap_graph(
                    _T_LIST_UNITS_BY_NUMBER.replace(
                        "{unit_number}", str(unit_num)
                    ).strip(),
                    graphs=g,
                ),
                template_id="LIST_UNITS_BY_NUMBER",
                confidence=intent.confidence,
                params={"unit_number": unit_num, "graphs": list(g)},
                description=f"Lay Unit {unit_num} trong KB.",
                graphs=list(g),
            )
        return PlannedQuery(
            sparql=_wrap_graph(_T_LIST_UNITS_NO_FILTER.strip(), graphs=g),
            template_id="LIST_UNITS_NO_FILTER",
            confidence=intent.confidence,
            params={"graphs": list(g)},
            description="Lay danh sach Unit trong KB (toi da 50).",
            graphs=list(g),
        )

    if intent_name == "COUNT" and entities.grades:
        grade = entities.grades[0]
        return PlannedQuery(
            sparql=_wrap_graph(
                _T_COUNT_UNITS_BY_GRADE.replace("{grade}", str(grade)).strip(),
                graphs=g,
            ),
            template_id="COUNT_UNITS_BY_GRADE",
            confidence=intent.confidence,
            params={"grade": grade, "graphs": list(g)},
            description=f"Dem so Unit trong khoi {grade}.",
            graphs=list(g),
        )

    # --- PHASE 20: content intents ---------------------------------------
    if intent_name == "GET_PAGE_CONTENT":
        planned = _plan_content_scope(
            intent, entities, g, content_type=""
        )
        if planned is not None:
            return planned
        # A page was asked for but no page number could be read.
        return None

    if intent_name in (
        "GET_VOCAB",
        "GET_DIALOGUE",
        "GET_ACTIVITY",
        "GET_EXERCISE",
        "GET_TRACK",
        "GET_REVIEW",
        "GET_LESSON_CONTENT",
    ):
        content_type = {
            "GET_VOCAB": "vocabulary",
            "GET_DIALOGUE": "dialogue",
            "GET_ACTIVITY": "activity",
            "GET_EXERCISE": "exercise",
            "GET_TRACK": "track",
            "GET_REVIEW": "review",
        }.get(intent_name, "")

        if intent_name == "GET_LESSON_CONTENT":
            planned = _plan_content_scope(
                intent, entities, g, content_type=content_type
            )
            if planned is not None:
                return planned
            return None

        # Page dialogues need raw source evidence: several A:/B: lines
        # are tagged as grammar even though they form an exchange. Do not
        # require Unit/Lesson mapping to retrieve a source-backed utterance.
        if intent_name == "GET_DIALOGUE" and entities.pages:
            page = entities.pages[0]
            return PlannedQuery(
                sparql=_wrap_graph(
                    _T_DIALOGUE_SOURCE_BY_PAGE.replace("{page}", str(page)).strip(),
                    graphs=g,
                ),
                template_id="CONTENT_BY_PAGE",
                confidence=intent.confidence,
                params={"page": page, "content_type": "dialogue", "graphs": list(g)},
                description=f"Source-backed dialogue lines on page {page}",
                graphs=list(g),
            )

        # GET_VOCAB with a page keeps the legacy template for backward
        # compatibility; every other content type uses the new templates.
        if intent_name == "GET_VOCAB" and entities.pages:
            page = entities.pages[0]
            return PlannedQuery(
                sparql=_wrap_graph(
                    _T_LIST_VOCAB_BY_PAGE.replace("{page}", str(page)).strip(),
                    graphs=g,
                ),
                template_id="LIST_VOCAB_BY_PAGE",
                confidence=intent.confidence,
                params={"page": page, "graphs": list(g)},
                description=(
                    f"Lay danh sach tu vung o trang {page} (yeu cau KB co SourcePage)."
                ),
                graphs=list(g),
            )

        planned = _plan_content_scope(
            intent, entities, g, content_type=content_type
        )
        if planned is not None:
            return planned

        if intent_name == "GET_VOCAB":
            book_fragment, vocab_params = _book_filters(entities)
            sparql = _render(
                _T_LIST_VOCAB_ALL,
                {"book_filters": book_fragment, **vocab_params},
            )
            return PlannedQuery(
                sparql=_wrap_graph(sparql.strip(), graphs=_catalogue_only(g)),
                template_id="LIST_VOCAB_ALL",
                confidence=intent.confidence,
                params={**vocab_params, "graphs": list(g)},
                description="Lay danh sach tu vung (toi da 100 tu).",
                graphs=list(g),
            )
        return None

    if intent_name == "GET_BOOK_INFO":
        if not book_slug:
            return None
        sparql = _render(_T_BOOK_INFO, {"book_slug": book_slug})
        return PlannedQuery(
            sparql=_wrap_graph(sparql.strip(), graphs=_catalogue_only(g)),
            template_id="BOOK_INFO",
            confidence=intent.confidence,
            params={"book_slug": book_slug, "graphs": list(g)},
            description=f"Lay thong tin ve sach {book_slug}.",
            graphs=list(g),
        )

    if intent_name == "GET_UNIT_INFO":
        unit = entities.units[0] if entities.units else None
        book_fragment, params = _book_filters(entities)
        if unit is not None:
            types = ", ".join(_CONTENT_CLASSES)
            sparql = _render(
                _T_UNIT_SUMMARY,
                {
                    "unit_number": unit,
                    "types": types,
                    "book_filters": book_fragment,
                    **params,
                },
            )
            return PlannedQuery(
                sparql=_wrap_cross_graph(
                    sparql.strip(), graphs=g, catalogue_block=_CATALOGUE_UNIT_TITLE
                ),
                template_id="UNIT_SUMMARY",
                confidence=intent.confidence,
                params={"unit_number": unit, **params, "graphs": list(g)},
                description=f"Lay thong tin tong quan ve Unit {unit}.",
                graphs=list(g),
            )
        # No book named: fall back to the catalogue list of that unit.
        if unit is not None:
            return PlannedQuery(
                sparql=_wrap_graph(
                    _T_LIST_UNITS_BY_NUMBER.replace(
                        "{unit_number}", str(unit)
                    ).strip(),
                    graphs=g,
                ),
                template_id="LIST_UNITS_BY_NUMBER",
                confidence=intent.confidence,
                params={"unit_number": unit, "graphs": list(g)},
                description=f"Lay Unit {unit} trong KB.",
                graphs=list(g),
            )
        return None

    return None


__all__ = ["PlannedQuery", "plan"]
