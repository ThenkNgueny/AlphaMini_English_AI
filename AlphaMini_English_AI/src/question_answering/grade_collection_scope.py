"""Use v3 physical Dataset manifests to scope QA onto the right named graph.

Every question must choose the graph of its Grade/Volume/Page. This is an
opt-in index for isolated v3 candidates, not a live production migration.
"""
from __future__ import annotations

from src.question_answering.graph_scope import BookIndex, GraphIndex

CATALOGUE_GRAPH_V3 = "urn:alphamini:kb-v3:grade-catalogue"
SOURCE_GRAPH_PREFIX_V3 = "urn:alphamini:kb-v3:source:"


def build_v3_graph_index(collections: dict) -> GraphIndex:
    if collections.get("physical_dataset_identity") != "sha256_pdf_bytes":
        raise ValueError("v3 graph index requires SHA-256 physical source datasets")
    books = []
    graph_books = {}
    graph_pages = {}
    graph_uris = []
    seen = set()
    for collection in collections["collections"]:
        grade = int(collection["grade"])
        for source in collection["children"]:
            sha = source["source_sha256"]
            if source["dataset_id"] != f"ds-{sha[:16]}" or sha in seen:
                raise ValueError("duplicate or invalid SHA Dataset identity")
            seen.add(sha)
            # Do not index an absent source graph: a missing PDF must not be
            # shown as content that has already been published.
            if not source["physical_dataset_present"]:
                continue
            volume = int(source["volume"])
            uri = SOURCE_GRAPH_PREFIX_V3 + sha
            book = BookIndex(
                uri=f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}",
                slug=f"gs-g{grade}-b{volume}",
                grade=grade,
                volume=volume,
                label_en=f"Global Success Grade {grade} Volume {volume}",
            )
            books.append(book)
            graph_books[uri] = [book]
            graph_pages[uri] = list(source["processed_pages"])
            graph_uris.append(uri)
    return GraphIndex(
        books=books,
        dataset_books=graph_books,
        pages=graph_pages,
        dataset_graphs=graph_uris,
        catalogue_graph=CATALOGUE_GRAPH_V3,
    )
