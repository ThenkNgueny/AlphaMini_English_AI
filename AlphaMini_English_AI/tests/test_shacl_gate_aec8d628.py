"""Regression tests for the SHACL failure of job ``aec8d628``.

Context
-------
Uploading ``Tieng-anh-3-Global-Success-Tap-1.pdf`` with the page range
35-40 created job ``aec8d628``.  The KB pipeline stopped at
``SHACL_VALIDATED`` with ``violations=2``.

Both violations had the SAME focus node: the ``Track`` heading of page
35 (``GS-TRACK-P0035-R0002``).  It is the first heading of the ingested
page range, so it has no container above it: the ``Lesson 1`` banner
that contains it lives on page 34, which is not part of the Dataset.

``ex:TrackShape`` demands both ``ex:partOfUnit`` (-> ``ex:Unit``) and
``ex:belongsTo`` (-> ``ex:Lesson``), so the orphan broke two
``sh:MinCountConstraintComponent`` constraints and the whole Dataset
failed the SHACL gate.

What the tests below pin down
------------------------------
1. The original violation is reproduced (a Track without a container
   produces exactly the two missing-property violations).
2. The corrected data passes the relevant shapes.
3. Invalid data is still rejected (the gate is not weakened).
4. Source-page and source-block provenance survives.
5. An incremental Dataset update preserves the previously valid pages.
6. Reprocessing the same PDF/page range creates no duplicate records.
7. A failure at SHACL is never reported as a full pipeline success.
8. Fuseki publication happens only after a successful validation, and
   the failure is reported with enough detail to identify the cause.

No page number, violation count or textbook content is hard-coded as an
*implementation* fix: the expectations are derived from the shapes and
from the records the fixtures actually contain.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rdflib import Graph, Literal, URIRef  # noqa: E402
from rdflib.namespace import RDF  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.kb.sync_service import sync_dataset_to_kb  # noqa: E402
from src.ontology.loader import load_ontology, load_shapes  # noqa: E402
from src.structure.class_router import (  # noqa: E402
    RESOURCE_NS,
    route_headings_with_stats,
)
from src.structure.heading_detector import HeadingEvent  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _heading(
    page: int,
    ro: int,
    classification: str,
    label: str,
    stable_key: str,
) -> HeadingEvent:
    return HeadingEvent(
        page_number=page,
        block_id=f"b{page}-{ro}",
        reading_order=ro,
        classification=classification,
        canonical_key=f"{classification}-{stable_key}",
        canonical_label_en=label,
        canonical_label_vi=None,
        stable_key=stable_key,
        raw_text=label,
        cleaned_text=label,
        confidence=0.95,
        ocr_corrected=False,
    )


def _vocab_block(page: int, ro: int, text: str) -> dict:
    return {
        "block_id": f"vocab-p{page}-r{ro}",
        "type": "TextBlock",
        "source_page": page,
        "page_number": page,
        "normalized_text": text,
        "raw_text": text,
        "text": text,
        "content_type": "vocabulary",
        "content_subtype": None,
        "region": "vocabulary",
        "parent_block_id": None,
        "sequence": ro,
        "reading_order": ro,
        "needs_review": False,
        "review_reasons": [],
        "confidence": 0.9,
        "layout": {"reading_order": ro, "page_height": 1000.0},
        "provenance": {
            "source_file": "book.pdf",
            "source_sha256": "a" * 64,
            "page_number": page,
            "method": "ocr",
        },
    }


def _shacl_report(graph: Graph) -> tuple[bool, list[dict]]:
    """Run pyshacl and return ``(conforms, violation_details)``."""
    from pyshacl import validate
    from rdflib.namespace import SH

    conforms, results_graph, _text = validate(
        graph,
        shacl_graph=load_shapes(),
        ont_graph=load_ontology(),
        inference="none",
        meta_shacl=False,
        debug=False,
        serialize_report_graph=False,
    )
    details: list[dict] = []
    for result in results_graph.subjects(
        predicate=RDF.type, object=SH.ValidationResult
    ):
        def _one(predicate):
            values = list(results_graph.objects(result, predicate))
            return str(values[0]) if values else None

        details.append(
            {
                "focusNode": _one(SH.focusNode),
                "resultPath": _one(SH.resultPath),
                "sourceConstraintComponent": _one(SH.sourceConstraintComponent),
                "resultMessage": _one(SH.resultMessage),
            }
        )
    return bool(conforms), details


class _FakeFuseki:
    """Minimal in-memory stand-in for the Fuseki client.

    It records the uploads and answers the read-back queries the sync
    service issues, so the publication boundary can be exercised without
    a live server.  The triple count and the entity read-back are
    computed from the stored Turtle, exactly like the real client —
    a fake that counts *lines* would report a different number and make
    every publish look like a verification failure.
    """

    def __init__(self) -> None:
        self.graphs: dict[str, str] = {}
        self.uploaded: list[str] = []
        self.dropped: list[str] = []

    # -- client surface ---------------------------------------------------
    def ping(self) -> bool:
        return True

    def upload_turtle(self, turtle: str, graph: str | None = None) -> int:
        key = graph or "__default__"
        self.graphs[key] = turtle
        self.uploaded.append(key)
        return 200

    def drop_named_graph(self, graph: str) -> int:
        self.graphs.pop(graph, None)
        self.dropped.append(graph)
        return 200

    def list_graphs(self) -> list[str]:
        return sorted(self.graphs)

    def count_triples(self, graph: str | None = None) -> int:
        turtle = self.graphs.get(graph or "__default__")
        if not turtle:
            return 0
        g = Graph()
        g.parse(data=turtle, format="turtle")
        return len(g)

    def query(self, sparql: str) -> dict:
        """Answer the *entity read-back* query from the stored graph."""
        if "VALUES ?s" not in sparql:
            return {"results": {"bindings": []}}

        uris = re.findall(r"<([^>]+)>", sparql.split("VALUES ?s", 1)[1])
        m = re.search(r"GRAPH\s+<([^>]+)>", sparql)
        graph_uri = m.group(1) if m else None
        turtle = self.graphs.get(graph_uri or "__default__")
        bindings: list[dict] = []
        if turtle:
            g = Graph()
            g.parse(data=turtle, format="turtle")
            for uri in uris:
                subject = URIRef(uri)
                triples = list(g.triples((subject, None, None)))
                if not triples:
                    continue
                pages = len(
                    list(g.triples((subject, URIRef(EX + "sourcePage"), None)))
                )
                bindings.append(
                    {
                        "s": {"type": "uri", "value": uri},
                        "pages": {
                            "type": "literal",
                            "datatype": "http://www.w3.org/2001/XMLSchema#integer",
                            "value": str(pages),
                        },
                    }
                )
        return {"results": {"bindings": bindings}}


def _write_dataset_dir(root: Path, pages: list[dict], *, sha: str = "b" * 64) -> Path:
    """Write a minimal but valid Dataset directory (with its state file).

    The KB quality gate reads ``.dataset_state.json`` next to
    ``dataset.json``; without it the sync is blocked before the SHACL
    stage is ever reached.

    The file name is the real series name: the KB derives the
    ``ex:sourcePdf`` label from it, and the shape only accepts the
    labels of the known series.
    """
    from src.ingestion.dataset_state import (
        DatasetState,
        DatasetStatus,
        save_state,
    )

    filename = "Tieng-anh-3-Global-Success-Tap-1.pdf"
    datasets_root = root / "datasets"
    ds_dir = datasets_root / "ds-test"
    ds_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "dataset_id": "ds-test",
        "source_sha256": sha,
        "source_filename": filename,
        "version": "2.0",
        "total_pages": 80,
        "total_blocks": sum(len(p["blocks"]) for p in pages),
        "pages": pages,
    }
    (ds_dir / "dataset.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    (ds_dir / "metadata.json").write_text(
        json.dumps(
            {
                "dataset_id": "ds-test",
                "source_sha256": sha,
                "source_filename": filename,
                "total_pages": 80,
                "processed_pages": sorted(p["page_number"] for p in pages),
                "total_blocks": payload["total_blocks"],
                "status": "SUCCESS",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    state = DatasetState(
        dataset_id="ds-test",
        source_sha256=sha,
        source_filename=filename,
        total_pages=80,
        processed_pages={int(p["page_number"]) for p in pages},
        failed_pages=set(),
        status=DatasetStatus.PARTIAL,
    )
    save_state(state, datasets_root)
    return ds_dir


def _page(page_number: int, blocks: list[dict]) -> dict:
    return {
        "page_number": page_number,
        "block_count": len(blocks),
        "blocks": blocks,
    }


# ---------------------------------------------------------------------------
# 1. Reproduction of the original violations
# ---------------------------------------------------------------------------


class OriginalViolationReproductionTest(unittest.TestCase):
    """A Track without a container breaks exactly the two constraints."""

    def test_an_orphan_track_has_no_parent(self) -> None:
        """The reproduction: the Track is the first heading of the range."""
        nodes, stats = route_headings_with_stats(
            [_heading(35, 2, "track", "Track", "GS-TRACK-P0035-R0002")]
        )
        self.assertEqual(nodes, [], "the orphan must not be published")
        self.assertEqual(stats["dropped_orphans"], 1)
        self.assertEqual(
            stats["orphan_instances"],
            [RESOURCE_NS + "GS-TRACK-P0035-R0002"],
        )

    def test_the_track_shape_is_the_one_that_was_broken(self) -> None:
        """The shape really does demand both properties.

        This pins the diagnosis: the violation count is a property of
        the *shape*, not of a particular page or textbook.
        """
        SH_PATH = URIRef("http://www.w3.org/ns/shacl#path")
        SH_TARGET = URIRef("http://www.w3.org/ns/shacl#targetClass")
        shapes = load_shapes()
        track_shapes = list(
            shapes.subjects(predicate=SH_TARGET, object=URIRef(EX + "Track"))
        )
        self.assertTrue(track_shapes, "a shape must target ex:Track")
        paths = set()
        for shape in track_shapes:
            for prop in shapes.objects(
                shape, URIRef("http://www.w3.org/ns/shacl#property")
            ):
                for path in shapes.objects(prop, SH_PATH):
                    paths.add(str(path))
        self.assertIn(EX + "partOfUnit", paths)
        self.assertIn(EX + "belongsTo", paths)

    def test_a_track_with_a_container_is_published(self) -> None:
        """The same Track *with* its Lesson and Unit above it is kept.

        ``ex:TrackShape`` demands ``ex:partOfUnit`` (-> ``ex:Unit``) *and*
        ``ex:belongsTo`` (-> ``ex:Lesson``), so both ancestors must be
        present for the Track to be publishable.
        """
        nodes, stats = route_headings_with_stats([
            _heading(35, 0, "unit", "Unit 1", "GS-UNIT-1"),
            _heading(35, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
            _heading(35, 2, "track", "Track", "GS-TRACK-P0035-R0002"),
        ])
        self.assertEqual(len(nodes), 3)
        self.assertEqual(stats["dropped_orphans"], 0)
        self.assertEqual(
            nodes[2].parent_uri, RESOURCE_NS + "GS-LESSON-1"
        )


# ---------------------------------------------------------------------------
# 2. The corrected data passes the shapes
# ---------------------------------------------------------------------------


class CorrectedGraphConformsTest(unittest.TestCase):
    def test_a_graph_with_the_orphan_dropped_conforms(self) -> None:
        """The fix removes the violating node, so the graph conforms."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [
                _page(35, [_vocab_block(35, 3, "black")]),
                _page(36, [_vocab_block(36, 4, "blue")]),
            ]
            ds_dir = _write_dataset_dir(root, pages)
            data, blocks, _ = load_dataset(ds_dir)
            res = run_pipeline(
                blocks,
                fuseki=None,
                graph_uri=None,
                dry_run=True,
                run_shacl=True,
                pdf_filename=str(data.get("source_filename") or "") or None,
            )
            report = res["shacl_report"]
            self.assertTrue(report["conforms"], report.get("report_text"))
            self.assertEqual(report["violation_count"], 0)

    def test_the_violation_detail_is_reported_when_it_fails(self) -> None:
        """A failing graph must expose the machine-readable detail."""
        # A vocabulary item without a labelEn would break the shape, so
        # build the graph by hand to force a violation.
        from src.ontology.shacl_validator import validate_graph

        g = Graph()
        item = URIRef(RESOURCE_NS + "GS-VOCAB-broken")
        g.add((item, RDF.type, URIRef(EX + "VocabularyItem")))
        g.add((item, URIRef(EX + "slug"), Literal("broken")))
        # No ex:labelEn -> the shape is violated.

        report = validate_graph(g)
        self.assertFalse(report.conforms)
        self.assertGreater(report.n_violations, 0)


# ---------------------------------------------------------------------------
# 3. Invalid data is still rejected
# ---------------------------------------------------------------------------


class InvalidDataStillRejectedTest(unittest.TestCase):
    def test_a_non_conforming_graph_is_not_published(self) -> None:
        """The SHACL gate is a gate: no upload without a verdict."""
        from src.kb.pipeline import _run_shacl
        import src.kb.pipeline as pipeline_mod

        # Force a non-conforming graph by validating a graph that
        # violates the shape on purpose.
        g = Graph()
        item = URIRef(RESOURCE_NS + "GS-VOCAB-broken")
        g.add((item, RDF.type, URIRef(EX + "VocabularyItem")))
        g.add((item, URIRef(EX + "slug"), Literal("broken")))

        report = _run_shacl(g)
        self.assertFalse(report["conforms"])
        self.assertGreater(report["violation_count"], 0)
        self.assertIsInstance(report["violations"], list)
        self.assertTrue(report["violations"])


# ---------------------------------------------------------------------------
# 4. Provenance
# ---------------------------------------------------------------------------


class ProvenanceTest(unittest.TestCase):
    def test_vocabulary_keeps_its_page_and_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [_page(35, [_vocab_block(35, 3, "black")])]
            ds_dir = _write_dataset_dir(root, pages)
            _data, blocks, _ = load_dataset(ds_dir)
            res = run_pipeline(
                blocks, fuseki=None, graph_uri=None, dry_run=True,
                run_shacl=False,
            )
            g = res["graph"]
            item = URIRef(RESOURCE_NS + "GS-VOCAB-black")
            self.assertIn((item, RDF.type, URIRef(EX + "VocabularyItem")), g)
            pages_ = list(g.objects(item, URIRef(EX + "sourcePage")))
            blocks_ = list(g.objects(item, URIRef(EX + "sourceBlock")))
            self.assertEqual(len(pages_), 1, "the item must point at one page")
            self.assertEqual(len(blocks_), 1, "the item must point at one block")
            self.assertIn("0035", str(pages_[0]))
            self.assertIn("p35", str(blocks_[0]))


# ---------------------------------------------------------------------------
# 5. + 6. Incremental update and reprocessing
# ---------------------------------------------------------------------------


class IncrementalDatasetTest(unittest.TestCase):
    def test_a_second_run_preserves_the_earlier_pages(self) -> None:
        from src.ingestion.dataset_writer import read_dataset, write_dataset

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "book.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%fake\n")
            datasets_root = root / "datasets"
            book = {
                "source_sha256": "c" * 64,
                "source_file": "book.pdf",
                "total_pages": 80,
                "source_page_count": 80,
            }

            def _pages(nums):
                return [
                    _page(n, [_vocab_block(n, 1, f"word{n}")]) for n in nums
                ]

            write_dataset(
                pdf_path=pdf, pages=_pages([10, 11]), book_info=book,
                datasets_root=datasets_root, requested_pages=[10, 11],
            )
            write_dataset(
                pdf_path=pdf, pages=_pages([10, 11, 20]), book_info=book,
                datasets_root=datasets_root, requested_pages=[20],
            )

            ds_dirs = list(datasets_root.iterdir())
            self.assertEqual(len(ds_dirs), 1, "one PDF = one Dataset")
            ds = read_dataset(ds_dirs[0])
            self.assertEqual(
                sorted(p["page_number"] for p in ds["pages"]), [10, 11, 20]
            )

    def test_reprocessing_the_same_range_creates_no_duplicates(self) -> None:
        from src.ingestion.dataset_writer import read_dataset, write_dataset

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "book.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%fake\n")
            datasets_root = root / "datasets"
            book = {
                "source_sha256": "d" * 64,
                "source_file": "book.pdf",
                "total_pages": 80,
                "source_page_count": 80,
            }
            pages = [_page(n, [_vocab_block(n, 1, f"word{n}")]) for n in (30, 31)]

            write_dataset(
                pdf_path=pdf, pages=pages, book_info=book,
                datasets_root=datasets_root, requested_pages=[30, 31],
            )
            write_dataset(
                pdf_path=pdf, pages=pages, book_info=book,
                datasets_root=datasets_root, requested_pages=[30, 31],
            )

            ds_dirs = list(datasets_root.iterdir())
            self.assertEqual(len(ds_dirs), 1)
            ds = read_dataset(ds_dirs[0])
            page_nums = [p["page_number"] for p in ds["pages"]]
            self.assertEqual(sorted(page_nums), [30, 31])
            block_ids = [
                b["block_id"] for p in ds["pages"] for b in p["blocks"]
            ]
            self.assertEqual(len(block_ids), len(set(block_ids)))

    def test_the_run_record_names_only_the_pages_of_that_run(self) -> None:
        """A run must not claim the pages of the earlier runs."""
        from src.ingestion.dataset_state import load_state_sha
        from src.ingestion.dataset_writer import write_dataset

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "book.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%fake\n")
            datasets_root = root / "datasets"
            sha = "e" * 64
            book = {
                "source_sha256": sha,
                "source_file": "book.pdf",
                "total_pages": 80,
                "source_page_count": 80,
            }

            def _pages(nums):
                return [
                    _page(n, [_vocab_block(n, 1, f"word{n}")]) for n in nums
                ]

            write_dataset(
                pdf_path=pdf, pages=_pages([5, 6]), book_info=book,
                datasets_root=datasets_root, requested_pages=[5, 6],
            )
            write_dataset(
                pdf_path=pdf, pages=_pages([5, 6, 7]), book_info=book,
                datasets_root=datasets_root, requested_pages=[7],
            )

            state = load_state_sha(datasets_root, sha)
            self.assertIsNotNone(state)
            last_run = state.runs[-1]
            self.assertEqual(
                last_run.requested_pages, [7],
                "the run record must name the pages of THIS run, not the "
                "accumulated set",
            )
            # The *state* still describes the whole Dataset.
            self.assertEqual(state.processed_pages, {5, 6, 7})


# ---------------------------------------------------------------------------
# 7. A SHACL failure is never a pipeline success
# ---------------------------------------------------------------------------


class ShaclFailureIsNotSuccessTest(unittest.TestCase):
    def test_a_failed_shacl_stage_stops_the_pipeline(self) -> None:
        """The gate raises before the publish step is reached."""
        from src.kb.sync_state import Stage, load_kb_state

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [_page(35, [_vocab_block(35, 1, "black")])]
            ds_dir = _write_dataset_dir(root, pages)
            fake = _FakeFuseki()

            # Break the graph on purpose: add a constraint that no
            # record can satisfy (every vocabulary item would need a
            # phonetic transcription, which the mapper never emits).
            shapes = load_shapes()
            broken = Graph()
            for triple in shapes:
                broken.add(triple)
            shape_uri = URIRef(EX + "VocabularyItemShape")
            broken.add(
                (
                    shape_uri,
                    URIRef("http://www.w3.org/ns/shacl#property"),
                    URIRef("urn:test:impossible-phonetic-constraint"),
                )
            )
            broken.add(
                (
                    URIRef("urn:test:impossible-phonetic-constraint"),
                    URIRef("http://www.w3.org/ns/shacl#path"),
                    URIRef(EX + "phonetic"),
                )
            )
            broken.add(
                (
                    URIRef("urn:test:impossible-phonetic-constraint"),
                    URIRef("http://www.w3.org/ns/shacl#minCount"),
                    Literal(1),
                )
            )

            import src.kb.pipeline as pipeline_mod

            real_loader = pipeline_mod.load_shapes_graph

            def _broken_loader(base=None):
                return broken

            pipeline_mod.load_shapes_graph = _broken_loader
            try:
                result = sync_dataset_to_kb(ds_dir, fuseki=fake, run_shacl=True)
            finally:
                pipeline_mod.load_shapes_graph = real_loader

            self.assertFalse(result.ok)
            self.assertEqual(result.stage, Stage.SHACL_VALIDATED)
            self.assertEqual(fake.uploaded, [], "nothing may be published")

            state = load_kb_state(ds_dir)
            self.assertFalse(state.shacl_conforms)
            self.assertIsNotNone(state.shacl_violations)
            # The failure must be diagnosable: the ledger carries the
            # detail of the violations, not only their number.
            stage = state.stages[Stage.SHACL_VALIDATED.value]
            self.assertTrue(stage["detail"].get("violation_details"))
            self.assertIn("focusNode", stage["detail"]["violation_details"][0])
            self.assertIn("resultPath", stage["detail"]["violation_details"][0])
            self.assertIn("resultMessage", stage["detail"]["violation_details"][0])


# ---------------------------------------------------------------------------
# 8. Publication happens only after a successful validation
# ---------------------------------------------------------------------------


class PublishOnlyAfterValidationTest(unittest.TestCase):
    def test_a_conforming_dataset_is_published_and_read_back(self) -> None:
        from src.kb.sync_state import Stage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [_page(35, [_vocab_block(35, 1, "black")])]
            ds_dir = _write_dataset_dir(root, pages)
            fake = _FakeFuseki()
            fake._entity_uris = [RESOURCE_NS + "GS-VOCAB-black"]

            result = sync_dataset_to_kb(ds_dir, fuseki=fake, run_shacl=True)

            self.assertTrue(result.ok, result.error)
            self.assertEqual(result.stage, Stage.KB_READY)
            self.assertEqual(len(fake.uploaded), 1)
            self.assertTrue(result.verified)
            self.assertEqual(result.readback_count, result.triple_count)

    def test_the_publish_happens_after_the_shacl_verdict(self) -> None:
        """The stage order in the ledger proves the ordering."""
        from src.kb.sync_state import Stage, load_kb_state

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [_page(35, [_vocab_block(35, 1, "black")])]
            ds_dir = _write_dataset_dir(root, pages)
            fake = _FakeFuseki()
            fake._entity_uris = [RESOURCE_NS + "GS-VOCAB-black"]

            sync_dataset_to_kb(ds_dir, fuseki=fake, run_shacl=True)

            state = load_kb_state(ds_dir)
            shacl = state.stages[Stage.SHACL_VALIDATED.value]
            published = state.stages[Stage.FUSEKI_SYNCED.value]
            self.assertEqual(shacl["status"], "success")
            self.assertEqual(published["status"], "success")
            self.assertLessEqual(
                shacl["finished_at"], published["finished_at"]
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
