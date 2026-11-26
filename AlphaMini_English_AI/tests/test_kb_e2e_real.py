"""End-to-end test: Dataset → Fuseki → SPARQL → natural-language answer.

The test uses the **real** canonical artifact of the Global Success
Grade-3 PDF that is already in ``data/canonical`` and the **real** Fuseki
server.  It is skipped when either is missing, so the suite stays green
on a machine without the data or without Fuseki.

Nothing in the test hard-codes a page number, a unit title or a book
content: every assertion is derived from the canonical artifact itself.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from src.kb.fuseki_client import FusekiClient
from src.kb.query_engine import parse_and_query
from src.kb.response_builder import build_response
from src.kb.sync_service import sync_dataset_to_kb

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DIR = ROOT / "data" / "canonical"
UPLOAD_DIR = ROOT / "data" / "web" / "uploads"

#: The series file name of the sample book.
BOOK_FILENAME = "Tieng-anh-3-Global-Success-Tap-1.pdf"


def _find_canonical() -> tuple[Path, dict] | None:
    """Locate the canonical artifact of the sample book."""
    if not CANONICAL_DIR.is_dir():
        return None
    for run_dir in sorted(CANONICAL_DIR.iterdir()):
        payload = run_dir / "canonical.json"
        if not payload.is_file():
            continue
        try:
            data = json.loads(payload.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        book = data.get("book", {})
        source = str(book.get("source_file", ""))
        if source.endswith(BOOK_FILENAME) or "0d20233d" in source:
            return payload, data
    return None


def _find_pdf(sha: str) -> Path | None:
    if not UPLOAD_DIR.is_dir():
        return None
    for path in UPLOAD_DIR.rglob(f"{sha}.pdf"):
        return path
    for path in UPLOAD_DIR.rglob("*.pdf"):
        if "0d20233d" in path.name:
            return path
    return None


def _fuseki_up() -> bool:
    try:
        return FusekiClient().ping()
    except Exception:
        return False


FOUND = _find_canonical()
FUSEKI_UP = _fuseki_up()

pytestmark = pytest.mark.skipif(
    FOUND is None or not FUSEKI_UP,
    reason=(
        "E2E needs the canonical artifact of the sample book and a running "
        "Fuseki server"
    ),
)


@pytest.fixture
def dataset_dir(tmp_path):
    """Materialise a Dataset from the real canonical artifact."""
    from src.ingestion.dataset_state import (
        DatasetState,
        DatasetStatus,
        save_state,
    )
    from src.ingestion.dataset_writer import write_dataset

    payload, data = FOUND
    book = data.get("book", {})
    sha = book.get("source_sha256", "")
    pdf = _find_pdf(sha)
    if pdf is None:
        pytest.skip("source PDF not found")

    root = tmp_path / "datasets"
    ds_id, ds_dir, _ = write_dataset(
        pdf,
        data["pages"],
        {
            **book,
            "source_sha256": sha,
            "source_file": str(pdf),
            "source_filename": BOOK_FILENAME,
            "total_pages": book.get("total_pages") or len(data["pages"]),
        },
        root,
    )

    # The Dataset id is derived from the source SHA, so the test would
    # otherwise publish into — and then DELETE — the *production* named
    # graph of the real book.  The test must never touch production data,
    # so the id is suffixed with a test marker.  The content is identical;
    # only the identity (and therefore the graph URI) differs.
    production_dir = ds_dir
    ds_id = f"{ds_id}-e2etest"
    ds_dir = root / ds_id
    production_dir.rename(ds_dir)
    payload_path = ds_dir / "dataset.json"
    raw = json.loads(payload_path.read_text(encoding="utf-8"))
    raw["dataset_id"] = ds_id
    payload_path.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # A copied KB state points at the production named graph; the sync
    # would then skip the upload and hand back — and drop — that graph.
    for state_file in ds_dir.glob(".kb_state*.json"):
        state_file.unlink()

    processed = {p["page_number"] for p in data["pages"]}
    state = DatasetState(
        dataset_id=ds_id,
        source_sha256=sha,
        source_filename=BOOK_FILENAME,
        total_pages=book.get("total_pages") or len(data["pages"]),
        processed_pages=processed,
        failed_pages=set(),
        status=DatasetStatus.COMPLETE,
    )
    save_state(state, root)
    return ds_dir


@pytest.fixture
def synced(dataset_dir):
    """Publish the dataset and clean up the graph afterwards."""
    client = FusekiClient()
    from src.kb.publication_guard import is_local_production_fuseki
    if is_local_production_fuseki(client):
        pytest.skip("Destructive KB E2E must use a disposable Fuseki, never production")
    # Remove any graph of a previous run of this test so the query layer
    # resolves exactly the graph this test publishes.
    prefix = f"urn:alphamini:kb:{dataset_dir.name}:"
    for graph in client.list_graphs():
        if graph.startswith(prefix):
            try:
                client.drop_named_graph(graph)
            except Exception:
                pass
    result = sync_dataset_to_kb(dataset_dir, fuseki=client, run_shacl=True)
    try:
        yield result
    finally:
        if result.graph_uri:
            try:
                client.drop_named_graph(result.graph_uri)
            except Exception:
                pass


class TestEndToEnd:
    def test_dataset_keeps_all_blocks_with_provenance(self, dataset_dir):
        """No block may be lost between canonical and Dataset."""
        _, data = FOUND
        canonical_blocks = sum(len(p.get("blocks", [])) for p in data["pages"])
        ds = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
        dataset_blocks = sum(len(p["blocks"]) for p in ds["pages"])

        assert dataset_blocks == canonical_blocks, (
            "the Dataset must keep every canonical block"
        )
        for page in ds["pages"]:
            for block in page["blocks"]:
                assert block.get("bbox") is not None, "block must carry a bbox"
                assert block.get("raw_text"), "block must keep its raw text"
                assert block.get("content_type"), "block must be typed"
                assert block.get("reading_order") is not None

    def test_dataset_is_typed(self, dataset_dir):
        """Sentences, vocabulary and headings must be distinguishable."""
        ds = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
        types: dict[str, int] = {}
        for page in ds["pages"]:
            for block in page["blocks"]:
                types[block["content_type"]] = types.get(block["content_type"], 0) + 1

        assert types.get("heading", 0) > 0, "headings must be detected"
        assert (
            types.get("example_sentence", 0) + types.get("sentence_pattern", 0)
        ) > 0, "sentences must be detected"
        # Every type must come from the declared taxonomy.
        from src.ingestion.content_taxonomy import CONTENT_TYPES

        assert set(types) <= CONTENT_TYPES

    def test_sync_publishes_and_verifies(self, synced):
        assert synced.ok is True, synced.error
        assert synced.stage.value == "KB_READY"
        assert synced.verified is True
        assert synced.triple_count > 0
        assert synced.readback_count == synced.triple_count
        assert synced.shacl_conforms is True, "the graph must satisfy the shapes"

    def test_sparql_readback_matches_the_graph(self, synced):
        client = FusekiClient()
        query = (
            f"SELECT (COUNT(*) AS ?n) WHERE "
            f"{{ GRAPH <{synced.graph_uri}> {{ ?s ?p ?o }} }}"
        )
        bindings = client.query(query)["results"]["bindings"]
        assert int(bindings[0]["n"]["value"]) == synced.triple_count

    def test_answer_can_be_traced_to_a_page(self, synced, dataset_dir):
        """A natural-language question must yield the source page."""
        client = FusekiClient()
        _, data = FOUND

        # Take a term that really occurs in the book.
        term = None
        for page in data["pages"]:
            for block in page.get("blocks", []):
                text = (block.get("normalized_text") or "").strip()
                if len(text.split()) >= 4 and text.endswith("?"):
                    term = text.split()[0]
                    break
            if term:
                break
        assert term, "the book must contain a question sentence"

        result = parse_and_query(
            f"search {term}", fc=client, dataset=dataset_dir.name
        )
        assert result.count > 0, "the freshly ingested data must be queryable"

        pages = {row.get("pageNumber") for row in result.rows}
        pages.discard("")
        assert pages, "the answer must carry the source page"
        for value in pages:
            assert value.isdigit(), f"page must be a number, got {value!r}"

    def test_answer_text_names_the_page(self, synced, dataset_dir):
        client = FusekiClient()
        _, data = FOUND
        term = None
        for page in data["pages"]:
            for block in page.get("blocks", []):
                text = (block.get("normalized_text") or "").strip()
                if len(text.split()) >= 4 and text.endswith("?"):
                    term = text.split()[0]
                    break
            if term:
                break
        assert term

        result = parse_and_query(
            f"search {term}", fc=client, dataset=dataset_dir.name
        )
        answer = build_response(result)
        assert "trang" in answer.lower(), "the answer must mention the page"

    def test_other_graphs_are_not_touched(self, synced):
        client = FusekiClient()
        ds_id = synced.graph_uri.split(":")[3]
        others = [
            g for g in client.list_graphs()
            if not g.startswith(f"urn:alphamini:kb:{ds_id}")
        ]
        assert others, "the catalogue graph must still exist"
