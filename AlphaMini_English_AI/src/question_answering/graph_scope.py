"""Graph scope resolution — PHASE 20.

Why this module exists
----------------------
The QA layer used to query a fixed set of named graphs: the catalogue
graph plus whatever the *web upload* table happened to record.  Two
things were wrong with that:

1. The catalogue graph holds the **series index** — the Books, their
   Units, the vocabulary of the whole series — but **not** the page
   content.  A question like *"What is on page 68?"* therefore could
   not be answered from it at all.
2. The graphs that *do* hold the page content — one per ingested
   Dataset, ``urn:alphamini:kb:<dataset>:<kb-version>:<stamp>`` — were
   never queried.

So the scope is now derived from the question:

* the **book** the question names (grade + volume) selects the Dataset
  graph that published that book;
* a **page** selects the Dataset graph that holds that page;
* when the question names no book, every published Dataset graph is
  queried, and the answer says which one it came from.

Nothing is hard-coded: the mapping from a Book to the graph that holds
it is *read from the graph itself* (the ``ex:Book`` node and its
``ex:sourcePdf`` / ``ex:pdfFilename`` provenance), so a new ingest is
picked up without a code change.
"""

from __future__ import annotations

__version__ = "1.0.0"

import logging
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

#: The series index: one Book / Unit / vocabulary entry per volume.
CATALOGUE_GRAPH = "urn:alphamini:tonghop:global-success"

#: The prefix of the per-Dataset KB graphs written by the sync service.
KB_GRAPH_PREFIX = "urn:alphamini:kb:"

_EX = "https://alphamini.edu.vn/ontology#"
_RDFS = "http://www.w3.org/2000/01/rdf-schema#"

#: The grade / volume / unit number of every Book of the catalogue.
_BOOK_INDEX_SPARQL = f"""
PREFIX ex: <{_EX}>
SELECT ?book ?slug ?gradeNum ?bookNum ?labelVi ?labelEn WHERE {{
  GRAPH <{CATALOGUE_GRAPH}> {{
    ?book a ex:Book ;
          ex:slug ?slug .
    OPTIONAL {{
      ?book ex:partOfGrade ?gradeEnt .
      ?gradeEnt ex:gradeNumber ?gradeNum .
    }}
    OPTIONAL {{ ?book ex:bookNumber ?bookNum }}
    OPTIONAL {{ ?book ex:labelVi ?labelVi }}
    OPTIONAL {{ ?book ex:labelEn ?labelEn }}
  }}
}}
"""

#: The Dataset graph that published each Book, read from the graph
#: itself: the ``ex:Book`` node of a Dataset graph carries the grade
#: and the volume of that Book.
_DATASET_BOOK_SPARQL = f"""
PREFIX ex: <{_EX}>
SELECT ?kg ?book ?slug ?gradeNum ?bookNum ?pdf WHERE {{
  GRAPH ?kg {{
    ?book a ex:Book ;
          ex:slug ?slug .
    OPTIONAL {{
      ?book ex:partOfGrade ?gradeEnt .
      ?gradeEnt ex:gradeNumber ?gradeNum .
    }}
    OPTIONAL {{ ?book ex:bookNumber ?bookNum }}
    OPTIONAL {{ ?book ex:sourcePdf ?pdf }}
  }}
  FILTER (STRSTARTS(STR(?kg), "{KB_GRAPH_PREFIX}"))
}}
"""

#: The pages each Dataset graph holds — used to answer "page N" without
#: knowing which book the page belongs to.
_PAGE_INDEX_SPARQL = f"""
PREFIX ex: <{_EX}>
SELECT ?kg ?pageNum WHERE {{
  GRAPH ?kg {{
    ?page a ex:SourcePage ;
          ex:pageNumber ?pageNum .
  }}
  FILTER (STRSTARTS(STR(?kg), "{KB_GRAPH_PREFIX}"))
}}
"""


#: The title of every catalogued Unit, keyed by ``(Book, unitNumber)``.
#: The catalogue and a Dataset describe the same Unit with different
#: IRIs, so the join key is the pair — the same key the mapping layer
#: uses for ``ex:orderInBook``.
_UNIT_TITLE_SPARQL = f"""
PREFIX ex: <{_EX}>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?book ?num ?title WHERE {{
  GRAPH <{CATALOGUE_GRAPH}> {{
    ?unit a ex:Unit ;
          ex:partOfBook ?book ;
          ex:unitNumber ?num .
    OPTIONAL {{ ?unit rdfs:label ?title }}
  }}
}}
"""


@dataclass
class BookIndex:
    """One Book of the catalogue."""

    uri: str
    slug: str = ""
    grade: int | None = None
    volume: int | None = None
    label_vi: str = ""
    label_en: str = ""

    @property
    def key(self) -> tuple[int | None, int | None]:
        return (self.grade, self.volume)


@dataclass
class GraphIndex:
    """What the KB holds, read from the graphs themselves.

    Attributes:
        books: the Books of the catalogue.
        dataset_books: the Dataset graph -> the Books it published.
        pages: the Dataset graph -> the page numbers it holds.
    """

    books: list[BookIndex] = field(default_factory=list)
    dataset_books: dict[str, list[BookIndex]] = field(default_factory=dict)
    pages: dict[str, list[int]] = field(default_factory=dict)
    #: The Dataset graphs that hold at least one page.
    dataset_graphs: list[str] = field(default_factory=list)
    #: The catalogue graph this index was read from.
    catalogue_graph: str = CATALOGUE_GRAPH
    #: ``(Book URI, unitNumber) -> Unit title`` of the catalogue.
    unit_titles: dict[tuple[str, int], str] = field(default_factory=dict)

    def unit_title(self, book_uri: str | None, unit_number: int | None) -> str:
        """The catalogue title of a Unit ("Break time activities")."""
        if not book_uri or unit_number is None:
            return ""
        return self.unit_titles.get((book_uri, unit_number), "")

    def book_for(self, grade: int | None, volume: int | None) -> BookIndex | None:
        """The catalogue Book with that grade and volume."""
        for book in self.books:
            if book.grade == grade and book.volume == volume:
                return book
        return None

    def graphs_for_book(self, book: BookIndex) -> list[str]:
        """The Dataset graphs that published that Book."""
        out: list[str] = []
        for graph, books in self.dataset_books.items():
            for candidate in books:
                if candidate.uri == book.uri or (
                    candidate.grade == book.grade
                    and candidate.volume == book.volume
                ):
                    if graph not in out:
                        out.append(graph)
                    break
        return out

    def graphs_with_page(self, page: int) -> list[str]:
        """The Dataset graphs that hold that page number."""
        return [
            graph
            for graph in self.dataset_graphs
            if page in self.pages.get(graph, [])
        ]


@dataclass
class ScopeResolution:
    """The graphs a question is answered from."""

    graphs: list[str] = field(default_factory=list)
    #: The catalogue graph is always included — it holds the index.
    catalogue_graph: str = CATALOGUE_GRAPH
    #: The Book the question resolved to (empty when none).
    book: BookIndex | None = None
    #: The human title of that Book.
    title: str = ""
    #: The catalogue title of the Unit the question names.
    unit_title: str = ""
    #: True when the question names no book and several graphs match.
    ambiguous: bool = False
    #: Why this scope was chosen (debug / provenance).
    reason: str = ""


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_graph_index(
    client: Any,
    *,
    catalogue_graph: str | None = None,
) -> GraphIndex:
    """Read the KB index from the graphs.

    A graph that cannot be read is skipped — a partially readable index
    is better than no answer at all, and the missing part only shows up
    as "no data for that scope".
    """
    graph = catalogue_graph or CATALOGUE_GRAPH
    index = GraphIndex()
    index.catalogue_graph = graph

    try:
        res = client.query(_BOOK_INDEX_SPARQL.replace(CATALOGUE_GRAPH, graph))
    except Exception as exc:  # noqa: BLE001 - the catalogue is optional
        log.warning("graph_scope: cannot read the catalogue (%s)", exc)
        res = {}

    for row in (res or {}).get("results", {}).get("bindings", []) or []:
        uri = (row.get("book") or {}).get("value")
        if not uri:
            continue
        index.books.append(
            BookIndex(
                uri=uri,
                slug=(row.get("slug") or {}).get("value", ""),
                grade=_as_int((row.get("gradeNum") or {}).get("value")),
                volume=_as_int((row.get("bookNum") or {}).get("value")),
                label_vi=(row.get("labelVi") or {}).get("value", ""),
                label_en=(row.get("labelEn") or {}).get("value", ""),
            )
        )

    try:
        res = client.query(_DATASET_BOOK_SPARQL)
    except Exception as exc:  # noqa: BLE001
        log.warning("graph_scope: cannot read the Dataset graphs (%s)", exc)
        res = {}

    for row in (res or {}).get("results", {}).get("bindings", []) or []:
        kg = (row.get("kg") or {}).get("value")
        uri = (row.get("book") or {}).get("value")
        if not kg or not uri:
            continue
        index.dataset_books.setdefault(kg, []).append(
            BookIndex(
                uri=uri,
                slug=(row.get("slug") or {}).get("value", ""),
                grade=_as_int((row.get("gradeNum") or {}).get("value")),
                volume=_as_int((row.get("bookNum") or {}).get("value")),
            )
        )

    try:
        res = client.query(_UNIT_TITLE_SPARQL)
    except Exception as exc:  # noqa: BLE001
        log.warning("graph_scope: cannot read the Unit titles (%s)", exc)
        res = {}

    for row in (res or {}).get("results", {}).get("bindings", []) or []:
        book = (row.get("book") or {}).get("value")
        num = _as_int((row.get("num") or {}).get("value"))
        title = (row.get("title") or {}).get("value", "")
        if book and num is not None and title:
            index.unit_titles[(str(book), num)] = title

    try:
        res = client.query(_PAGE_INDEX_SPARQL)
    except Exception as exc:  # noqa: BLE001
        log.warning("graph_scope: cannot read the page index (%s)", exc)
        res = {}

    for row in (res or {}).get("results", {}).get("bindings", []) or []:
        kg = (row.get("kg") or {}).get("value")
        page = _as_int((row.get("pageNum") or {}).get("value"))
        if not kg or page is None:
            continue
        pages = index.pages.setdefault(kg, [])
        if page not in pages:
            pages.append(page)

    for pages in index.pages.values():
        pages.sort()
    index.dataset_graphs = sorted(index.pages)

    return index


def resolve_scope(
    index: GraphIndex,
    entities: Any,
    *,
    extra_graphs: list[str] | None = None,
) -> ScopeResolution:
    """Resolve the graphs a question is answered from.

    Priority (per the task contract):

    1. the book the question names;
    2. the specific condition in the question (a page);
    3. the conversation context (already merged into the entities);
    4. otherwise every published Dataset graph.
    """
    catalogue = index.catalogue_graph if hasattr(index, "catalogue_graph") else CATALOGUE_GRAPH
    extra = [g for g in (extra_graphs or []) if g]

    grade = entities.grades[0] if getattr(entities, "grades", None) else None
    volume = entities.volumes[0] if getattr(entities, "volumes", None) else None
    pages = getattr(entities, "pages", None) or []

    graphs: list[str] = []
    book: BookIndex | None = None
    reason = ""

    # --- 1) the book the question names ---------------------------------
    book_filter = grade is not None or volume is not None
    if book_filter:
        matching_books = [
            candidate for candidate in index.books
            if (grade is None or candidate.grade == grade)
            and (volume is None or candidate.volume == volume)
        ]
        book = matching_books[0] if len(matching_books) == 1 else None
        for candidate in matching_books:
            for uri in index.graphs_for_book(candidate):
                if uri not in graphs:
                    graphs.append(uri)
        reason = f"book(grade={grade}, volume={volume})" if matching_books else "book_not_indexed"

    # --- 2) a page narrows the scope further ----------------------------
    if pages:
        page = pages[0]
        if book_filter:
            # Missing page inside an explicitly named book is NO EVIDENCE.
            # Never fall back to that book's other pages or another grade.
            graphs = [g for g in graphs if page in index.pages.get(g, [])]
            reason += f" +page({page})"
        else:
            graphs = index.graphs_with_page(page)
            reason = f"page({page})"

    # --- 3) only an unscoped question may search every Dataset graph -----
    if not graphs and not book_filter and not pages:
        graphs = list(index.dataset_graphs)
        reason = reason or "all Dataset graphs"

    # The catalogue is always queried: it holds the titles and the
    # vocabulary of the whole series.
    # Explicitly scoped queries must not escape into unrelated extra
    # graphs. New uploaded graphs first need index refresh with their
    # real Book/Page metadata; opaque graphs cannot override a filter.
    allowed_extra = [g for g in extra if g in graphs] if (book_filter or pages) else extra
    final: list[str] = []
    for g in [catalogue, *graphs, *allowed_extra]:
        if g and g not in final:
            final.append(g)

    title = ""
    if book is not None:
        title = book.label_vi or book.label_en

    # The catalogue title of the Unit the question names.  The join key
    # is ``(partOfBook, unitNumber)`` — the catalogue and the Dataset
    # describe the same Unit with different IRIs.
    unit_title = ""
    unit_number = (
        entities.units[0] if getattr(entities, "units", None) else None
    )
    if book is not None and unit_number is not None:
        unit_title = index.unit_title(book.uri, unit_number)

    ambiguous = (
        len(index.dataset_graphs) > 1
        and not graphs
        and grade is None
        and volume is None
        and not pages
    )

    return ScopeResolution(
        graphs=final,
        catalogue_graph=catalogue,
        book=book,
        title=title,
        unit_title=unit_title,
        ambiguous=ambiguous,
        reason=reason,
    )


__all__ = [
    "CATALOGUE_GRAPH",
    "KB_GRAPH_PREFIX",
    "BookIndex",
    "GraphIndex",
    "ScopeResolution",
    "build_graph_index",
    "resolve_scope",
]
