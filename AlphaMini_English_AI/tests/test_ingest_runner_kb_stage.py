"""Tests for the KB stage of the web ingest runner.

The web orchestrator is the entry point that users actually trigger
(upload → dataset → KB → Fuseki).  These tests pin the contract of
that stage:

* a KB failure marks the job ``FAILED`` and names the failing stage;
* ``fuseki_graph_uri`` is written only after the read-back passed;
* a Fuseki outage produces a KB error, never a silent success.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.web import ingest_runner
from src.web import db as webdb


class _FakeClient:
    """Minimal Fuseki double."""

    def __init__(self, *, reachable: bool = True, fail_upload: bool = False):
        self.reachable = reachable
        self.fail_upload = fail_upload
        self.uploaded: list[tuple[str, str]] = []

    def ping(self) -> bool:
        return self.reachable

    def upload_turtle(self, turtle: str, graph: str | None = None) -> int:
        if self.fail_upload:
            raise RuntimeError("simulated upload failure")
        self.uploaded.append((graph or "", turtle))
        return 200

    def drop_named_graph(self, graph_uri: str) -> int:
        return 200

    def list_graphs(self) -> list[str]:
        return [g for g, _ in self.uploaded]

    def count_triples(self, graph: str | None = None) -> int:
        # Count real triples (the client counts triples, not lines).
        from rdflib import Graph as RdfGraph

        for g, turtle in self.uploaded:
            if g == graph:
                parsed = RdfGraph()
                parsed.parse(data=turtle, format="turtle")
                return len(parsed)
        return 0

    def query(self, sparql: str) -> dict:
        return {"results": {"bindings": []}}


@pytest.fixture
def dataset_dir(tmp_path: Path) -> Path:
    """A dataset that passes the KB quality gate."""
    root = tmp_path / "datasets"
    ds = root / "ds-test"
    ds.mkdir(parents=True)
    blocks = [
        {
            "block_id": f"b{i}",
            "block_type": "TextBlock",
            "normalized_text": f"Sentence number {i} about school things.",
            "raw_text": f"Sentence number {i} about school things.",
            "page_number": 1,
            "layout": {"bbox": [10, 10 + i * 40, 200, 40 + i * 40], "reading_order": i},
            "document_id": "a" * 64,
        }
        for i in range(1, 4)
    ]
    (ds / "dataset.json").write_text(
        json.dumps(
            {
                "dataset_id": "ds-test",
                "source_sha256": "a" * 64,
                "source_filename": "Tieng-anh-3-Global-Success-Tap-1.pdf",
                "version": "2.0",
                "pages": [
                    {"page_number": 1, "block_count": 3, "blocks": blocks}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ds / ".dataset_state.json").write_text(
        json.dumps(
            {
                "dataset_id": "ds-test",
                "source_sha256": "a" * 64,
                "source_filename": "book.pdf",
                "total_pages": 1,
                "processed_pages": [1],
                "failed_pages": [],
                "status": "COMPLETE",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return ds


class TestKbStageContract:
    def test_fuseki_offline_fails_the_job(
        self, dataset_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Fuseki unreachable → the job must fail, not report success."""
        import src.kb.sync_service as sync_service

        monkeypatch.setattr(
            sync_service, "FusekiClient", lambda *a, **k: _FakeClient(reachable=False)
        )

        recorded: dict = {}

        def _update_job(job_id, **kw):
            recorded.update(kw)

        def _append_job_event(job_id, event):
            recorded.setdefault("events", []).append(event)

        monkeypatch.setattr(webdb, "update_job", _update_job)
        monkeypatch.setattr(webdb, "append_job_event", _append_job_event)
        monkeypatch.setattr(ingest_runner, "_original_filename_for_job", lambda j: None)

        with pytest.raises(RuntimeError) as exc:
            ingest_runner._run_kb_pipeline("job1", dataset_dir, "aaaa")

        assert "FUSEKI_SYNCED" in str(exc.value)
        # The job must NOT be marked SUCCESS nor given a graph URI.
        assert recorded.get("status") != "SUCCESS"
        assert not recorded.get("fuseki_graph_uri")

    def test_upload_failure_reports_the_failing_stage(
        self, dataset_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import src.kb.sync_service as sync_service

        monkeypatch.setattr(
            sync_service,
            "FusekiClient",
            lambda *a, **k: _FakeClient(fail_upload=True),
        )

        recorded: dict = {}

        def _update_job(job_id, **kw):
            recorded.update(kw)

        def _append_job_event(job_id, event):
            recorded.setdefault("events", []).append(event)

        monkeypatch.setattr(webdb, "update_job", _update_job)
        monkeypatch.setattr(webdb, "append_job_event", _append_job_event)

        with pytest.raises(RuntimeError) as exc:
            ingest_runner._run_kb_pipeline("job2", dataset_dir, "aaaa")

        assert "FUSEKI_SYNCED" in str(exc.value)
        assert recorded.get("status") != "SUCCESS"
        assert not recorded.get("fuseki_graph_uri")

    def test_graph_uri_is_only_written_after_verification(
        self, dataset_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import src.kb.sync_service as sync_service

        monkeypatch.setattr(
            sync_service, "FusekiClient", lambda *a, **k: _FakeClient()
        )

        recorded: dict = {}

        def _update_job(job_id, **kw):
            recorded.update(kw)

        def _append_job_event(job_id, event):
            recorded.setdefault("events", []).append(event)

        monkeypatch.setattr(webdb, "update_job", _update_job)
        monkeypatch.setattr(webdb, "append_job_event", _append_job_event)

        ingest_runner._run_kb_pipeline("job3", dataset_dir, "aaaa")

        assert recorded.get("status") == "SUCCESS"
        assert recorded["fuseki_graph_uri"].startswith("urn:alphamini:kb:ds-test:")
        assert recorded["kb_dataset_id"] == "ds-test"
        assert recorded["kb_triple_count"] is not None
        assert recorded["kb_shacl_conforms"] is True
        assert recorded["kb_last_sync_at"]
