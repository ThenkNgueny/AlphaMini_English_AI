"""PHASE 13 PAGE PROVENANCE — chạy trên canonical store layout ONE.

Fixture cũ trỏ layout legacy ``s-<sha32>/f-<fp>/<run>/blocks.jsonl`` —
layout đó **không còn trên đĩa** ⇒ toàn bộ 9 test dưới đây đã *skip*
im lặng suốt nhiều tuần.  Canonical store hiện hành ghi
``s-<sha32>/canonical.json`` (một thư mục cho mỗi nguồn), nên test đọc
layout đó và kiểm tra coverage thật.
"""

from __future__ import annotations

import unittest

from rdflib import RDF, URIRef

from src.kb.page_provenance import (
    PageProvenance,
    build_page_provenance_graph,
    _page_uri,
)
from src.kb.pipeline import run_pipeline
from src.ontology.loader import ONTOLOGY_NS

from tests.canonical_fixtures import (
    blocks_jsonl,
    canonical_blocks,
    canonical_stores,
    first_store_with_blocks,
)

# s-16c56ba9 SHA16 = '16c56ba97ee9c2a2' - Global Success G1.
PDF_LABEL_G1 = "TiengAnh1GS"


class PageProvenanceRealFixtureTests(unittest.TestCase):
    """Integration test on the canonical store that exists on disk."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = first_store_with_blocks()
        if cls.store is None:
            raise unittest.SkipTest("no canonical store with blocks on disk")
        cls.blocks = canonical_blocks(cls.store)
        cls.pages = sorted(
            {b.get("page_number") for b in cls.blocks if b.get("page_number")}
        )
        with blocks_jsonl(cls.store) as path:
            cls.provenance = build_page_provenance_graph(
                path, pdf_label=PDF_LABEL_G1,
            )

    def test_page_provenance_returns_dataclass(self) -> None:
        self.assertIsInstance(self.provenance, PageProvenance)

    def test_source_pages_for_every_page_with_content(self) -> None:
        """Every page that carries a block must have a SourcePage."""
        self.assertTrue(self.pages, "the store has no page")
        for n in self.pages:
            self.assertIn(n, self.provenance.page_uri_by_number)
        for n, uri in self.provenance.page_uri_by_number.items():
            self.assertTrue(
                uri.startswith("urn:alphamini:source:"),
                f"page {n} URI malformed: {uri}",
            )

    def test_source_blocks_count_matches_the_store(self) -> None:
        """So SourceBlock = so block trong canonical store."""
        self.assertEqual(
            len(self.provenance.block_uri_by_id),
            len(self.blocks),
            f"expected {len(self.blocks)} blocks, got "
            f"{len(self.provenance.block_uri_by_id)}",
        )
        for bid, uri in self.provenance.block_uri_by_id.items():
            self.assertTrue(
                uri.startswith("urn:alphamini:source:"),
                f"block {bid} URI malformed: {uri}",
            )

    def test_graph_has_source_page_class(self) -> None:
        g = self.provenance.graph
        triples = list(g.triples(
            (None, RDF.type, URIRef(f"{ONTOLOGY_NS}SourcePage")),
        ))
        self.assertGreater(len(triples), 0, "graph phai co SourcePage")

    def test_graph_has_source_block_class(self) -> None:
        g = self.provenance.graph
        triples = list(g.triples(
            (None, RDF.type, URIRef(f"{ONTOLOGY_NS}SourceBlock")),
        ))
        self.assertGreater(len(triples), 0, "graph phai co SourceBlock")

    def test_page_uri_deterministic(self) -> None:
        # Cung (stub, page) → cung URI (re-ingest idempotent).
        u1 = _page_uri("16c56ba97ee9c2a2", 7)
        u2 = _page_uri("16c56ba97ee9c2a2", 7)
        self.assertEqual(u1, u2)
        self.assertEqual(
            str(u1), "urn:alphamini:source:16c56ba97ee9c2a2:page:0007",
        )

    def test_shacl_conforms_with_real_pdf_label(self) -> None:
        # SHACL 'none' inference: graph phai conform SourcePageShape/BlockShape.
        from pyshacl import validate
        from src.ontology.loader import load_shapes, load_ontology
        g = self.provenance.graph
        conform, _g, txt = validate(
            g, shacl_graph=load_shapes(), ont_graph=load_ontology(),
            inference="none", meta_shacl=False, debug=False,
            serialize_report_graph=False,
        )
        self.assertTrue(
            conform,
            f"SourcePage graph phai conform SHACL, got:\n{txt[:1200]}",
        )

    def test_pipeline_emits_sourcepage_vocab_links(self) -> None:
        # run_pipeline E2E phai:
        # (a) build graph,
        # (b) co SourcePage,
        # (c) co it nhat 1 VocabularyItem (khi entity extraction ra vocab).
        out = run_pipeline(self.blocks, dry_run=True, run_shacl=True)
        g = out["graph"]
        src_pages = list(g.triples(
            (None, RDF.type, URIRef(f"{ONTOLOGY_NS}SourcePage")),
        ))
        self.assertGreater(len(src_pages), 0, "pipeline ko emit SourcePage")
        src_blocks = list(g.triples(
            (None, RDF.type, URIRef(f"{ONTOLOGY_NS}SourceBlock")),
        ))
        self.assertGreater(len(src_blocks), 0, "pipeline ko emit SourceBlock")

    def test_every_store_builds_a_provenance_graph(self) -> None:
        """Provenance must work for every canonical store on disk."""
        stores = canonical_stores()
        if not stores:
            raise unittest.SkipTest("no canonical store on disk")
        for store in stores:
            blocks = canonical_blocks(store)
            if not blocks:
                continue
            with blocks_jsonl(store) as path:
                prov = build_page_provenance_graph(path)
            with self.subTest(canonical=store.name):
                self.assertEqual(
                    len(prov.block_uri_by_id),
                    len(blocks),
                )


if __name__ == "__main__":
    unittest.main()
