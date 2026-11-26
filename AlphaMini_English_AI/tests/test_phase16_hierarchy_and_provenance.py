"""PHASE 16 — Hierarchy semantics + provenance filename trên layout ONE.

Ba defect thật được chốt ở đây, mỗi cái có một regression test riêng:

P2 — hierarchy bị **đảo chiều**
    Router gắn heading vào heading đọc trước nó trong PDF. Khi ingest
    theo page range (bắt đầu từ giữa sách) "Lesson 3" có thể xuất hiện
    trước "Unit 10" ⇒ ``Unit 10`` trở thành con của ``Lesson 3`` ⇒
    graph phát hành ``Unit 10 belongsTo Lesson 3`` (ngược hierarchy) và
    ``Unit 10 partOfUnit Unit 10`` (self-loop: unit thuộc chính nó).

P4 — ``ex:pdfFilename`` ghi SHA stub thay vì tên PDF gốc
    Writer ghi ``0d20233d637d6d93.pdf`` dù metadata có tên thật
    ``Tieng-anh-3-Global-Success-Tap-1.pdf`` ⇒ người đọc graph không
    biết trang thuộc tập sách nào.

T4 — provenance test cũ trỏ layout legacy đã chết
    17 test skip vì fixture ``f-<fp>/<run>/blocks.jsonl`` không còn trên
    đĩa. Layout ONE (``s-<sha32>/canonical.json``) là store duy nhất
    hiện hành ⇒ test phải chạy trên layout ONE.

Test ở đây dùng **Dataset thật** trên đĩa (không hard-code ID cụ thể):
mọi Dataset trong ``data/datasets`` được sweep, và kiểm tra đều là
*invariant* (không self-loop, không quan hệ ngược, tên file khớp
metadata) nên áp dụng cho mọi sách trong bộ.
"""
from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from pathlib import Path

from rdflib import RDF, URIRef

from src.kb.dataset_loader import load_dataset
from src.kb.page_provenance import (
    _pdf_filename_literal,
    build_page_provenance_graph,
)
from src.kb.pipeline import run_pipeline
from src.ontology.loader import ONTOLOGY_NS
from src.structure.class_router import route_headings_with_stats
from src.structure.heading_detector import detect_headings


DATASETS_DIR = Path("data/datasets")
CANONICAL_DIR = Path("data/canonical")


def _local(uri: object) -> str:
    return str(uri).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _canonical_datasets() -> list[Path]:
    """Every real Dataset directory (backups / verify copies excluded)."""
    if not DATASETS_DIR.is_dir():
        return []
    out = []
    for d in sorted(DATASETS_DIR.glob("ds-*")):
        if not (d / "dataset.json").is_file():
            continue
        try:
            load_dataset(d)
        except Exception:
            # A backup / verify copy declares another dataset id — the
            # loader refuses to publish it, so it is not a Dataset.
            continue
        out.append(d)
    return out


def _canonical_stores() -> list[Path]:
    """Every canonical store directory in the ONE-per-source layout."""
    if not CANONICAL_DIR.is_dir():
        return []
    return [
        d for d in sorted(CANONICAL_DIR.glob("s-*"))
        if (d / "canonical.json").is_file()
    ]


@contextlib.contextmanager
def _blocks_file(blocks: list[dict]):
    """Write blocks to a temp JSONL and yield its path."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".jsonl", delete=False, encoding="utf-8"
    ) as fh:
        for block in blocks:
            fh.write(json.dumps(block) + "\n")
        path = Path(fh.name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


class HierarchySemanticsTest(unittest.TestCase):
    """P2 — the published hierarchy must not be inverted."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.datasets = _canonical_datasets()
        if not cls.datasets:
            raise unittest.SkipTest("no canonical Dataset on disk")
        cls.built: dict[Path, dict] = {}
        for d in cls.datasets:
            data, blocks, _report = load_dataset(d)
            out = run_pipeline(
                blocks,
                dry_run=True,
                run_shacl=True,
                pdf_filename=str(data.get("source_filename") or "") or None,
            )
            cls.built[d] = {"data": data, "out": out, "graph": out["graph"]}

    def test_no_hierarchy_link_points_at_its_own_subject(self) -> None:
        """``Unit partOfUnit Unit`` states that a unit contains itself."""
        for d, ctx in self.built.items():
            graph = ctx["graph"]
            with self.subTest(dataset=d.name):
                for pred in (
                    "partOfUnit", "belongsTo", "partOfBook", "partOfGrade"
                ):
                    p = URIRef(ONTOLOGY_NS + pred)
                    for subject, obj in graph.subject_objects(p):
                        self.assertNotEqual(
                            str(subject),
                            str(obj),
                            f"{_local(subject)} {pred} itself "
                            f"(self-loop in {d.name})",
                        )

    def test_a_unit_is_never_contained_by_a_lesson(self) -> None:
        """``Unit belongsTo Lesson`` inverts the hierarchy.

        The TBox declares the domain of ``ex:belongsTo`` as Lesson,
        Activity, Section and Track — a Unit is not among them, so a
        Unit may not carry the property at all.
        """
        for d, ctx in self.built.items():
            graph = ctx["graph"]
            p = URIRef(ONTOLOGY_NS + "belongsTo")
            with self.subTest(dataset=d.name):
                for subject in graph.subjects(p, None):
                    types = {
                        _local(t) for t in graph.objects(subject, RDF.type)
                    }
                    self.assertNotIn(
                        "Unit",
                        types,
                        f"{_local(subject)} (Unit) carries ex:belongsTo",
                    )

    def test_a_unit_never_claims_to_be_part_of_itself(self) -> None:
        """``ex:partOfUnit`` points at a *different* Unit or not at all."""
        for d, ctx in self.built.items():
            graph = ctx["graph"]
            p = URIRef(ONTOLOGY_NS + "partOfUnit")
            with self.subTest(dataset=d.name):
                for subject, obj in graph.subject_objects(p):
                    subject_types = {
                        _local(t) for t in graph.objects(subject, RDF.type)
                    }
                    obj_types = {
                        _local(t) for t in graph.objects(obj, RDF.type)
                    }
                    self.assertIn("Unit", obj_types)
                    if "Unit" in subject_types:
                        self.fail(
                            f"{_local(subject)} is a Unit and carries "
                            f"ex:partOfUnit — a unit cannot be part of a unit",
                        )

    def test_every_belongs_to_target_is_a_lesson_or_a_unit(self) -> None:
        """The target of ``ex:belongsTo`` must be a hierarchy container."""
        for d, ctx in self.built.items():
            graph = ctx["graph"]
            p = URIRef(ONTOLOGY_NS + "belongsTo")
            with self.subTest(dataset=d.name):
                for subject, obj in graph.subject_objects(p):
                    obj_types = {
                        _local(t) for t in graph.objects(obj, RDF.type)
                    }
                    self.assertTrue(
                        obj_types & {"Lesson", "Unit"},
                        f"{_local(subject)} belongsTo {_local(obj)} "
                        f"({obj_types}) — not a hierarchy container",
                    )

    def test_the_graph_still_conforms_to_shacl(self) -> None:
        """The hierarchy fix must not break the SHACL gate."""
        for d, ctx in self.built.items():
            report = ctx["out"].get("shacl_report") or {}
            with self.subTest(dataset=d.name):
                self.assertTrue(
                    report.get("conforms"),
                    f"{d.name}: {report.get('violation_count')} violations",
                )

    def test_a_heading_is_never_contained_by_a_deeper_container(self) -> None:
        """The router must respect the containment level of the class.

        ``Book -> Unit -> Lesson -> Section / Track -> Activity``: a Unit
        may not be contained by a Section, a Lesson not by an Activity.
        """
        from src.structure.class_router import _HIERARCHY_DEPTH

        for d in _canonical_datasets():
            _data, blocks, _report = load_dataset(d)
            events = detect_headings(blocks)
            nodes, _stats = route_headings_with_stats(events)
            by_uri = {n.instance_uri: n for n in nodes}
            with self.subTest(dataset=d.name):
                for node in nodes:
                    if not node.parent_uri:
                        continue
                    parent = by_uri.get(node.parent_uri)
                    if parent is None:
                        continue
                    child_depth = _HIERARCHY_DEPTH.get(
                        _local(node.class_uri), 0
                    )
                    parent_depth = _HIERARCHY_DEPTH.get(
                        _local(parent.class_uri), 0
                    )
                    self.assertLess(
                        parent_depth,
                        child_depth,
                        f"{_local(parent.class_uri)} contains "
                        f"{_local(node.class_uri)} — inverted level",
                    )

    def test_the_ordering_is_a_dense_sequence_inside_its_container(self) -> None:
        """``ex:orderInUnit`` / ``ex:orderInBook`` must be 1-based.

        The order was computed over *all* siblings of a parent, so a
        Unit whose page range contained no other Unit got the position of
        the Lesson that happened to share its parent.

        The sequence is **container-local**, as the ontology declares:
        ``ex:orderInUnit`` numbers the Lessons *inside* one Unit and
        ``ex:orderInBook`` numbers the Units *inside* one Book.  Both
        restart at 1 per container, so the density has to be checked
        per container — a global check would wrongly demand that the
        second Unit's first Lesson continues the first Unit's
        numbering.
        """
        container_of = {
            "orderInUnit": "partOfUnit",
            "orderInBook": "partOfBook",
        }
        for d, ctx in self.built.items():
            graph = ctx["graph"]
            with self.subTest(dataset=d.name):
                for pred, container in container_of.items():
                    p = URIRef(ONTOLOGY_NS + pred)
                    cp = URIRef(ONTOLOGY_NS + container)
                    groups: dict[str, list[int]] = {}
                    for subject, value in graph.subject_objects(p):
                        parent = graph.value(subject, cp)
                        key = str(parent) if parent else "<none>"
                        groups.setdefault(key, []).append(int(value))
                    if not groups:
                        continue
                    for key, values in groups.items():
                        values = sorted(values)
                        self.assertEqual(
                            values,
                            list(range(1, len(values) + 1)),
                            f"{pred} inside {_local(key)} must be a dense "
                            f"1-based sequence, got {values}",
                        )


class ProvenanceFilenameTest(unittest.TestCase):
    """P4 — ``ex:pdfFilename`` must carry the real PDF name."""

    def test_the_literal_is_the_original_file_name(self) -> None:
        self.assertEqual(
            _pdf_filename_literal(
                "Tieng-anh-3-Global-Success-Tap-1.pdf", "abc123"
            ),
            "Tieng-anh-3-Global-Success-Tap-1.pdf",
        )

    def test_only_the_file_name_is_kept_never_a_path(self) -> None:
        self.assertEqual(
            _pdf_filename_literal(
                r"C:\Users\ADMIN\Downloads\Tieng-anh-3-Global-Success-Tap-1.pdf",
                "abc123",
            ),
            "Tieng-anh-3-Global-Success-Tap-1.pdf",
        )

    def test_the_sha_stub_is_only_a_fallback(self) -> None:
        self.assertEqual(_pdf_filename_literal(None, "abc123"), "abc123.pdf")
        self.assertEqual(_pdf_filename_literal("", "abc123"), "abc123.pdf")
        self.assertEqual(_pdf_filename_literal("   ", "abc123"), "abc123.pdf")

    def test_the_published_graph_carries_the_metadata_name(self) -> None:
        """The name in the graph must be the name in the Dataset metadata."""
        datasets = _canonical_datasets()
        if not datasets:
            raise unittest.SkipTest("no canonical Dataset on disk")
        checked = 0
        for d in datasets:
            data, blocks, _report = load_dataset(d)
            expected = str(data.get("source_filename") or "").strip()
            if not expected:
                continue
            out = run_pipeline(
                blocks,
                dry_run=True,
                run_shacl=False,
                pdf_filename=expected,
            )
            graph = out["graph"]
            names = {
                str(v)
                for v in graph.objects(
                    None, URIRef(ONTOLOGY_NS + "pdfFilename")
                )
            }
            with self.subTest(dataset=d.name):
                self.assertTrue(names, "no ex:pdfFilename in the graph")
                self.assertEqual(
                    names,
                    {expected},
                    "ex:pdfFilename must be the original PDF name",
                )
                checked += 1
        self.assertGreater(checked, 0, "no Dataset carried a source filename")

    def test_a_block_without_a_recorded_name_still_gets_a_value(self) -> None:
        """A source whose name was never recorded keeps the stub."""
        block = {
            "block_id": "d0123456789abcdef-p0035-b0001",
            "block_type": "TextBlock",
            "document_id": "0d20233d637d6d93" + "0" * 48,
            "page_number": 35,
            "raw_text": "UNIT 10",
            "normalized_text": "UNIT 10",
            "layout": {"reading_order": 1, "bbox": [0, 0, 10, 10]},
        }
        with _blocks_file([block]) as path:
            provenance = build_page_provenance_graph(path)
        names = {
            str(v)
            for v in provenance.graph.objects(
                None, URIRef(ONTOLOGY_NS + "pdfFilename")
            )
        }
        self.assertEqual(names, {"0d20233d637d6d93.pdf"})


class LayoutOneProvenanceTest(unittest.TestCase):
    """T4 — provenance must work on the ONE-per-source canonical layout.

    The canonical store writes ``s-<sha32>/canonical.json``; the legacy
    ``f-<fp>/<run>/blocks.jsonl`` layout is gone from disk, so every
    test that pointed at it silently skipped.  These tests read the
    layout that actually exists and assert the real coverage.
    """

    def test_the_one_layout_exists_on_disk(self) -> None:
        stores = _canonical_stores()
        if not stores:
            raise unittest.SkipTest("no canonical store on disk")
        self.assertGreater(len(stores), 0)

    def test_every_page_and_block_is_covered_by_provenance(self) -> None:
        """100 % of the pages and blocks of the canonical store.

        A page that carries no block (a page whose OCR failed) has no
        content, so it has no ``SourcePage`` either — the provenance
        describes *content*, not the attempt.  The assertion therefore
        covers every page that actually has a block.
        """
        stores = _canonical_stores()
        if not stores:
            raise unittest.SkipTest("no canonical store on disk")
        for d in stores:
            payload = json.loads(
                (d / "canonical.json").read_text(encoding="utf-8")
            )
            blocks = payload.get("blocks") or []
            pages = payload.get("pages") or []
            if not blocks:
                continue
            pages_with_blocks = {
                b.get("page_number")
                for b in blocks
                if b.get("page_number") is not None
            }
            with _blocks_file(blocks) as path:
                prov = build_page_provenance_graph(path)
            with self.subTest(canonical=d.name):
                self.assertEqual(
                    len(prov.block_uri_by_id),
                    len(blocks),
                    "every canonical block must have a SourceBlock",
                )
                self.assertEqual(
                    set(prov.page_uri_by_number),
                    pages_with_blocks,
                    "every page that carries a block must have a SourcePage",
                )
                # A page record without content stays uncovered, and the
                # difference is visible rather than silent.
                for page in pages:
                    number = page.get("page_number")
                    if number is None or number in pages_with_blocks:
                        continue
                    self.assertNotIn(
                        number,
                        prov.page_uri_by_number,
                        f"page {number} has no block — it must not be "
                        f"declared as a SourcePage",
                    )

    def test_the_provenance_graph_conforms_to_shacl(self) -> None:
        from pyshacl import validate

        from src.ontology.loader import load_ontology, load_shapes

        stores = _canonical_stores()
        if not stores:
            raise unittest.SkipTest("no canonical store on disk")
        for d in stores:
            payload = json.loads((d / "canonical.json").read_text(encoding="utf-8"))
            blocks = payload.get("blocks") or []
            if not blocks:
                continue
            with _blocks_file(blocks) as path:
                prov = build_page_provenance_graph(path)
            conform, _g, text = validate(
                prov.graph,
                shacl_graph=load_shapes(),
                ont_graph=load_ontology(),
                inference="none",
                meta_shacl=False,
                debug=False,
                serialize_report_graph=False,
            )
            with self.subTest(canonical=d.name):
                self.assertTrue(
                    conform,
                    f"provenance graph must conform:\n{text[:1500]}",
                )


if __name__ == "__main__":
    unittest.main()
