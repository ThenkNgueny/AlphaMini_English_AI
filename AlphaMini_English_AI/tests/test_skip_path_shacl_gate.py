"""Regression: the idempotent skip path must not launder a rejected graph.

Observed in the live ledger (``data/web/app.db``): jobs ``7728a688``
and ``dc6e51be`` were ``status='SUCCESS'`` while ``kb_shacl_conforms=0``.
Their event log shows the KB stage taking the *skip* branch
("KB_READY {'reason': 'already synced'}") — the graph was published by an
earlier run, the ledger recorded a failed SHACL verdict, and the skip
path returned ``ok=True`` without ever consulting that verdict.

Contract under test: when SHACL is enabled, a ledger that does not carry
a *conforming* verdict must not be skipped.  The run has to rebuild the
graph and re-run the gate.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.kb.sync_service import sync_dataset_to_kb
from src.kb.sync_state import (
    KbSyncState,
    Stage,
    compute_dataset_fingerprint,
    compute_kb_version,
    graph_uri_for,
    save_kb_state,
)


# ---------------------------------------------------------------------------
# Fake Fuseki
# ---------------------------------------------------------------------------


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
        """Answer the count query and the entity read-back honestly."""
        # The entity read-back also contains COUNT, so it is matched first.
        if "VALUES" in sparql and "GRAPH" in sparql:
            turtle = self.graphs.get(self._graph_of(sparql) or "", "")
            found: list[dict] = []
            if turtle:
                from rdflib import Graph as RdfGraph
                from rdflib import URIRef

                g = RdfGraph()
                g.parse(data=turtle, format="turtle")
                for uri in self._values_of(sparql):
                    subject = URIRef(uri)
                    if (subject, None, None) not in g:
                        continue
                    pages = list(
                        g.objects(
                            subject,
                            URIRef(
                                "https://alphamini.edu.vn/ontology#sourcePage"
                            ),
                        )
                    )
                    found.append(
                        {
                            "s": {"type": "uri", "value": uri},
                            "pages": {"type": "literal", "value": str(len(pages))},
                        }
                    )
            return {"results": {"bindings": found}}
        if "COUNT" in sparql:
            n = self.count_triples(self._graph_of(sparql))
            return {"results": {"bindings": [{"n": {"value": str(n)}}]}}
        return {"results": {"bindings": []}}

    @staticmethod
    def _graph_of(sparql: str) -> str | None:
        marker = "GRAPH <"
        idx = sparql.find(marker)
        if idx < 0:
            return None
        start = idx + len(marker)
        end = sparql.find(">", start)
        return sparql[start:end] if end > start else None

    @staticmethod
    def _values_of(sparql: str) -> list[str]:
        marker = "VALUES ?s {"
        idx = sparql.find(marker)
        if idx < 0:
            return []
        start = idx + len(marker)
        end = sparql.find("}", start)
        if end < 0:
            return []
        return [
            token.strip().strip("<>")
            for token in sparql[start:end].split()
            if token.strip().startswith("<")
        ]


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


def _write_dataset(root: Path, pages: list[list[dict]]) -> Path:
    from src.ingestion.dataset_state import (
        DatasetState,
        DatasetStatus,
        save_state,
    )

    dataset_dir = root / "datasets" / "ds-test"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "dataset_id": "ds-test",
        "source_sha256": "a" * 64,
        "source_filename": "Tieng-anh-3-Global-Success-Tap-1.pdf",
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
    (dataset_dir / "dataset.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    state = DatasetState(
        dataset_id="ds-test",
        source_sha256=data["source_sha256"],
        source_filename=data["source_filename"],
        total_pages=len(pages),
        processed_pages=set(range(1, len(pages) + 1)),
        failed_pages=set(),
        status=DatasetStatus.COMPLETE,
    )
    save_state(state, root / "datasets")
    return dataset_dir


@pytest.fixture
def sample_pages() -> list[list[dict]]:
    return [
        [
            _block("b1", 1, "UNIT 10", 1),
            _block("b2", 1, "LESSON 1", 2),
            _block("b3", 1, "I have a school bag.", 3),
        ],
        [
            _block("b4", 2, "Vocabulary", 1),
            _block("b5", 2, "apple (n). quả táo", 2),
        ],
    ]


def _seed_ledger(
    dataset_dir: Path,
    *,
    shacl_conforms: bool | None,
    shacl_violations: int | None = None,
) -> str:
    """Write a ledger that claims the content was already published."""
    data = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    fingerprint = compute_dataset_fingerprint(data)
    kb_version = compute_kb_version(fingerprint)
    graph_uri = graph_uri_for("ds-test", kb_version, stamp="20261024T000000Z")

    state = KbSyncState(
        dataset_id="ds-test",
        source_sha256="a" * 64,
        dataset_fingerprint=fingerprint,
        kb_version=kb_version,
        graph_uri=graph_uri,
        shacl_conforms=shacl_conforms,
        shacl_violations=shacl_violations,
    )
    if shacl_conforms is True:
        state.record_stage(Stage.SHACL_VALIDATED, "success")
    else:
        state.record_stage(
            Stage.SHACL_VALIDATED,
            "failed",
            error="SHACL does not conform (violations=3)",
        )
    state.record_stage(Stage.FUSEKI_SYNCED, "success")
    save_kb_state(dataset_dir, state)
    return graph_uri


class TestSkipPathHonoursTheShaclVerdict:
    """The idempotent skip must not launder a rejected graph."""

    def test_a_failed_shacl_verdict_forces_a_rebuild(
        self, tmp_path: Path, sample_pages
    ) -> None:
        """``conforms=False`` must never be skipped."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        graph_uri = _seed_ledger(dataset_dir, shacl_conforms=False, shacl_violations=3)

        fake = FakeFuseki()
        # The graph exists and holds *some* triples, so the old code
        # took the skip branch and returned ok=True.
        fake.graphs[graph_uri] = "@prefix ex: <urn:ex#> . ex:a ex:b ex:c ."

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=True)

        assert result.skipped is False, (
            "a graph whose recorded SHACL verdict is False must be rebuilt, "
            "not skipped"
        )
        # The rebuild re-ran the gate, so the result carries a real verdict.
        assert result.shacl_conforms is not False
        assert result.ok is True
        # The stale graph was replaced, not left in place.
        assert len(fake.uploaded) == 1
        assert fake.uploaded[0] == graph_uri

    def test_a_missing_shacl_verdict_forces_a_rebuild(
        self, tmp_path: Path, sample_pages
    ) -> None:
        """``conforms=None`` means "never validated" → rebuild."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        graph_uri = _seed_ledger(dataset_dir, shacl_conforms=None)

        fake = FakeFuseki()
        fake.graphs[graph_uri] = "@prefix ex: <urn:ex#> . ex:a ex:b ex:c ."

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=True)

        assert result.skipped is False, (
            "a graph that was never validated must be rebuilt, not skipped"
        )
        assert result.ok is True

    def test_a_conforming_verdict_still_allows_the_skip(
        self, tmp_path: Path, sample_pages
    ) -> None:
        """The fix must not break the idempotency the pipeline relies on."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        graph_uri = _seed_ledger(dataset_dir, shacl_conforms=True)

        fake = FakeFuseki()
        fake.graphs[graph_uri] = "@prefix ex: <urn:ex#> . ex:a ex:b ex:c ."

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=True)

        # The count in the ledger must match the graph, otherwise the
        # run republishes (that behaviour is covered elsewhere).
        from src.kb.sync_state import load_kb_state

        state = load_kb_state(dataset_dir)
        state.triple_count = fake.count_triples(graph_uri)
        save_kb_state(dataset_dir, state)

        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=True)

        assert result.skipped is True, (
            "a validated, unchanged graph must still be skipped"
        )
        assert result.ok is True
        assert result.shacl_conforms is True
        assert fake.uploaded == [], "the skip must not upload anything"
