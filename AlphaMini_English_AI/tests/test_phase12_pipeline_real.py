"""Phase 12 T6: Real-fixture KB pipeline integration test.

Chạy ``run_pipeline`` với canonical blocks.jsonl thật (từ upload PDF
``s-16c56ba9...``) trong ``dry_run=True`` mode để xác nhận:

* ``rdflib.Graph`` được build từ blocks.
* Số triple > 0 (pipeline hoạt động, không silent-zero).
* ``event_count`` >= 2 (>= 1 node + 1 entity).
* ``shacl_report`` chạy được và có key ``conforms``.
* Không tốn Fuseki call (graph_uri vẫn None).
* Mỗi fixture đều parse được ``blocks.jsonl`` không crash.

Test này BỔ SUNG cho ``tests/test_pipeline.py`` (chỉ test 1 fixture
cũ); ở đây em sweep tất cả fixtures thực từ upload gần nhất để phát
hiện regression trên file mới hơn.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.kb.pipeline import run_pipeline

from tests.canonical_fixtures import (
    blocks_jsonl,
    canonical_blocks,
    canonical_stores,
)


class Phase12RealPipelineTest(unittest.TestCase):
    """Dry-run pipeline trên mọi canonical store thật.

    Fixture cũ quét ``*.rglob("blocks.jsonl")`` trong một session upload —
    layout legacy đã chết ⇒ 4 test **skip**.  Canonical store hiện hành
    là ``s-<sha32>/canonical.json``, nên test sweep store thật.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.stores = [
            (d, canonical_blocks(d))
            for d in canonical_stores()
        ]
        cls.stores = [(d, b) for d, b in cls.stores if b]
        if not cls.stores:
            raise unittest.SkipTest(
                "no canonical store with blocks on disk."
            )

    def test_at_least_one_real_fixture_present(self) -> None:
        """Session thật phải có ≥ 1 store (assert setup đúng)."""
        self.assertGreaterEqual(len(self.stores), 1)
        for d, blocks in self.stores:
            self.assertTrue(d.is_dir(), f"missing: {d}")
            self.assertGreater(len(blocks), 0, f"no blocks in {d}")

    def test_all_real_fixtures_parse_as_jsonl(self) -> None:
        """Mỗi store phải parse được thành JSONL (không crash)."""
        for d, blocks in self.stores:
            with blocks_jsonl(d) as path:
                with path.open(encoding="utf-8") as fh:
                    lines = [ln for ln in fh if ln.strip()]
            with self.subTest(canonical=d.name):
                self.assertGreater(len(lines), 0, f"empty: {d}")
                for ln in lines:
                    obj = json.loads(ln)
                    self.assertIsInstance(obj, dict, f"bad line in {d}")

    def test_dry_run_pipeline_produces_graph_for_each_fixture(self) -> None:
        """Pipeline dry-run trên mỗi store phải build rdflib.Graph > 0 triple."""
        for d, blocks in self.stores:
            with self.subTest(canonical=d.name):
                out = run_pipeline(blocks, dry_run=True, run_shacl=False)
                from rdflib import Graph
                self.assertIsInstance(out["graph"], Graph)
                self.assertGreater(
                    len(out["graph"]), 0,
                    f"empty graph for {d}",
                )
                self.assertGreaterEqual(
                    out["event_count"], 2,
                    f"event_count too low for {d}",
                )
                # dry-run không ghi Fuseki.
                self.assertIsNone(
                    out["graph_uri"],
                    f"dry-run leaked graph_uri for {d}",
                )

    def test_shacl_engine_runs_on_first_fixture(self) -> None:
        """SHACL report chạy được và có key 'conforms' (True/False đều OK)."""
        first, blocks = self.stores[0]
        out = run_pipeline(blocks, dry_run=True, run_shacl=True)
        rep = out["shacl_report"]
        self.assertIsNotNone(rep, "shacl_report missing")
        self.assertIn("conforms", rep)
        self.assertIsInstance(rep["conforms"], bool)


if __name__ == "__main__":
    unittest.main()
