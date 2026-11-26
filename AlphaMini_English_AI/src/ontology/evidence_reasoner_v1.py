"""Read-only, provenance-traceable forward rules for the validated AlphaMini RDF graph.

No source guessing, no OWL inverse expansion, no production publication.
The rules below are typed and limited to relations that are explicitly
supported by education.ttl; inconsistent/ambiguous premises are rejected.
"""
from __future__ import annotations

from dataclasses import dataclass
from rdflib import Graph, Namespace, RDF, URIRef

ONT = Namespace("https://alphamini.edu.vn/ontology#")
PROV = Namespace("http://www.w3.org/ns/prov#")


@dataclass(frozen=True)
class Proof:
    rule: str
    conclusion: tuple
    premises: tuple[tuple, ...]


def derive_verified(graph: Graph) -> tuple[Graph, list[Proof], list[dict]]:
    """Return shadow inferences with exact premises; never change input graph.

    - R1 Unit->Book->Grade gives Unit->Grade only if unique typed
      parent Book and Grade.
    - R2 explicit SourceBlock->SourcePage implies PROV wasDerivedFrom.
    - R3 explicit Unit->Book implies PROV wasDerivedFrom.

    Missing types or conflicting parent assignments stop a derivation,
    instead of inferring an arbitrary relation from noisy OCR.
    """
    inferred = Graph()
    proofs: list[Proof] = []
    issues: list[dict] = []

    def add(rule: str, s, p, o, premises: tuple[tuple, ...]):
        candidate = (s, p, o)
        if candidate in graph or candidate in inferred:
            return
        inferred.add(candidate)
        proofs.append(Proof(rule, candidate, premises))

    for unit in set(graph.subjects(RDF.type, ONT.Unit)):
        books = set(graph.objects(unit, ONT.partOfBook))
        if len(books) != 1:
            if books:
                issues.append({"subject": str(unit), "reason": "AMBIGUOUS_BOOK"})
            continue
        book = next(iter(books))
        if (book, RDF.type, ONT.Book) not in graph:
            issues.append({"subject": str(unit), "reason": "UNTYPED_BOOK"})
            continue
        grades = set(graph.objects(book, ONT.partOfGrade))
        if len(grades) != 1:
            if grades:
                issues.append({"subject": str(unit), "reason": "AMBIGUOUS_GRADE"})
            continue
        grade = next(iter(grades))
        if (grade, RDF.type, ONT.Grade) not in graph:
            issues.append({"subject": str(unit), "reason": "UNTYPED_GRADE"})
            continue
        existing_grades = set(graph.objects(unit, ONT.partOfGrade))
        if existing_grades and existing_grades != {grade}:
            issues.append({"subject": str(unit), "reason": "CONFLICTING_UNIT_GRADE"})
            continue
        add("R1_UNIT_BOOK_GRADE", unit, ONT.partOfGrade, grade,
            ((unit, RDF.type, ONT.Unit), (unit, ONT.partOfBook, book),
             (book, RDF.type, ONT.Book), (book, ONT.partOfGrade, grade),
             (grade, RDF.type, ONT.Grade)))

    for source_block, page in graph.subject_objects(ONT.partOfPage):
        if (source_block, RDF.type, ONT.SourceBlock) in graph and (
                page, RDF.type, ONT.SourcePage) in graph:
            add("R2_SOURCE_BLOCK_PAGE_PROVENANCE", source_block, PROV.wasDerivedFrom, page,
                ((source_block, RDF.type, ONT.SourceBlock),
                 (source_block, ONT.partOfPage, page),
                 (page, RDF.type, ONT.SourcePage)))

    for unit, book in graph.subject_objects(ONT.partOfBook):
        if (unit, RDF.type, ONT.Unit) in graph and (book, RDF.type, ONT.Book) in graph:
            add("R3_UNIT_BOOK_PROVENANCE", unit, PROV.wasDerivedFrom, book,
                ((unit, RDF.type, ONT.Unit), (unit, ONT.partOfBook, book),
                 (book, RDF.type, ONT.Book)))

    for proof in proofs:
        if not all(p in graph for p in proof.premises):
            raise AssertionError("Inference proof has an invented premise")
    return inferred, proofs, issues
