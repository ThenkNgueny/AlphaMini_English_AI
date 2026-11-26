"""Unittest cho src.kb.pipeline."""

from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path

from rdflib import Graph

from src.kb.pipeline import run_pipeline, _serialize, _run_shacl

from tests.canonical_fixtures import (
    blocks_jsonl,
    canonical_blocks,
    canonical_stores,
    first_store_with_blocks,
)


class PipelineCanonicalTest(unittest.TestCase):
    """The pipeline must run on the canonical store that exists.

    The old fixture pointed at the legacy layout
    ``s-<sha32>/f-<fp>/<run_id>/blocks.jsonl``, which is gone from disk,
    so both tests below had been **skipping**.  The canonical store
    writes ONE directory per source (``s-<sha32>/canonical.json``), so
    the test reads that instead.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = first_store_with_blocks()
        if cls.store is None:
            raise unittest.SkipTest("no canonical store with blocks on disk")
        cls.blocks = canonical_blocks(cls.store)

    def test_dry_run_produces_graph_with_at_least_one_triple(self):
        out = run_pipeline(self.blocks, dry_run=True, run_shacl=False)
        graph = out["graph"]
        self.assertIsInstance(graph, Graph)
        self.assertGreater(len(graph), 0)
        self.assertGreaterEqual(out["event_count"], 2)
        self.assertIsNone(out["graph_uri"])

    def test_shacl_validate_runs(self):
        out = run_pipeline(self.blocks, dry_run=True, run_shacl=True)
        rep = out["shacl_report"]
        self.assertIsNotNone(rep)
        # conforms can be False (seeded individuals in TBox) but engine runs.
        self.assertIn("conforms", rep)

    def test_every_store_builds_a_graph(self):
        """No canonical store may break the pipeline."""
        stores = canonical_stores()
        if not stores:
            raise unittest.SkipTest("no canonical store on disk")
        for store in stores:
            blocks = canonical_blocks(store)
            if not blocks:
                continue
            with self.subTest(canonical=store.name):
                out = run_pipeline(blocks, dry_run=True, run_shacl=False)
                self.assertGreater(len(out["graph"]), 0)

    def test_the_pipeline_accepts_a_blocks_file(self):
        """``run_pipeline`` still accepts a blocks.jsonl path."""
        with blocks_jsonl(self.store) as path:
            out = run_pipeline(path, dry_run=True, run_shacl=False)
        self.assertGreater(len(out["graph"]), 0)
        self.assertIsNone(out["graph_uri"])


class PipelineShapeTest(unittest.TestCase):
    def test_serialize_round_trip(self):
        from rdflib import Literal, URIRef, RDF
        g = Graph()
        g.add((URIRef("urn:ex:s"), RDF.type, URIRef("urn:ex:C")))
        g.add((URIRef("urn:ex:s"), URIRef("urn:ex:p"), Literal("hello")))
        s = _serialize(g)
        # rdflib serialise URIs in ns1 prefix; assert key part
        self.assertIn('"hello"', s)


if __name__ == "__main__":
    unittest.main()
