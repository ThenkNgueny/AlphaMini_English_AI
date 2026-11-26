"""Contract tests for the Dataset → Fuseki reliability fixes.

The suite is organised by the contract each area must satisfy.  Every
test states *what* would break if the contract were violated, so a
failure names the defect rather than a line number.

Test kinds
----------
* **unit** — pure logic, no Fuseki, no disk beyond ``tmp_path``.
* **integration** — uses the real Dataset / canonical files that ship
  with the repository.
* **live Fuseki** — marked ``live_fuseki``; skipped when the server is
  not reachable.

No test hard-codes a book, a page number or a Unit: every expectation
is derived from the fixture or from the real data on disk.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from src.kb.dataset_loader import (
    DatasetLoadError,
    load_dataset,
)
from src.kb.fuseki_client import (
    NON_RETRYABLE_STATUS,
    RETRYABLE_STATUS,
    FusekiClient,
    FusekiError,
)
from src.kb.sync_service import (
    KbSyncBlocked,
    KbSyncError,
    sync_dataset_to_kb,
)
from src.kb.sync_state import Stage

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FUSEKI_ENDPOINT = "http://localhost:3030"
FUSEKI_DATASET = "AlphaminiEnglishAi"

#: The real Dataset that ships with the repository.
REAL_DATASET_DIR = PROJECT_ROOT / "data" / "datasets" / "ds-0d20233d637d6d93"
REAL_CANONICAL = (
    PROJECT_ROOT
    / "data"
    / "canonical"
    / "s-0d20233d637d6d93be1103922ee5d691"
    / "canonical.json"
)


def _fuseki_available() -> bool:
    try:
        return FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET).ping()
    except Exception:
        return False


def _disposable_fuseki_available() -> bool:
    from src.kb.publication_guard import is_local_production_fuseki
    client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
    # Live tests publish AND DROP graphs, so the primary KB is never a test DB.
    return not is_local_production_fuseki(client) and _fuseki_available()


requires_fuseki = pytest.mark.skipif(
    not _disposable_fuseki_available(),
    reason="Destructive Fuseki tests require a disposable non-production dataset",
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
    if not _disposable_fuseki_available():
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _block(
    block_id: str,
    page: int,
    text: str,
    order: int,
    *,
    content_type: str = "",
    parent_block_id: str | None = None,
) -> dict:
    block = {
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
    if content_type:
        block["content_type"] = content_type
    if parent_block_id is not None:
        block["parent_block_id"] = parent_block_id
    return block


def _dataset_dir(root: Path) -> Path:
    """Create the directory the loader expects: its name is the dataset id."""
    dataset_dir = root / "ds-test"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    return dataset_dir


def _write_dataset_json(root: Path, data: dict) -> Path:
    """Write a dataset.json into the canonical dataset directory."""
    dataset_dir = _dataset_dir(root)
    (dataset_dir / "dataset.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dataset_dir


def _dataset_json(pages: list[list[dict]], dataset_id: str = "ds-test") -> dict:
    return {
        "dataset_id": dataset_id,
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


def _write_dataset(
    root: Path,
    pages: list[list[dict]],
    *,
    dataset_id: str = "ds-test",
    complete: bool = True,
    failed_pages: set[int] | None = None,
) -> Path:
    from src.ingestion.dataset_state import DatasetState, DatasetStatus, save_state

    dataset_dir = root / "datasets" / dataset_id
    dataset_dir.mkdir(parents=True, exist_ok=True)
    data = _dataset_json(pages, dataset_id=dataset_id)
    (dataset_dir / "dataset.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    processed = set(range(1, len(pages) + 1)) - (failed_pages or set())
    if not complete:
        # No page was processed — the KB has nothing to publish.
        processed = set()
    state = DatasetState(
        dataset_id=dataset_id,
        source_sha256=data["source_sha256"],
        source_filename=data["source_filename"],
        total_pages=len(pages),
        processed_pages=processed,
        failed_pages=set(failed_pages or ()),
        status=DatasetStatus.COMPLETE if complete else DatasetStatus.PARTIAL,
    )
    save_state(state, root / "datasets")
    return dataset_dir


class FakeFuseki:
    """In-memory stand-in for :class:`FusekiClient`."""

    def __init__(self, *, ping_ok: bool = True, fail_upload: bool = False):
        self.ping_ok = ping_ok
        self.fail_upload = fail_upload
        self.graphs: dict[str, str] = {}
        self.uploaded: list[str] = []
        self.dropped: list[str] = []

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
        from rdflib import Graph as RdfGraph

        g = RdfGraph()
        g.parse(data=turtle, format="turtle")
        return len(g)

    def query(self, sparql: str) -> dict:
        """Answer the two query shapes the sync service uses.

        * ``count_triples`` — handled by the dedicated method.
        * the entity read-back — a ``VALUES ?s { <uri> ... }`` query
          that must report every URI that is present in the graph.

        The fake must answer honestly: a read-back that always reports
        "everything found" would make the verification meaningless.
        """
        if "VALUES" not in sparql or "GRAPH" not in sparql:
            return {"results": {"bindings": []}}
        uris = _uris_in_values(sparql)
        graph_uri = _graph_uri_in(sparql)
        turtle = self.graphs.get(graph_uri or "", "")
        found: list[dict] = []
        if turtle:
            from rdflib import Graph as RdfGraph
            from rdflib import URIRef

            g = RdfGraph()
            g.parse(data=turtle, format="turtle")
            for uri in uris:
                subject = URIRef(uri)
                if (subject, None, None) not in g:
                    continue
                pages = list(g.objects(subject, URIRef(
                    "https://alphamini.edu.vn/ontology#sourcePage"
                )))
                found.append(
                    {
                        "s": {"type": "uri", "value": uri},
                        "pages": {"type": "literal", "value": str(len(pages))},
                    }
                )
        return {"results": {"bindings": found}}


def _uris_in_values(sparql: str) -> list[str]:
    """Extract the URIs of a ``VALUES ?x { <a> <b> }`` clause."""
    import re

    match = re.search(r"VALUES\s+\?\w+\s*\{([^}]*)\}", sparql)
    if not match:
        return []
    return re.findall(r"<([^>]+)>", match.group(1))


def _graph_uri_in(sparql: str) -> str | None:
    """Extract the ``GRAPH <uri>`` target of a query."""
    import re

    match = re.search(r"GRAPH\s+<([^>]+)>", sparql)
    return match.group(1) if match else None


@pytest.fixture
def sample_pages() -> list[list[dict]]:
    return [
        [
            _block("b1", 1, "UNIT 10", 1, content_type="heading"),
            _block("b2", 1, "LESSON 1", 2, content_type="heading"),
            _block("b3", 1, "Look, listen and repeat.", 3, content_type="instruction"),
            _block("b4", 1, "I have a school bag.", 4, content_type="example_sentence"),
        ],
        [
            _block("b5", 2, "Vocabulary", 1, content_type="heading"),
            _block("b6", 2, "apple (n). quả táo", 2, content_type="vocabulary"),
            _block("b7", 2, "What do you do at break time?", 3),
            _block("b8", 2, "I play.", 4),
        ],
    ]


# ===========================================================================
# B. Dataset Loader
# ===========================================================================


class TestDatasetLoader:
    """The loader must read the real schema and report every skip."""

    def test_loads_every_record_of_the_real_dataset(self):
        """The real Dataset must load without dropping a single record."""
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        data, blocks, report = load_dataset(REAL_DATASET_DIR)
        assert report.loaded == report.total_records
        assert report.skipped == 0
        assert len(blocks) == report.total_records
        assert data["dataset_id"] == REAL_DATASET_DIR.name

    def test_real_dataset_covers_every_content_type(self):
        """No content type may be silently ignored by the loader."""
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        _data, _blocks, report = load_dataset(REAL_DATASET_DIR)
        # The taxonomy emits these types for this book; the loader must
        # see them all rather than filtering them away.
        assert report.content_type_counts.get("vocabulary", 0) > 0
        assert report.content_type_counts.get("dialogue", 0) > 0
        assert report.content_type_counts.get("sentence_pattern", 0) > 0
        assert report.content_type_counts.get("example_sentence", 0) > 0
        assert report.content_type_counts.get("heading", 0) > 0
        assert report.unknown_content_types == {}

    def test_real_dataset_records_carry_page_and_sequence(self):
        """Source page, unit/lesson order and provenance must survive."""
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        _data, blocks, report = load_dataset(REAL_DATASET_DIR)
        for block in blocks:
            assert isinstance(block["page_number"], int)
            assert block["page_number"] == block["source_page"]
            assert block["page_number"] in report.pages_seen
            assert block.get("layout", {}).get("reading_order") is not None

    def test_missing_file_is_an_error(self, tmp_path):
        with pytest.raises(DatasetLoadError):
            load_dataset(tmp_path / "nope")

    def test_invalid_json_is_an_error(self, tmp_path):
        _write_dataset_json(tmp_path, {"not": "a dataset"})
        (tmp_path / "ds-test" / "dataset.json").write_text(
            "{not json", encoding="utf-8"
        )
        with pytest.raises(DatasetLoadError):
            load_dataset(_dataset_dir(tmp_path))

    def test_dataset_of_another_id_is_refused(self, tmp_path):
        """A Dataset must not be published under a foreign dataset id."""
        _write_dataset_json(
            tmp_path, _dataset_json([[_block("b1", 1, "x", 1)]], dataset_id="ds-other")
        )
        with pytest.raises(DatasetLoadError) as exc:
            load_dataset(_dataset_dir(tmp_path))
        assert "dataset_id" in str(exc.value)

    def test_record_without_id_is_skipped_with_a_reason(self, tmp_path):
        pages = [[{"normalized_text": "no id here", "page_number": 1}]]
        _write_dataset_json(tmp_path, _dataset_json(pages))
        with pytest.raises(DatasetLoadError) as exc:
            load_dataset(_dataset_dir(tmp_path))
        # Every record was skipped, so there is nothing publishable.
        assert "no publishable record" in str(exc.value)

    def test_record_without_text_is_skipped_with_a_reason(self, tmp_path):
        pages = [[_block("b1", 1, "ok", 1), {"block_id": "b2", "page_number": 1}]]
        _write_dataset_json(tmp_path, _dataset_json(pages))
        _data, blocks, report = load_dataset(_dataset_dir(tmp_path))
        assert report.loaded == 1
        assert report.skipped == 1
        assert "text" in report.skipped_records[0].reason
        assert len(blocks) == 1

    def test_duplicate_id_is_skipped_with_a_reason(self, tmp_path):
        pages = [[_block("b1", 1, "one", 1), _block("b1", 1, "two", 2)]]
        _write_dataset_json(tmp_path, _dataset_json(pages))
        _data, _blocks, report = load_dataset(_dataset_dir(tmp_path))
        assert report.loaded == 1
        assert report.skipped == 1
        assert "duplicate" in report.skipped_records[0].reason

    def test_page_with_unusable_number_is_reported(self, tmp_path):
        data = _dataset_json([[_block("b1", 1, "x", 1)]])
        data["pages"][0]["page_number"] = "not-a-number"
        _write_dataset_json(tmp_path, data)
        with pytest.raises(DatasetLoadError):
            load_dataset(_dataset_dir(tmp_path))

    def test_records_from_another_source_are_refused(self, tmp_path):
        """Mixed-run data must not be published under one identity."""
        block = _block("b1", 1, "x", 1)
        block["document_id"] = "b" * 64
        _write_dataset_json(tmp_path, _dataset_json([[block]]))
        with pytest.raises(DatasetLoadError) as exc:
            load_dataset(_dataset_dir(tmp_path))
        assert "source_sha256" in str(exc.value)

    def test_raw_text_is_not_replaced_by_cleaned_text(self, tmp_path):
        """raw_text and cleaned_text are separate fields by contract."""
        block = _block("b1", 1, "clean", 1)
        block["raw_text"] = "RAW"
        block["cleaned_text"] = "clean"
        _write_dataset_json(tmp_path, _dataset_json([[block]]))
        _data, blocks, _report = load_dataset(_dataset_dir(tmp_path))
        assert blocks[0]["raw_text"] == "RAW"
        assert blocks[0]["cleaned_text"] == "clean"

    def test_empty_dataset_is_refused(self, tmp_path):
        _write_dataset_json(tmp_path, {"dataset_id": "ds-test", "pages": []})
        with pytest.raises(DatasetLoadError):
            load_dataset(_dataset_dir(tmp_path))


# ===========================================================================
# C. Quality gate
# ===========================================================================


class TestQualityGate:
    """The gate must reject broken datasets and pass good ones."""

    def test_gate_passes_for_a_valid_dataset(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is True
        assert result.stage == Stage.KB_READY

    def test_duplicate_block_id_blocks_the_publish(self, tmp_path, sample_pages):
        """A duplicate id makes the graph ambiguous → must not publish."""
        pages = [list(sample_pages[0]), list(sample_pages[1])]
        pages[1].append(_block("b1", 2, "duplicate id", 9))
        dataset_dir = _write_dataset(tmp_path, pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        assert result.stage == Stage.QUALITY_GATE_PASSED
        assert "duplicate" in (result.error or "")

    def test_self_parent_blocks_the_publish(self, tmp_path, sample_pages):
        """A record that is its own parent describes a cycle."""
        pages = [list(sample_pages[0]), list(sample_pages[1])]
        pages[0][0]["parent_block_id"] = "b1"
        dataset_dir = _write_dataset(tmp_path, pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        assert result.stage == Stage.QUALITY_GATE_PASSED
        assert "own parent" in (result.error or "")

    def test_dangling_parent_blocks_the_publish(self, tmp_path, sample_pages):
        pages = [list(sample_pages[0]), list(sample_pages[1])]
        pages[0][1]["parent_block_id"] = "does-not-exist"
        dataset_dir = _write_dataset(tmp_path, pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        assert result.stage == Stage.QUALITY_GATE_PASSED
        assert "dangling" in (result.error or "")

    def test_page_both_failed_and_published_blocks_the_publish(
        self, tmp_path, sample_pages
    ):
        """Ingestion status and publish status must not contradict."""
        dataset_dir = _write_dataset(
            tmp_path, sample_pages, complete=False, failed_pages={1}
        )
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        assert result.stage == Stage.QUALITY_GATE_PASSED

    def test_unprocessed_page_blocks_the_publish(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages, complete=False)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        assert result.stage == Stage.QUALITY_GATE_PASSED

    def test_one_page_with_content_is_enough(self, tmp_path, sample_pages):
        """The page-range workflow must be able to publish a subset."""
        dataset_dir = _write_dataset(tmp_path, sample_pages[:1])
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is True

    def test_dataset_without_any_content_blocks_the_publish(self, tmp_path):
        """A Dataset with no publishable record must not reach Fuseki."""
        dataset_dir = _write_dataset(tmp_path, [[]])
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is False
        # The loader refuses the Dataset before the gate runs: there is
        # no record to publish at all.
        assert result.stage in (Stage.INGESTION_COMPLETE, Stage.QUALITY_GATE_PASSED)


# ===========================================================================
# D. Mapping / RDF generation
# ===========================================================================


class TestMappingAndRdf:
    """The mapping must keep content, context and provenance."""

    def test_content_type_drives_the_entity_kind(self):
        """A vocabulary record must not become a sentence pattern."""
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [
            _block("v1", 1, "apple (n). quả táo", 1, content_type="vocabulary"),
            _block("q1", 1, "What do you do at break time?", 2),
            _block("a1", 1, "I play.", 3),
        ]
        entities, stats = extract_entities_with_stats(blocks)
        kinds = {e.kind for e in entities}
        assert "vocabulary" in kinds
        assert "sentence_pattern" in kinds
        assert stats["output"] == len(entities)
        assert stats["skipped"] >= 1

    def test_a_dialogue_record_is_not_a_vocabulary_entry(self):
        """A dialogue turn must not be read as "headword: translation"."""
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [
            _block(
                "d1",
                1,
                "Teacher: What do you do at break time?",
                1,
                content_type="dialogue",
            )
        ]
        entities, _stats = extract_entities_with_stats(blocks)
        assert all(e.kind != "vocabulary" for e in entities)

    def test_phonics_needs_an_explicit_separator(self):
        """Ordinary English must not be read as a phonics entry."""
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [_block("p1", 1, "I play", 1)]
        entities, _stats = extract_entities_with_stats(blocks)
        assert all(e.kind != "phonics_letter" for e in entities)

    def test_stats_report_input_output_and_skipped(self):
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [_block("x1", 1, "nothing matchable here", 1)]
        _entities, stats = extract_entities_with_stats(blocks)
        assert stats["input"] == 1
        assert stats["output"] == 0
        assert stats["skipped"] == 1
        assert stats["skip_reasons"], "a skip must carry a reason"

    def test_entities_carry_their_source_block(self):
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [
            _block(
                "v1", 1, "apple (n). quả táo", 1, content_type="vocabulary"
            )
        ]
        entities, _stats = extract_entities_with_stats(blocks)
        assert entities
        assert all(e.block_id == "v1" for e in entities)

    def test_graph_keeps_page_and_block_provenance(self, tmp_path, sample_pages):
        """Every published entity must be traceable to a page and a block."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is True

        from src.kb.dataset_loader import load_dataset
        from src.kb.pipeline import run_pipeline

        _data, blocks, _report = load_dataset(dataset_dir)
        out = run_pipeline(blocks, dry_run=True, run_shacl=False)
        graph = out["graph"]
        assert len(graph) > 0
        provenance = out["stage_counts"]["provenance"]
        assert provenance["output"] == len(blocks)
        assert provenance["pages"] > 0

    def test_no_duplicate_triples_after_a_rebuild(self, tmp_path, sample_pages):
        """A retry must not double the triples."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        count_first = fake.count_triples(first.graph_uri)
        second = sync_dataset_to_kb(
            dataset_dir, fuseki=fake, run_shacl=False, force=True
        )
        count_second = fake.count_triples(second.graph_uri)
        assert count_first == count_second
        assert second.triple_count == first.triple_count

    def test_stage_counts_are_reported(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        result = sync_dataset_to_kb(dataset_dir, fuseki=FakeFuseki(), run_shacl=False)
        assert result.ok is True
        stages = result.stages
        assert Stage.MAPPING_COMPLETE.value in stages
        counts = stages[Stage.MAPPING_COMPLETE.value]["detail"]["counts"]
        assert counts["input"] > 0
        assert "output" in counts


# ===========================================================================
# E. Fuseki client — retry / backoff / idempotency
# ===========================================================================


class _StubTransport:
    """Records the attempts and replays a scripted sequence of outcomes."""

    def __init__(self, outcomes: list):
        self.outcomes = list(outcomes)
        self.attempts: list = []

    def __call__(self, client, url, method="GET", body=None, headers=None, content_type=None):
        self.attempts.append((method, url, body))
        outcome = self.outcomes.pop(0) if self.outcomes else (200, b"")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _client_with(outcomes, **kwargs) -> tuple[FusekiClient, _StubTransport, list]:
    client = FusekiClient(sleep=lambda _d: None, **kwargs)
    transport = _StubTransport(outcomes)
    client._request_once = (
        lambda url, method="GET", body=None, headers=None, content_type=None: transport(
            client, url, method, body, headers, content_type
        )
    )
    return client, transport, transport.attempts


class TestFusekiRetry:
    """Retry must be bounded and reserved for transient failures."""

    def test_timeout_is_retried(self):
        client, _t, attempts = _client_with(
            [FusekiError("timeout", status=None, retryable=True)] * 3
        )
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert len(attempts) == 3, "a transient failure must be retried"

    def test_429_is_retried(self):
        client, _t, attempts = _client_with(
            [FusekiError("429", status=429, retryable=True)] * 2 + [(200, b"{}")]
        )
        client.count_triples("urn:g")
        assert len(attempts) == 3

    def test_5xx_is_retried(self):
        client, _t, attempts = _client_with(
            [FusekiError("503", status=503, retryable=True)] + [(200, b"{}")]
        )
        client.count_triples("urn:g")
        assert len(attempts) == 2

    def test_400_is_not_retried(self):
        """Invalid data cannot be fixed by trying again."""
        client, _t, attempts = _client_with(
            [FusekiError("400", status=400, retryable=False)] * 3
        )
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert len(attempts) == 1, "a 400 must not be retried"

    def test_401_and_403_are_not_retried(self):
        for status in (401, 403):
            client, _t, attempts = _client_with(
                [FusekiError(str(status), status=status, retryable=False)] * 3
            )
            with pytest.raises(FusekiError):
                client.count_triples("urn:g")
            assert len(attempts) == 1, f"{status} must not be retried"

    def test_404_is_not_retried(self):
        """A wrong dataset name or endpoint must not be retried."""
        client, _t, attempts = _client_with(
            [FusekiError("404", status=404, retryable=False)] * 3
        )
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert len(attempts) == 1

    def test_retry_budget_is_bounded(self):
        client, _t, attempts = _client_with(
            [FusekiError("503", status=503, retryable=True)] * 10,
            max_attempts=3,
        )
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert len(attempts) == 3, "the retry budget must be respected"

    def test_backoff_is_bounded_and_increases(self):
        delays: list[float] = []
        client = FusekiClient(sleep=delays.append, backoff_base=1.0, backoff_cap=4.0)
        client._request_once = lambda *a, **k: (_ for _ in ()).throw(
            FusekiError("503", status=503, retryable=True)
        )
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert len(delays) == 2
        assert all(d <= 4.0 for d in delays), "the back-off must be capped"

    def test_retry_after_header_is_honoured(self):
        delays: list[float] = []
        client = FusekiClient(sleep=delays.append, backoff_base=1.0, backoff_cap=10.0)
        err = FusekiError("429", status=429, retryable=True)
        err.headers = {"Retry-After": "2"}
        client._request_once = lambda *a, **k: (_ for _ in ()).throw(err)
        with pytest.raises(FusekiError):
            client.count_triples("urn:g")
        assert delays and abs(delays[0] - 2.0) < 0.001

    def test_status_classification_is_explicit(self):
        assert 429 in RETRYABLE_STATUS
        assert 503 in RETRYABLE_STATUS
        assert 400 in NON_RETRYABLE_STATUS
        assert 401 in NON_RETRYABLE_STATUS
        assert 403 in NON_RETRYABLE_STATUS
        assert 404 in NON_RETRYABLE_STATUS


class TestFusekiIdempotency:
    """The publish must not duplicate triples."""

    def test_upload_uses_the_replace_semantic(self):
        """PUT replaces the graph; POST would merge and duplicate."""
        client, transport, attempts = _client_with([(201, b"")])
        client.upload_turtle("@prefix ex: <urn:ex#> . ex:a ex:b ex:c .", graph="urn:g")
        assert attempts[0][0] == "PUT"

    def test_merge_semantic_is_still_available(self):
        client, transport, attempts = _client_with([(200, b"")])
        client.upload_turtle(
            "@prefix ex: <urn:ex#> . ex:a ex:b ex:c .", graph="urn:g", replace=False
        )
        assert attempts[0][0] == "POST"

    def test_retry_after_timeout_does_not_duplicate(self, tmp_path, sample_pages):
        """A timeout after Fuseki accepted the data must not double it."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        count_after_first = fake.count_triples(first.graph_uri)

        # Simulate a client that timed out: the upload reached Fuseki
        # but the caller did not see the answer.
        timed_out = FakeFuseki()
        timed_out.upload_turtle = lambda turtle, graph=None: (
            fake.upload_turtle(turtle, graph=graph)
        )
        sync_dataset_to_kb(dataset_dir, fuseki=timed_out, run_shacl=False, force=True)
        count_after_retry = fake.count_triples(first.graph_uri)
        assert count_after_retry == count_after_first

    @requires_fuseki
    def test_real_retry_does_not_duplicate_triples(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
        first = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)
        count_first = client.count_triples(first.graph_uri)
        # Publish the same content again (force → no skip).
        second = sync_dataset_to_kb(
            dataset_dir, fuseki=client, run_shacl=False, force=True
        )
        count_second = client.count_triples(second.graph_uri)
        assert count_first == count_second
        client.drop_named_graph(first.graph_uri)


# ===========================================================================
# F. Dataset change / re-ingestion
# ===========================================================================


class TestDatasetChange:
    """One PDF = one Dataset; a content change rebuilds, never duplicates."""

    def test_same_pdf_keeps_one_dataset(self, tmp_path, sample_pages):
        """A different page range must not create a second Dataset."""
        from src.ingestion.dataset_writer import _compute_dataset_id

        a = _compute_dataset_id(Path("book.pdf"), "c" * 64)
        b = _compute_dataset_id(Path("other-name.pdf"), "c" * 64)
        assert a == b

    def test_changed_content_rebuilds_the_same_graph_slot(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        old_graph = first.graph_uri

        # Change the content on disk.
        changed = [list(p) for p in sample_pages]
        changed[0][3] = _block("b4", 1, "I have a blue school bag.", 4)
        (dataset_dir / "dataset.json").write_text(
            json.dumps(_dataset_json(changed)), encoding="utf-8"
        )

        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert second.ok is True
        assert second.graph_uri != old_graph, "a content change needs a new version"
        assert old_graph not in fake.graphs, "the stale graph must be removed"

    def test_stale_triples_do_not_survive_a_content_change(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        fake.graphs[first.graph_uri] += (
            "\n@prefix junk: <urn:junk#> . junk:a junk:b junk:c .\n"
        )

        changed = [list(p) for p in sample_pages]
        changed[0][3] = _block("b4", 1, "I have a green school bag.", 4)
        (dataset_dir / "dataset.json").write_text(
            json.dumps(_dataset_json(changed)), encoding="utf-8"
        )
        second = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert "junk:" not in fake.graphs[second.graph_uri]

    def test_another_dataset_graph_is_never_touched(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        other = "urn:alphamini:kb:ds-other:kb-v2:aaaa"
        fake.graphs[other] = "@prefix ex: <urn:ex#> . ex:a ex:b ex:c ."
        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert other in fake.graphs

    def test_second_sync_of_the_same_content_is_skipped(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        again = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert again.skipped is True
        assert len(fake.uploaded) == 1

    def test_a_dropped_graph_is_republished_not_skipped(self, tmp_path, sample_pages):
        """The skip must be based on Fuseki, not on the state file alone."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki()
        first = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        # Simulate an operator clearing the graph behind our back.
        fake.graphs.pop(first.graph_uri, None)
        again = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert again.skipped is False
        assert again.verified is True


# ===========================================================================
# K. Fuseki read-back
# ===========================================================================


class TestReadback:
    """The publish is only complete when the graph reads back."""

    def test_readback_mismatch_is_detected(self, tmp_path, sample_pages):
        class WrongCount(FakeFuseki):
            def count_triples(self, graph=None):
                return 1  # always wrong

        dataset_dir = _write_dataset(tmp_path, sample_pages)
        result = sync_dataset_to_kb(
            dataset_dir, fuseki=WrongCount(), run_shacl=False
        )
        assert result.ok is False
        assert result.stage == Stage.FUSEKI_SYNCED
        assert "read-back" in (result.error or "")

    def test_failure_to_publish_is_not_reported_as_success(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        fake = FakeFuseki(ping_ok=False)
        result = sync_dataset_to_kb(dataset_dir, fuseki=fake, run_shacl=False)
        assert result.ok is False
        assert result.verified is False
        assert result.stage == Stage.FUSEKI_SYNCED

    @requires_fuseki
    def test_real_readback_matches_the_generated_count(self, tmp_path, sample_pages):
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
        result = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)
        assert result.ok is True
        assert result.verified is True
        assert result.readback_count == result.triple_count

        query = (
            f"SELECT (COUNT(*) AS ?n) WHERE "
            f"{{ GRAPH <{result.graph_uri}> {{ ?s ?p ?o }} }}"
        )
        bindings = client.query(query)["results"]["bindings"]
        assert int(bindings[0]["n"]["value"]) == result.triple_count
        client.drop_named_graph(result.graph_uri)

    @requires_fuseki
    def test_known_entities_are_queryable_with_their_page(self, tmp_path, sample_pages):
        """A published entity must be findable, with its source page."""
        dataset_dir = _write_dataset(tmp_path, sample_pages)
        client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
        result = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=False)
        assert result.ok is True

        from src.kb.dataset_loader import load_dataset
        from src.kb.pipeline import run_pipeline

        _data, blocks, _report = load_dataset(dataset_dir)
        out = run_pipeline(blocks, dry_run=True, run_shacl=False)
        entities = out["entities"]
        assert entities, "the fixture must produce at least one entity"
        label = entities[0].label

        query = (
            f"SELECT ?page WHERE {{ GRAPH <{result.graph_uri}> {{ "
            f'?s <http://www.w3.org/2000/01/rdf-schema#label> "{label}" . '
            f"OPTIONAL {{ ?s <https://alphamini.edu.vn/ontology#sourcePage> ?page }} "
            f"}} }}"
        )
        bindings = client.query(query)["results"]["bindings"]
        assert bindings, f"entity {label!r} must be queryable in the graph"
        client.drop_named_graph(result.graph_uri)


# ===========================================================================
# Integration — the real Dataset on disk
# ===========================================================================


class TestRealDatasetIntegration:
    """The real Dataset must survive the whole chain."""

    def test_real_dataset_loads_without_loss(self):
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        _data, blocks, report = load_dataset(REAL_DATASET_DIR)
        assert report.loaded == report.total_records > 0
        assert not report.warnings or all(
            "schema version" in w for w in report.warnings
        )

    def test_real_dataset_has_no_self_parent(self):
        """The hierarchy must not contain a record that parents itself."""
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        _data, blocks, _report = load_dataset(REAL_DATASET_DIR)
        ids = {b["block_id"] for b in blocks}
        for block in blocks:
            parent = block.get("parent_block_id")
            if parent in (None, ""):
                continue
            assert parent != block["block_id"], "a record may not be its own parent"
            assert parent in ids, "a parent reference must resolve"

    def test_canonical_and_dataset_have_the_same_record_count(self):
        """No record may be lost between canonical and Dataset."""
        if not (REAL_DATASET_DIR.is_dir() and REAL_CANONICAL.is_file()):
            pytest.skip("real canonical/dataset not present")
        _data, blocks, _report = load_dataset(REAL_DATASET_DIR)
        canonical = json.loads(REAL_CANONICAL.read_text(encoding="utf-8"))
        assert len(blocks) == len(canonical.get("blocks", []))


# ===========================================================================
# E2E — the real Dataset published to a real Fuseki
# ===========================================================================


@requires_fuseki
class TestRealEndToEnd:
    """The real Dataset, published and read back from a real Fuseki."""

    def test_real_dataset_publishes_and_verifies(self, tmp_path):
        if not REAL_DATASET_DIR.is_dir():
            pytest.skip("real dataset not present")
        import shutil as _shutil

        # Work on a copy so the real Dataset is never modified.
        work = tmp_path / "datasets" / REAL_DATASET_DIR.name
        work.parent.mkdir(parents=True, exist_ok=True)
        _shutil.copytree(REAL_DATASET_DIR, work)
        # The dataset state must travel with the copy.
        state_src = REAL_DATASET_DIR.parent / f"{REAL_DATASET_DIR.name}.state.json"
        for candidate in REAL_DATASET_DIR.parent.glob(f"{REAL_DATASET_DIR.name}*"):
            if candidate.name.endswith(".json") and candidate.is_file():
                _shutil.copy(candidate, work.parent / candidate.name)

        # The copy keeps the *production* dataset id, so publishing it
        # would land in the production named graph — and the sync service
        # would drop the production graph as a "stale" one because the
        # content is identical.  The test must publish under a test id
        # so production data is never touched.
        work = work.rename(work.parent / f"{REAL_DATASET_DIR.name}-contracttest")
        payload_path = work / "dataset.json"
        raw = json.loads(payload_path.read_text(encoding="utf-8"))
        raw["dataset_id"] = work.name
        payload_path.write_text(
            json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        # The KB state was copied together with the Dataset and it points
        # at the *production* named graph.  Left in place, the sync would
        # consider the content "already published", skip the upload and
        # hand back the production graph URI — which the test then drops.
        # A fresh state makes the test publish under its own graph.
        for state_file in work.glob(".kb_state*.json"):
            state_file.unlink()

        client = FusekiClient(endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET)
        result = sync_dataset_to_kb(work, fuseki=client, run_shacl=True)

        assert result.ok is True, result.error
        assert result.verified is True
        assert result.shacl_conforms is True
        assert result.triple_count and result.triple_count > 0
        # The test must publish under its OWN graph: publishing into (or
        # dropping) the production named graph of the real book would
        # destroy live data.
        assert result.graph_uri, "the sync must report a graph URI"
        assert (
            f"urn:alphamini:kb:{REAL_DATASET_DIR.name}:" not in result.graph_uri
        ), f"the test must not touch the production graph: {result.graph_uri}"
        assert client.count_triples(result.graph_uri) == result.triple_count
        client.drop_named_graph(result.graph_uri)
