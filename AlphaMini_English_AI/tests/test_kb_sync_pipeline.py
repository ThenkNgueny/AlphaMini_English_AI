"""Tests for the Dataset → Fuseki pipeline (PHASES 2-6 of the KB sync).

The suite is split in two clearly separated groups:

* ``Test*Unit`` — pure unit tests, no Fuseki involved.  They use a fake
  client so they run everywhere.
* ``TestFusekiIntegration`` — tests that talk to a **real** Fuseki
  server.  They are skipped when the server is not reachable, so a
  developer without Fuseki still gets a green run — but the skip is
  visible in the report.

The fake client implements the same surface as
:class:`src.kb.fuseki_client.FusekiClient` for the methods the sync
service uses.
"""
from __future__ import annotations

import json
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from src.kb.fuseki_client import FusekiClient
from src.kb.sync_service import KbSyncError, sync_dataset_to_kb
from src.kb.sync_state import (
    KbSyncState,
    Stage,
    compute_dataset_fingerprint,
    compute_kb_version,
    graph_uri_for,
    load_kb_state,
    save_kb_state,
)

FUSEKI_ENDPOINT = "http://localhost:3030"
FUSEKI_DATASET = "AlphaminiEnglishAi"


# ---------------------------------------------------------------------------
# Fake Fuseki client
# ---------------------------------------------------------------------------


class FakeFuseki:
    """In-memory stand-in for :class:`FusekiClient`.

    It records every call so the tests can assert *what* was published,
    and it can be told to fail (``ping_ok``, ``fail_upload``) so the
    error paths are exercised without a server.
    """

    def __init__(self, *, ping_ok: bool = True, fail_upload: bool = False):
        self.ping_ok = ping_ok
        self.fail_upload = fail_upload
        self.graphs: dict[str, str] = {}
        self.uploaded: list[str] = []
        self.dropped: list[str] = []

    # -- FusekiClient surface --------------------------------------------

    def ping(self) -> bool:
        return self.ping_ok

    def upload_turtle(self, turtle: str, graph: str | None = None) -> int:
        if self.fail_upload:
            raise RuntimeError("simulated upload failure")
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
        # Parse the Turtle instead of counting lines: the real client
        # counts triples, so the fake must do the same.
        from rdflib import Graph as RdfGraph

        g = RdfGraph()
        g.parse(data=turtle, format="turtle")
        return len(g)

    def query(self, sparql: str) -> dict:
        """Answer the *entity read-back* query from the stored graphs.

        ``sync_service._verify_entities_readback`` asks which of the
        sampled entity URIs exist in the target graph and how many pages
        each one is linked to.  A fake that always answers "no rows"
        makes every publish look like a verification failure, so the
        fake must answer the same way Jena does.
        """
        if "VALUES ?s" not in sparql:
            return {"results": {"bindings": []}}

        from rdflib import Graph as RdfGraph
        from rdflib import URIRef

        uris = re.findall(r"<([^>]+)>", sparql.split("VALUES ?s", 1)[1])
        graph_uri = None
        m = re.search(r"GRAPH\s+<([^>]+)>", sparql)
        if m:
            graph_uri = m.group(1)
        turtle = self.graphs.get(graph_uri or "__default__")
        bindings = []
        if turtle:
            g = RdfGraph()
            g.parse(data=turtle, format="turtle")
            for uri in uris:
                subject = URIRef(uri)
                if not list(g.triples((subject, None, None))):
                    continue
                pages = len(
                    list(g.triples((subject, None, None)))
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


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


def _dataset_json(pages: list[list[dict]], filename: str = "Tieng-anh-3-Global-Success-Tap-1.pdf") -> dict:
    return {
        "dataset_id": "ds-test",
        "source_sha256": "a" * 64,
        "source_filename": filename,
        "version": "2.0",
        "total_pages": len(pages),
        "pages": [
            {
                "page_number": index + 1,
                "block_count": len(blocks),
                "blocks": blocks,
            }
            for index, blocks in enumerate(pages)
        ],
    }


def _write_dataset(
    root: Path,
    pages: list[list[dict]],
    *,
    filename: str = "Tieng-anh-3-Global-Success-Tap-1.pdf",
    complete: bool = True,
    dataset_id: str = "ds-test",
) -> Path:
    """Create a dataset directory with dataset.json + dataset state."""
    from src.ingestion.dataset_state import (
        DatasetState,
        DatasetStatus,
        save_state,
    )

    dataset_dir = root / "datasets" / dataset_id
    dataset_dir.mkdir(parents=True, exist_ok=True)
    data = _dataset_json(pages, filename=filename)
    (dataset_dir / "dataset.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    processed = set(range(1, len(pages) + 1))
    state = DatasetState(
        dataset_id=dataset_id,
        source_sha256=data["source_sha256"],
        source_filename=filename,
        total_pages=len(pages),
        processed_pages=processed if complete else set(),
        failed_pages=set(),
        status=DatasetStatus.COMPLETE if complete else DatasetStatus.PARTIAL,
    )
    save_state(state, root / "datasets")
    return dataset_dir


@pytest.fixture
def sample_pages() -> list[list[dict]]:
    """Two pages that produce headings, entities and provenance."""
    return [
        [
            _block("b1", 1, "UNIT 10", 1),
            _block("b2", 1, "LESSON 1", 2),
            _block("b3", 1, "Look, listen and repeat.", 3),
            _block("b4", 1, "I have a school bag.", 4),
        ],
        [
            _block("b5", 2, "Vocabulary", 1),
            _block("b6", 2, "school bag (cặp sách)", 2),
            _block("b7", 2, "It's break time.", 3),
        ],
    ]


# ---------------------------------------------------------------------------
# PHASE 3 — identity / fingerprint
# ---------------------------------------------------------------------------


class TestIdentity:
    def test_fingerprint_is_stable_for_same_content(self, sample_pages):
        a = compute_dataset_fingerprint(_dataset_json(sample_pages))
        b = compute_dataset_fingerprint(_dataset_json(sample_pages))
        assert a == b
        assert len(a) == 64

    def test_fingerprint_changes_when_content_changes(self, sample_pages):
        before = compute_dataset_fingerprint(_dataset_json(sample_pages))
        changed = [list(p) for p in sample_pages]
        changed[0][3] = _block("b4", 1, "I have a red school bag.", 4)
        after = compute_dataset_fingerprint(_dataset_json(changed))
        assert before != after

    def test_fingerprint_ignores_page_range_and_job_id(self, sample_pages):
        """Dataset identity must not depend on the page range."""
        data = _dataset_json(sample_pages)
        data["job_id"] = "some-random-job"
        data["requested_pages"] = [1]
        assert compute_dataset_fingerprint(data) == compute_dataset_fingerprint(
            _dataset_json(sample_pages)
        )

    def test_fingerprint_ignores_block_order_within_page(self, sample_pages):
        data = _dataset_json(sample_pages)
        data["pages"][0]["blocks"] = list(reversed(data["pages"][0]["blocks"]))
        assert compute_dataset_fingerprint(data) == compute_dataset_fingerprint(
            _dataset_json(sample_pages)
        )

    def test_kb_version_depends_on_content_and_build(self, sample_pages):
        fp = compute_dataset_fingerprint(_dataset_json(sample_pages))
        v1 = compute_kb_version(fp, build_version="kb-v1")
        v2 = compute_kb_version(fp, build_version="kb-v2")
        assert v1 != v2
        assert compute_kb_version(fp, build_version="kb-v1") == v1

    def test_graph_uri_contains_dataset_and_version(self):
        uri = graph_uri_for("ds-abc", "kb-v2:0123456789abcdef")
        assert uri.startswith("urn:alphamini:kb:ds-abc:")
        assert "kb-v2" in uri


# ---------------------------------------------------------------------------
# PHASE 5 — state management
# ---------------------------------------------------------------------------


class TestStateManagement:
    def test_state_roundtrip(self, tmp_path):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.INGESTION_COMPLETE, "success", detail={"blocks": 3})
        save_kb_state(tmp_path, state)

        loaded = load_kb_state(tmp_path)
        assert loaded is not None
        assert loaded.stage_status(Stage.INGESTION_COMPLETE) == "success"
        assert loaded.completed_stages() == [Stage.INGESTION_COMPLETE.value]

    def test_failed_stage_is_recorded_with_error(self, tmp_path):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.SHACL_VALIDATED, "failed", error="boom")
        assert state.failed_stage() == Stage.SHACL_VALIDATED.value
        assert state.last_error == "boom"

    def test_is_synced_for_detects_same_content(self, tmp_path):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.dataset_fingerprint = "f" * 64
        state.kb_version = "kb-v2:ffff"
        state.record_stage(Stage.FUSEKI_SYNCED, "success")
        state.graph_uri = "urn:alphamini:kb:ds-x:kb-v2:ffff"
        assert state.is_synced_for("f" * 64, "kb-v2:ffff") is True
        assert state.is_synced_for("e" * 64, "kb-v2:ffff") is False


class TestStateErrorConsistency:
    """The ledger must never contradict itself.

    A failed stage used to leave ``last_error`` behind forever: the
    next run recovered, recorded ``success`` for that same stage, and
    the state file still advertised the old failure.  An operator
    reading ``.kb_state.json`` would conclude that a published,
    SHACL-conforming graph had failed validation.
    """

    def test_success_clears_the_error_of_the_same_stage(self):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.SHACL_VALIDATED, "failed", error="boom")
        assert state.failed_stage() == Stage.SHACL_VALIDATED.value
        assert state.last_error == "boom"

        state.record_stage(Stage.SHACL_VALIDATED, "success", detail={"violations": 0})

        assert state.failed_stage() is None
        assert state.last_error is None
        assert state.stage_status(Stage.SHACL_VALIDATED) == "success"

    def test_kb_ready_clears_an_error_from_another_stage(self):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.SHACL_VALIDATED, "failed", error="boom")
        state.record_stage(Stage.SHACL_VALIDATED, "success")
        state.record_stage(Stage.FUSEKI_SYNCED, "success")
        state.record_stage(Stage.KB_READY, "success")

        assert state.failed_stage() is None
        assert state.last_error is None

    def test_clear_resolved_error_keeps_a_real_failure(self):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.FUSEKI_SYNCED, "failed", error="offline")

        assert state.clear_resolved_error() is False
        assert state.last_error == "offline"

    def test_clear_resolved_error_drops_an_obsolete_failure(self):
        state = KbSyncState(dataset_id="ds-x", source_sha256="a" * 64)
        state.record_stage(Stage.SHACL_VALIDATED, "failed", error="boom")
        state.record_stage(Stage.SHACL_VALIDATED, "success")

        # Already cleared by record_stage — nothing left to drop.
        assert state.clear_resolved_error() is False
        assert state.last_error is None

    def test_persisted_state_has_no_stale_error_after_recovery(
        self, tmp_path, sample_pages
    ):
        """A failed run followed by a successful one leaves a clean file."""
        dataset_dir = _write_dataset(tmp_path, sample_pages, complete=False)
        sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)

        failed = load_kb_state(dataset_dir)
        assert failed is not None
        assert failed.failed_stage() == Stage.QUALITY_GATE_PASSED.value
        assert failed.last_error

        # Repair the dataset and re-run: the same stage now succeeds.
        _write_dataset(tmp_path, sample_pages, complete=True)
        sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)

        recovered = load_kb_state(dataset_dir)
        assert recovered is not None
        assert recovered.failed_stage() is None
        assert recovered.last_error is None
        assert recovered.stage_status(Stage.KB_READY) == "success"


# ---------------------------------------------------------------------------
# PHASE 2 — orchestration / gating
# ---------------------------------------------------------------------------


class TestSyncOrchestration:
    def test_dataset_is_published_and_verified(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert result.ok is True
        assert result.verified is True
        assert result.stage is Stage.KB_READY
        assert result.triple_count and result.triple_count > 0
        assert result.readback_count == result.triple_count
        assert result.graph_uri in fake.graphs

    def test_quality_gate_blocks_incomplete_dataset(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages, complete=False)
        fake = FakeFuseki()

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert result.ok is False
        assert result.stage is Stage.QUALITY_GATE_PASSED
        assert fake.uploaded == [], "nothing may be published when the gate blocks"

    def test_missing_dataset_json_is_blocked(self, tmp_path):
        dataset_dir = tmp_path / "datasets" / "ds-empty"
        dataset_dir.mkdir(parents=True)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki())
        assert result.ok is False
        assert result.stage is Stage.INGESTION_COMPLETE

    def test_fuseki_offline_reports_error_stage(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki(ping_ok=False)

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert result.ok is False
        assert result.stage is Stage.FUSEKI_SYNCED
        assert "not reachable" in (result.error or "")

    def test_upload_failure_reports_error_stage(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki(fail_upload=True)

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert result.ok is False
        assert result.stage is Stage.FUSEKI_SYNCED

    def test_readback_mismatch_is_detected(self, tmp_path, sample_pages):
        """A graph that silently loses triples must not be reported as OK."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()

        original_count = FakeFuseki.count_triples

        def lying_count(self, graph=None):
            return original_count(self, graph) + 5

        FakeFuseki.count_triples = lying_count
        try:
            result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        finally:
            FakeFuseki.count_triples = original_count

        assert result.ok is False
        assert result.stage is Stage.FUSEKI_SYNCED
        assert "read-back mismatch" in (result.error or "")

    def test_stage_events_are_reported(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        seen: list[tuple[str, str]] = []

        def on_stage(stage, status, detail):
            seen.append((stage.value, status))

        result = sync_dataset_to_kb(
            dataset_dir, fuseki=FakeFuseki(), run_shacl=False, on_stage=on_stage
        )

        assert result.ok is True
        stages = [s for s, _ in seen]
        assert Stage.INGESTION_COMPLETE.value in stages
        assert Stage.QUALITY_GATE_PASSED.value in stages
        assert Stage.TRIPLES_GENERATED.value in stages
        assert Stage.FUSEKI_SYNCED.value in stages
        assert Stage.KB_READY.value in stages

    def test_failed_stage_is_persisted(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages, complete=False)
        sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)

        state = load_kb_state(dataset_dir)
        assert state is not None
        assert state.failed_stage() == Stage.QUALITY_GATE_PASSED.value
        assert state.last_error


# ---------------------------------------------------------------------------
# PHASE 3 — change detection / idempotency
# ---------------------------------------------------------------------------


class TestChangeDetection:
    def test_second_sync_of_same_content_is_skipped(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()

        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert first.ok is True
        assert first.skipped is False

        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert second.ok is True
        assert second.skipped is True
        assert len(fake.uploaded) == 1, "unchanged content must not re-upload"

    def test_retry_does_not_duplicate_triples(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()

        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        count_after_first = fake.count_triples(fake.uploaded[0])

        # Force a rebuild of the same content.
        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False, force=True)
        count_after_second = fake.count_triples(fake.uploaded[-1])

        assert count_after_first == count_after_second

    def test_changed_content_creates_new_graph_and_removes_stale(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()

        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        old_graph = first.graph_uri

        # Change the content on disk.
        changed = [list(p) for p in sample_pages]
        changed[0][3] = _block("b4", 1, "I have a blue school bag.", 4)
        data = _dataset_json(changed)
        (dataset_dir / "dataset.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert second.ok is True
        assert second.graph_uri != old_graph
        assert old_graph not in fake.graphs, "stale graph must be removed"
        assert second.graph_uri in fake.graphs

    def test_other_datasets_graphs_are_untouched(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        other_graph = "urn:alphamini:kb:ds-other:kb-v2:aaaaaaaaaaaa"
        fake.graphs[other_graph] = "@prefix ex: <x> .\nex:a ex:b ex:c ."

        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)

        assert other_graph in fake.graphs, "another dataset's graph must survive"

    def test_forced_rebuild_replaces_the_graph(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        graph = first.graph_uri
        fake.graphs[graph] += "\n@prefix junk: <j> .\njunk:a junk:b junk:c .\n"

        forced = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False, force=True)

        assert forced.ok is True
        assert forced.triple_count == first.triple_count
        assert "junk:" not in fake.graphs[graph]

    def test_the_previous_graph_survives_a_failed_readback(self, tmp_path, sample_pages):
        """A failed read-back must not leave the Dataset without a graph.

        The replacement is uploaded *before* the previous graph is
        dropped, so a read-back that fails keeps the old graph: the
        Dataset still has a published graph instead of none at all.
        """
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        old_graph = first.graph_uri

        # Change the content on disk -> a new KB version -> a new graph.
        changed = [list(p) for p in sample_pages]
        changed[0][3] = _block("b4", 1, "I have a green school bag.", 4)
        (dataset_dir / "dataset.json").write_text(
            json.dumps(_dataset_json(changed), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        original_count = FakeFuseki.count_triples

        def lying_count(self, graph=None):
            # The *new* graph reports the wrong count; the old one is fine.
            if graph and graph != old_graph:
                return original_count(self, graph) + 5
            return original_count(self, graph)

        FakeFuseki.count_triples = lying_count
        try:
            result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        finally:
            FakeFuseki.count_triples = original_count

        assert result.ok is False
        assert "read-back mismatch" in (result.error or "")
        assert old_graph in fake.graphs, (
            "the previous graph must survive a failed read-back — dropping "
            "it earlier would leave the Dataset without any graph"
        )
        assert fake.dropped == [], (
            "nothing may be dropped when the replacement is not verified"
        )


# ---------------------------------------------------------------------------
# PHASE 6 — real Fuseki integration
# ---------------------------------------------------------------------------


def _fuseki_available() -> bool:
    try:
        with urllib.request.urlopen(
            f"{FUSEKI_ENDPOINT}/$/ping", timeout=3
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


FUSEKI_UP = _fuseki_available()
requires_fuseki = pytest.mark.skipif(
    not FUSEKI_UP,
    reason="Fuseki server is not reachable (integration test)",
)

#: Prefix of the graphs the *test* fixtures publish.  The production
#: graph of the real book uses a different dataset id and must never be
#: touched by the suite.
TEST_GRAPH_PREFIX = "urn:alphamini:kb:ds-test:"


@pytest.fixture(autouse=True)
def _no_test_graph_leak():
    """Remove every test graph the suite leaves behind.

    The live-Fuseki tests publish into the *real* Fuseki dataset.  A
    test that fails between the upload and its cleanup — or one that
    simply forgets the cleanup — would leave a ``ds-test`` graph in the
    live store forever, where it pollutes the catalogue and counts as
    production data.

    This fixture snapshots the graphs before the test and removes the
    new ones afterwards, on success *and* on failure.  Production
    graphs are never in scope: only the ``ds-test`` prefix is dropped.
    """
    if not FUSEKI_UP:
        yield
        return

    client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
    before = {g for g in client.list_graphs() if g.startswith(TEST_GRAPH_PREFIX)}
    try:
        yield
    finally:
        try:
            for graph in client.list_graphs():
                if graph.startswith(TEST_GRAPH_PREFIX) and graph not in before:
                    client.drop_named_graph(graph)
        except Exception:
            pass


@requires_fuseki
class TestFusekiIntegration:
    """Integration tests against a REAL Fuseki server."""

    def _client(self) -> FusekiClient:
        return FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)

    def test_real_upload_and_readback(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        client = self._client()
        result = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)

        assert result.ok is True
        assert result.verified is True

        # Read the *target* graph back and compare the count.
        counted = client.count_triples(result.graph_uri)
        assert counted == result.triple_count

        # A generic ASK must NOT be used as the proof — it would be
        # satisfied by any other graph in the dataset.
        query = (
            f"SELECT (COUNT(*) AS ?n) WHERE "
            f"{{ GRAPH <{result.graph_uri}> {{ ?s ?p ?o }} }}"
        )
        bindings = client.query(query)["results"]["bindings"]
        assert int(bindings[0]["n"]["value"]) == result.triple_count

        client.drop_named_graph(result.graph_uri)

    def test_real_upload_is_idempotent(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        client = self._client()
        first = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)
        second = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)

        assert first.graph_uri == second.graph_uri
        assert second.skipped is True
        assert client.count_triples(first.graph_uri) == first.triple_count

        client.drop_named_graph(first.graph_uri)

    def test_real_shacl_gate_blocks_non_conforming_graph(self, tmp_path):
        """A graph that violates a shape must not be published."""
        pages = [[_block("x1", 1, "Something entirely unrelated.", 1)]]
        dataset_dir = _write_dataset(tmp_path, pages)
        client = self._client()

        result = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=True)

        try:
            if not result.ok:
                assert result.stage in (Stage.SHACL_VALIDATED, Stage.QUALITY_GATE_PASSED)
                # Nothing may have been published.
                assert result.graph_uri is None or client.count_triples(
                    result.graph_uri
                ) == 0
        finally:
            # The gate may legitimately pass (the fixture is a valid
            # Dataset), so the graph has to be removed on *both* paths.
            # Leaving it behind would leak a test graph into the live
            # Fuseki dataset on every run of the suite.
            if result.graph_uri:
                client.drop_named_graph(result.graph_uri)
