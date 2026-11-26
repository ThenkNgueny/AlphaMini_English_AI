"""Production integrity contract for every Global Success PDF Dataset.

Primary keys:
  SourceDataset: source_sha256
  SourcePage: (source_sha256, 1-based page_number)
  SourceBlock: (source_sha256, globally unique block_id)
Foreign keys:
  SourcePage -> SourceDataset
  SourceBlock -> SourcePage
  SourceBlock.parent_block_id -> SourceBlock in same source page

OWL hasKey documents the intended identities, while this deterministic
validator supplies database-like uniqueness and FK enforcement (OWL alone
does NOT reject duplicates, missing references or incomplete documents).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, SKOS, XSD

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")
_SHA = re.compile(r"[0-9a-f]{64}\Z")


class DatasetIntegrityError(ValueError):
    pass


@dataclass(frozen=True)
class SourceKeyIndex:
    dataset_id: str
    sha256: str
    total_pages: int
    seen_pages: frozenset[int]
    seen_blocks: frozenset[str]

    @property
    def complete(self) -> bool:
        return self.seen_pages == frozenset(range(1, self.total_pages + 1))


def validate_source_dataset(dataset: dict, *, source_dir: Path | None = None) -> SourceKeyIndex:
    """Fail closed on key collisions, bad references and inconsistent counters."""
    sha = str(dataset.get("source_sha256") or "").lower()
    if not _SHA.fullmatch(sha):
        raise DatasetIntegrityError("source_sha256 must be a full 64-character lowercase hex hash")
    dataset_id = f"ds-{sha[:16]}"
    if dataset.get("dataset_id") != dataset_id:
        raise DatasetIntegrityError(f"dataset primary key mismatch: {dataset.get('dataset_id')} != {dataset_id}")
    if source_dir is not None and Path(source_dir).name != dataset_id:
        raise DatasetIntegrityError("physical dataset path disagrees with its SHA primary key")

    total = dataset.get("total_pages")
    if not isinstance(total, int) or isinstance(total, bool) or total < 1:
        raise DatasetIntegrityError("source PDF total_pages must be a positive integer")
    seen_pages: set[int] = set()
    seen_blocks: set[str] = set()
    block_page: dict[str, int] = {}
    child_parent: list[tuple[str, int, str]] = []
    total_blocks = 0
    for record in dataset.get("pages") or []:
        page = record.get("page_number")
        if type(page) is not int or page < 1 or page > total:
            raise DatasetIntegrityError(f"source page out of bounds: {page}")
        if page in seen_pages:
            raise DatasetIntegrityError(f"duplicate PDF page primary key: {sha}:{page}")
        seen_pages.add(page)
        blocks = record.get("blocks") or []
        if record.get("block_count") != len(blocks):
            raise DatasetIntegrityError(f"page {page} block_count mismatch")
        total_blocks += len(blocks)
        if not blocks:
            review = record.get("verified_empty_page")
            if not isinstance(review, dict) or review.get("kind") != "VERIFIED_NONLESSON":
                raise DatasetIntegrityError(f"zero-content page {page} lacks a reviewed nonlesson-page record")
            if (review.get("source_sha256") != sha or review.get("pdf_page") != page
                    or not _SHA.fullmatch(str(review.get("render_sha256") or ""))
                    or review.get("inspection_method") != "visual_inspection"
                    or not str(review.get("reviewer") or "").strip()):
                raise DatasetIntegrityError(f"nonlesson-page review proof mismatch at page {page}")
        for block in blocks:
            block_id = block.get("block_id")
            if not isinstance(block_id, str) or not block_id:
                raise DatasetIntegrityError(f"empty block primary key at page {page}")
            if block_id in seen_blocks:
                raise DatasetIntegrityError(f"duplicate source block primary key: {block_id}")
            if not block_id.startswith(f"d{sha[:24]}-p{page:04d}-"):
                raise DatasetIntegrityError(f"source block ID does not encode its PDF/page: {block_id}")
            seen_blocks.add(block_id)
            block_page[block_id] = page
            if block.get("document_id") not in (None, sha):
                raise DatasetIntegrityError(f"source block document foreign key mismatch: {block_id}")
            if block.get("source_page") not in (None, page) or block.get("page_number") not in (None, page):
                raise DatasetIntegrityError(f"source block page foreign key mismatch: {block_id}")
            prov = block.get("provenance") or {}
            if prov.get("source_sha256") not in (None, sha) or prov.get("page_number") not in (None, page):
                raise DatasetIntegrityError(f"source block provenance foreign key mismatch: {block_id}")
            parent = block.get("parent_block_id")
            if parent:
                child_parent.append((block_id, page, parent))
    for child, page, parent in child_parent:
        if parent not in block_page:
            raise DatasetIntegrityError(f"dangling block parent foreign key: {child} -> {parent}")
        if block_page[parent] != page:
            raise DatasetIntegrityError(f"cross-page block parent foreign key: {child} -> {parent}")
        if parent == child:
            raise DatasetIntegrityError(f"source block cannot parent itself: {child}")
    if dataset.get("total_blocks") != total_blocks:
        raise DatasetIntegrityError("dataset total_blocks disagrees with content")
    return SourceKeyIndex(dataset_id, sha, total, frozenset(seen_pages), frozenset(seen_blocks))


def validate_disk_dataset(folder: str | Path) -> SourceKeyIndex:
    folder = Path(folder)
    data = json.loads((folder / "dataset.json").read_text(encoding="utf-8"))
    keys = validate_source_dataset(data, source_dir=folder)
    meta_path = folder / "metadata.json"
    if not meta_path.exists():
        raise DatasetIntegrityError("missing metadata.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for name, value in (
        ("source_sha256", keys.sha256),
        ("dataset_id", keys.dataset_id),
        ("total_pages", keys.total_pages),
    ):
        if meta.get(name) != value:
            raise DatasetIntegrityError(f"metadata.{name} does not match dataset.json")
    if sorted(meta.get("processed_pages") or []) != sorted(keys.seen_pages):
        raise DatasetIntegrityError("metadata.processed_pages disagrees with dataset")
    return keys


def add_source_key_triples(graph: Graph, dataset: dict, provenance) -> SourceKeyIndex:
    """Extend source RDF graph with stable PK and FK terms, no inferred Units."""
    keys = validate_source_dataset(dataset)
    source = RES[f"GS-SOURCE-DATASET-{keys.sha256}"]
    page_uris = provenance.page_uri_by_number
    block_uris = provenance.block_uri_by_id
    for page in dataset["pages"]:
        num = page["page_number"]
        if num not in page_uris:
            if page["blocks"]:
                raise DatasetIntegrityError(f"provenance SourcePage missing: {num}")
            # SourcePage must also exist for a verified, decorative/nonlesson
            # page with zero SourceBlocks. Do not create fake OCR tokens.
            review = page["verified_empty_page"]
            blank_uri = URIRef(f"urn:alphamini:source:{keys.sha256[:16]}:page:{num:04d}")
            page_uris[num] = str(blank_uri)
            graph.add((blank_uri, RDF.type, EX.SourcePage))
            graph.add((blank_uri, EX.pageNumber, Literal(num, datatype=XSD.integer)))
            graph.add((blank_uri, EX.labelEn, Literal(f"Page {num}", lang="en")))
            graph.add((blank_uri, EX.slug, Literal(f"page-{num:04d}", datatype=XSD.string)))
            graph.add((blank_uri, SKOS.prefLabel, Literal(f"page-{num:04d}", datatype=XSD.string)))
            graph.add((blank_uri, EX.pdfFilename, Literal(dataset["source_filename"])))
            if provenance.pdf_label is not None:
                graph.add((blank_uri, EX.sourcePdf, Literal(provenance.pdf_label)))
            graph.add((blank_uri, EX.pageContentStatus, Literal("VERIFIED_NONLESSON")))
            graph.add((blank_uri, EX.pageRenderSha256, Literal(review["render_sha256"])))
        page_uri = URIRef(str(page_uris[num]))
        graph.add((page_uri, EX.inSourceDataset, source))
        graph.add((page_uri, EX.sourcePageId, Literal(f"{keys.sha256}:{num}")))
        for block in page["blocks"]:
            bid = block["block_id"]
            if bid not in block_uris:
                raise DatasetIntegrityError(f"provenance SourceBlock missing: {bid}")
            block_uri = URIRef(str(block_uris[bid]))
            # v2 provenance intentionally used an 80-character preview as
            # SourceBlock.labelEn; v3 must retain the FULL normalized text.
            # Mutate ONLY the v3 candidate graph, never the underlying Dataset.
            normalized = str(block.get("normalized_text") or "")
            if not normalized:
                raise DatasetIntegrityError(f"missing canonical text for {bid}")
            graph.remove((block_uri, EX.labelEn, None))
            graph.remove((block_uri, SKOS.prefLabel, None))
            graph.add((block_uri, EX.labelEn, Literal(normalized, lang="en")))
            graph.add((block_uri, SKOS.prefLabel, Literal(normalized, datatype=XSD.string)))
            source_text = str(block.get("raw_text") or normalized)
            graph.add((block_uri, EX.sourceRawText, Literal(source_text, datatype=XSD.string)))
            # Preserve the source content taxonomy independently of whether
            # the conservative Semantic Mapper could place a VocabularyItem.
            content_type = str(block.get("content_type") or "").strip()
            if content_type:
                graph.add((block_uri, EX.sourceContentType, Literal(content_type, datatype=XSD.string)))
            graph.add((block_uri, EX.sourceBlockId, Literal(bid)))
            graph.add((block_uri, EX.inSourceDataset, source))
    return keys
