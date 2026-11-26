"""Incremental Dataset update contract (Goal F / J.10).

The contract under test:

* **One PDF = one Dataset.**  A page-range ingest, a re-ingest and a
  *changed* page must all land in the SAME dataset directory.
* **Page range is not dataset identity.**  Ingesting pages 1-3 and then
  pages 4-6 of the same PDF must not create a second dataset.
* **A content change must be visible to the KB.**  When a page's records
  change, the published named graph must change too, the old graph must
  be removed (no stale triples), and the graph of *another* dataset must
  never be touched.
* **A retry must not duplicate triples.**

These tests use a fake Fuseki (no server) for the KB half and the real
``write_dataset`` writer for the Dataset half, so they exercise the
production code paths without touching the production dataset or graph.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.ingestion.dataset_writer import read_dataset, write_dataset
from src.kb.sync_service import sync_dataset_to_kb


# ---------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------


def _pdf(root: Path, name: str = "lesson.pdf") -> Path:
    path = root / name
    path.write_bytes(b"%PDF-1.4\nfake\n%%EOF\n")
    return path


def _block(block_id: str, page: int, text: str, order: int) -> dict:
    return {
        "block_id": block_id,
        "block_type": "TextBlock",
        "normalized_text": text,
        "raw_text": text,
        "text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "a" * 64,
        "layout": {
            "bbox": [10.0, 10.0 + order * 40, 400.0, 10.0 + order * 40],
            "coordinate_space": "cleaned_image_pixel",
            "reading_order": order,
        },
        "quality": {"confidence": 0.99, "needs_review": False, "review_reasons": []},
        "provenance": {"source_sha256": "a" * 64, "page_number": page},
    }


def _page(number: int, blocks: list[dict]) -> dict:
    return {
        "page_number": number,
        "status": "SUCCESS",
        "blocks": blocks,
    }


def _book(sha: str = "a" * 64, total_pages: int = 6) -> dict:
    return {
        "source_sha256": sha,
        "source_file": "lesson.pdf",
        "total_pages": total_pages,
    }


class FakeFuseki:
    """In-memory stand-in for :class:`FusekiClient`."""

    def __init__(self) -> None:
        self.graphs: dict[str, str] = {}
        self.uploaded: list[str] = []
        self.dropped: list[str] = []

    def ping(self) -> bool:
        return True

    def upload_turtle(self, turtle: str, graph: str | None = None) -> int:
        key = graph or "__default__"
        self.graphs[key] = turtle
        self.uploaded.append(key)
        return 200

    def drop_named_graph(self, graph_uri: str) -> int:
        self.graphs.pop(graph_uri, None)
        self.dropped.append(graph_uri)
        return 200

    def list_graphs(self) -> list[str]:
        return sorted(self.graphs)

    def count_triples(self, graph: str | None = None) -> int:
        turtle = self.graphs.get(graph or "__default__")
        if not turtle:
            return 0
        from rdflib import Graph as RdfGraph

        g = RdfGraph()
        g.parse(data=turtle, format="turtle")
        return len(g)

    def query(self, sparql: str) -> dict:
        """Answer the entity read-back honestly.

        The publish path queries the named graph back to prove that the
        entities it generated really arrived.  A fake that always
        answered "nothing found" would make every publish look like a
        verification failure, and a fake that always answered "all
        found" would make the verification meaningless.  The fake parses
        the uploaded Turtle and reports the URIs that are really there.
        """
        if "VALUES" not in sparql or "GRAPH" not in sparql:
            return {"results": {"bindings": []}}

        import re

        values = re.search(r"VALUES\s+\?\w+\s*\{([^}]*)\}", sparql)
        graph = re.search(r"GRAPH\s+<([^>]+)>", sparql)
        if values is None or graph is None:
            return {"results": {"bindings": []}}

        uris = re.findall(r"<([^>]+)>", values.group(1))
        turtle = self.graphs.get(graph.group(1), "")
        found: list[dict] = []
        if turtle:
            from rdflib import Graph as RdfGraph
            from rdflib import URIRef

            parsed = RdfGraph()
            parsed.parse(data=turtle, format="turtle")
            for uri in uris:
                subject = URIRef(uri)
                if (subject, None, None) not in parsed:
                    continue
                pages = list(parsed.objects(subject, URIRef(
                    "https://alphamini.edu.vn/ontology#sourcePage"
                )))
                found.append(
                    {
                        "s": {"type": "uri", "value": uri},
                        "pages": {"type": "literal", "value": str(len(pages))},
                    }
                )
        return {"results": {"bindings": found}}


def _write(tmp_path: Path, pages: list[dict], *, sha: str = "a" * 64) -> tuple[str, Path]:
    pdf = _pdf(tmp_path)
    dataset_id, dataset_dir, _meta = write_dataset(
        pdf_path=pdf,
        pages=pages,
        book_info=_book(sha=sha),
        datasets_root=tmp_path / "datasets",
    )
    return dataset_id, dataset_dir


def _page1_text(dataset_dir: Path) -> list[str]:
    data = read_dataset(dataset_dir)
    for page in data["pages"]:
        if page["page_number"] == 1:
            return [b.get("text", "") for b in page["blocks"]]
    raise AssertionError("page 1 missing")


# ---------------------------------------------------------------------
# Dataset identity
# ---------------------------------------------------------------------


class TestDatasetIdentity:
    def test_two_page_ranges_produce_one_dataset(self, tmp_path):
        first_pages = [
            _page(1, [_block("b1", 1, "UNIT 10", 1), _block("b2", 1, "I have a bag.", 2)]),
        ]
        second_pages = [
            _page(2, [_block("b3", 2, "It is blue.", 1)]),
        ]

        id_a, dir_a = _write(tmp_path, first_pages)
        id_b, dir_b = _write(tmp_path, second_pages)

        assert id_a == id_b, "page range must not change the dataset identity"
        assert dir_a == dir_b, "the same PDF must not create a second dataset"

        datasets = [p for p in (tmp_path / "datasets").iterdir() if p.is_dir()]
        assert len(datasets) == 1, "exactly one dataset directory must exist"

        data = read_dataset(dir_a)
        pages = [p["page_number"] for p in data["pages"]]
        assert pages == [1, 2], f"pages must be the sorted union, got {pages}"

    def test_changed_page_is_replaced_in_place(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        # Re-ingest the same page with corrected content.
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a blue bag.", 1)])],
        )

        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        assert _page1_text(dataset_dir) == ["I have a blue bag."], (
            "the corrected record must replace the stale one"
        )

    def test_richer_record_is_not_replaced_by_a_poorer_one(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1), _block("b2", 1, "It is red.", 2)])],
        )
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )

        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        assert _page1_text(dataset_dir) == ["I have a red bag.", "It is red."], (
            "a re-ingest that loses content must not overwrite the richer record"
        )


# ---------------------------------------------------------------------
# KB publish on a changed Dataset
# ---------------------------------------------------------------------


class TestKbFollowsDatasetChange:
    def test_changed_page_changes_the_graph_and_drops_the_old_one(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()

        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert first.ok is True
        old_graph = first.graph_uri
        assert old_graph in fake.graphs

        # Correct the source content.
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a blue bag.", 1)])],
        )
        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert second.ok is True
        assert second.graph_uri != old_graph, (
            "a content change must produce a new KB version / graph"
        )
        assert old_graph not in fake.graphs, "the stale graph must be dropped"
        assert old_graph in fake.dropped
        assert second.graph_uri in fake.graphs

        # The new graph must carry the corrected text, the old one must not.
        assert "blue" in fake.graphs[second.graph_uri]
        assert "red" not in fake.graphs[second.graph_uri]

    def test_unchanged_dataset_reuses_the_same_graph(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()

        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert first.graph_uri == second.graph_uri
        assert second.skipped is True, "an unchanged Dataset must not republish"
        assert len(fake.uploaded) == 1, "only one upload may happen"

    def test_retry_does_not_duplicate_triples(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()

        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        forced = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False, force=True)

        assert forced.triple_count == first.triple_count, (
            "a forced rebuild must not change the number of triples"
        )
        assert fake.count_triples(first.graph_uri) == first.triple_count

    def test_graph_of_another_dataset_is_never_dropped(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()
        other = "urn:alphamini:kb:ds-other:kb-v2:aaaaaaaaaaaa"
        fake.graphs[other] = "@prefix ex: <x> .\nex:a ex:b ex:c ."

        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert other in fake.graphs, "another dataset's graph must survive"

    def test_kb_state_records_the_current_graph(self, tmp_path):
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        state = json.loads(
            (dataset_dir / ".kb_state.json").read_text(encoding="utf-8")
        )
        assert state["graph_uri"] == result.graph_uri
        assert state["triple_count"] == result.triple_count
        # The stage ledger must show the publish as successful, not only the
        # top-level counters.
        assert state["stages"]["FUSEKI_SYNCED"]["status"] == "success"
        assert state["stages"]["KB_READY"]["status"] in {"success", "skipped"}

    def test_a_failed_run_does_not_point_the_ledger_at_an_unpublished_graph(
        self, tmp_path
    ):
        """Một run thất bại không được để lại ledger trỏ tới graph chưa publish.

        Nguyên nhân gốc: ``dataset_fingerprint`` / ``kb_version`` /
        ``graph_uri`` được ghi vào ledger *trước* khi upload.  Khi SHACL
        chặn graph, ledger trỏ tới một graph chưa từng tồn tại trong
        Fuseki, còn graph cũ (đang chạy) bị bỏ rơi.  Ledger và Fuseki
        bất đồng về nội dung đang "live", và inventory báo cáo một
        graph URI không tồn tại.

        Ledger phải mô tả *publication đã xác minh*, nên nó chỉ được
        cập nhật sau khi read-back thành công.
        """
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a red bag.", 1)])],
        )
        dataset_dir = next(p for p in (tmp_path / "datasets").iterdir() if p.is_dir())
        fake = FakeFuseki()

        # A first, successful publication.
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert first.ok is True

        # Now change the content so the next run needs a NEW graph, and
        # make the upload fail before the graph is written.
        _write(
            tmp_path,
            [_page(1, [_block("b1", 1, "I have a blue bag.", 1)])],
        )

        class FailingUpload(FakeFuseki):
            def upload_turtle(self, turtle: str, graph: str | None = None) -> int:
                raise RuntimeError("upload refused")

        failed = sync_dataset_to_kb(
            dataset_dir, fuseki=FailingUpload(), run_shacl=False, force=True
        )
        assert failed.ok is False

        state = json.loads(
            (dataset_dir / ".kb_state.json").read_text(encoding="utf-8")
        )
        # The ledger still describes the *previous*, verified publication.
        assert state["graph_uri"] == first.graph_uri, (
            "a failed run must not move the ledger to an unpublished graph"
        )
        assert state["dataset_fingerprint"] == first.dataset_fingerprint
        assert state["kb_version"] == first.kb_version
        # And the graph it names really exists in the store.
        assert first.graph_uri in fake.graphs
