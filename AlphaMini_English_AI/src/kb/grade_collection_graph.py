"""OWL v3 metadata graph for logical Grade collections / physical source Datasets.

This is a catalogue ONLY. The existence of a SourceDataset URI does not mean
the PDF's content has been ingested, mapped or published to Fuseki.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from rdflib import Graph, Literal, Namespace, RDF, RDFS
from rdflib.namespace import XSD

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")


@lru_cache(maxsize=1)
def _original_book_labels_vi() -> dict[str, str]:
    """Retain authored Grade 1-5 Book labels across OWL catalogue union.

    Grade 2 and 3 Book labels include printed Unit ranges. Inventing a
    generic second label causes SHACL maxCount=1 violations after merging.
    """
    source = Path(__file__).resolve().parents[2] / "ontology" / "education.ttl"
    if not source.is_file():
        return {}
    ontology = Graph().parse(source, format="turtle")
    return {
        str(book): str(label)
        for book, label in ontology.subject_objects(EX.labelVi)
        if str(book).startswith(str(RES) + "GS-G")
        and "-B" in str(book)
    }


def build_grade_collection_graph(catalogue: dict) -> Graph:
    if catalogue.get("physical_dataset_identity") != "sha256_pdf_bytes":
        raise ValueError("Only SHA-256 physical Dataset identities are supported")
    graph = Graph()
    graph.bind("ex", EX)
    graph.bind("res", RES)
    # Metadata graph is SHACL-valid standalone, not only when joined with
    # the original ontology graph. This lets the publisher validate safely.
    graph.add((RES.GlobalSuccess, RDF.type, EX.CurriculumSeries))
    graph.add((RES.GlobalSuccess, EX.labelEn, Literal("Global Success")))
    graph.add((RES.GlobalSuccess, EX.labelVi, Literal("Bộ sách Global Success")))
    graph.add((RES.GlobalSuccess, EX.slug, Literal("global-success")))
    seen = set()
    for group in catalogue.get("collections", []):
        grade = int(group["grade"])
        if not 1 <= grade <= 12:
            raise ValueError("Global Success grade must be in range 1..12")
        group_uri = RES[f"GS-G{grade}-DATASET-COLLECTION"]
        # Keep all grade-specific physical datasets in the same curriculum.
        # CurriculumSeries -> Grade is already defined by ex:hasGrade in
        # the original OWL; do not mint a separate grade-6 series identity.
        grade_uri = RES[f"GS-G{grade}"]
        graph.add((RES.GlobalSuccess, EX.hasGrade, grade_uri))
        graph.add((grade_uri, RDF.type, EX.Grade))
        graph.add((grade_uri, EX.gradeNumber, Literal(grade, datatype=XSD.integer)))
        graph.add((grade_uri, EX.slug, Literal(f"gs-g{grade}")))
        graph.add((grade_uri, EX.labelEn, Literal(f"Grade {grade}")))
        graph.add((grade_uri, EX.labelVi, Literal(f"Lớp {grade}")))
        graph.add((grade_uri, RDFS.label, Literal(f"Grade {grade}", lang="en")))
        graph.add((grade_uri, EX.partOfCurriculum, RES.GlobalSuccess))
        graph.add((group_uri, RDF.type, EX.GradeDatasetCollection))
        graph.add((group_uri, EX.gradeCollectionNumber, Literal(grade, datatype=XSD.positiveInteger)))
        graph.add((group_uri, RDFS.label, Literal(f"Global Success Grade {grade} Dataset Collection", lang="en")))
        for child in group["children"]:
            sha = str(child["source_sha256"])
            if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
                raise ValueError("invalid PDF SHA-256")
            if sha in seen or child["dataset_id"] != f"ds-{sha[:16]}":
                raise ValueError("duplicate or inconsistent physical Dataset")
            seen.add(sha)
            volume = int(child["volume"])
            if volume not in (1, 2):
                raise ValueError("Global Success volume must be 1 or 2")
            book_uri = RES[f"GS-G{grade}-B{volume}"]
            uri = RES[f"GS-SOURCE-DATASET-{sha}"]
            # Structural links reuse existing stable Grade and Book URIs.
            # These are scoped registration links, not owl:sameAs between
            # unrelated words or proof that a source PDF was fully ingested.
            graph.add((book_uri, RDF.type, EX.Book))
            graph.add((book_uri, EX.bookNumber, Literal(volume, datatype=XSD.integer)))
            graph.add((book_uri, EX.gradeNumber, Literal(grade, datatype=XSD.integer)))
            graph.add((book_uri, EX.slug, Literal(f"gs-g{grade}-b{volume}")))
            # Preserve the exact Book labels already authored for Grade 1-5.
            graph.add((book_uri, EX.labelEn, Literal(f"Grade {grade} Book {volume}")))
            old_label = _original_book_labels_vi().get(str(book_uri))
            graph.add((book_uri, EX.labelVi, Literal(
                old_label or f"Lớp {grade} — Tập {volume}"
            )))
            graph.add((book_uri, RDFS.label, Literal(f"Global Success Grade {grade} Book {volume}", lang="en")))
            graph.add((grade_uri, EX.hasBook, book_uri))
            graph.add((book_uri, EX.partOfGrade, grade_uri))
            graph.add((book_uri, EX.partOfCurriculum, RES.GlobalSuccess))
            graph.add((group_uri, EX.hasVolumeDataset, uri))
            graph.add((uri, RDF.type, EX.SourceDataset))
            graph.add((uri, EX.inGradeDatasetCollection, group_uri))
            graph.add((uri, EX.describesBook, book_uri))
            graph.add((uri, EX.sourceSha256, Literal(sha)))
            graph.add((uri, EX.datasetId, Literal(child["dataset_id"])))
            graph.add((uri, EX.volumeIndex, Literal(child["volume"], datatype=XSD.positiveInteger)))
            graph.add((uri, EX.pdfTotalPages, Literal(child["pdf_total_pages"], datatype=XSD.positiveInteger)))
            graph.add((uri, EX.processedPageCount, Literal(len(child["processed_pages"]), datatype=XSD.nonNegativeInteger)))
            graph.add((uri, EX.datasetStatus, Literal(child["status"])))
            graph.add((uri, RDFS.label, Literal(child["source_filename"])))
    return graph
