"""Contract and real-dataset tests for KB -> RAG, no second PDF ingestion."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

import pytest

from src.rag.kb_adapter import KBDataReader
from src.rag.kb_service import KBBackedRagService

SHA = "1" * 64
DATASET_ID = "ds-" + SHA[:16]


def _fixture(tmp_path: Path):
    datasets = tmp_path / "datasets"
    profiles = tmp_path / "profiles"
    dataset_dir = datasets / DATASET_ID
    profile_dir = profiles / SHA
    dataset_dir.mkdir(parents=True)
    profile_dir.mkdir(parents=True)
    pages = [
        {
            "page_number": 10,
            "blocks": [
                {"block_id": "b-10-a", "page_number": 10,
                 "normalized_text": "Reduce plastic waste and recycle bottles in the school.",
                 "needs_review": False},
                {"block_id": "b-10-b", "page_number": 10,
                 "normalized_text": "We reuse water bottles to keep our environment clean.",
                 "needs_review": False},
                {"block_id": "b-bad", "page_number": 10,
                 "normalized_text": "HALLUCINATED_UNVERIFIED_SENTENCE",
                 "needs_review": True},
            ],
        },
        {
            "page_number": 11,
            "blocks": [
                {"block_id": "b-11-a", "page_number": 11,
                 "normalized_text": "Play football on the playground with your friends.",
                 "needs_review": False}
            ],
        },
        {
            "page_number": 12,
            "blocks": [{"block_id": "b-12-a", "page_number": 12,
                        "normalized_text": "Unrelated unassigned preface material."}],
        },
    ]
    dataset_file = dataset_dir / "dataset.json"
    dataset_file.write_text(json.dumps({
        "dataset_id": DATASET_ID, "source_sha256": SHA, "pages": pages,
    }), encoding="utf-8")
    for unit, start in ((1, 10), (2, 11)):
        profile_dir.joinpath(f"unit-{unit:02d}.json").write_text(json.dumps({
            "grade": 3, "volume": 1, "unit": unit,
            "source_graph": "urn:alphamini:kb-v3:source:" + SHA,
            "pdf_pages": {"start": start, "exclusive_end": start + 1},
        }), encoding="utf-8")
    registry = {"collections": [
        {"grade": 3, "children": [
            {"volume": 1, "source_sha256": SHA, "dataset_id": DATASET_ID,
             "status": "COMPLETE"}
        ]},
    ]}
    reader = KBDataReader(datasets, profiles, registry=registry)
    rag = KBBackedRagService(reader=reader, rag_root=tmp_path / "rag")
    return reader, rag, dataset_file


def test_reader_uses_registered_kb_source_without_pdf_or_ocr(tmp_path):
    reader, rag, dataset = _fixture(tmp_path)
    source, chunks = reader.chunks(3, 1, unit=1)
    assert source.dataset_id == DATASET_ID
    assert chunks
    assert all(c.unit == 1 and c.page == 10 for c in chunks)
    assert all(c.grade == 3 and c.volume == 1 for c in chunks)
    assert all(c.source_graph.endswith(SHA) for c in chunks)
    assert all("HALLUCINATED_UNVERIFIED" not in c.text for c in chunks)
    assert all(c.source_block_ids and set(c.source_block_ids) <= {"b-10-a", "b-10-b"}
               for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert "Unrelated unassigned preface" not in " ".join(c.text for c in chunks)
    with pytest.raises(ValueError, match="Unit 3"):
        reader.chunks(3, 1, unit=3)


def test_sync_is_idempotent_and_filters_unit_and_grade(tmp_path):
    reader, rag, dataset = _fixture(tmp_path)
    original_bytes = dataset.read_bytes()
    first = rag.sync_from_kb(3, 1, unit=1)
    assert first.chunks > 0 and first.embedded == first.chunks
    assert first.reused == 0
    second = rag.sync_from_kb(3, 1, unit=1)
    assert second.chunks == first.chunks
    assert second.embedded == 0 and second.reused == first.chunks
    hits = rag.search("recycle plastic bottles", grade=3, volume=1, unit=1)
    assert hits and all(h.unit == 1 and h.grade == 3 for h in hits)
    assert all(h.source_block_ids and h.source_graph.endswith(SHA) for h in hits)
    assert "recycle" in hits[0].text.lower()
    assert dataset.read_bytes() == original_bytes
    assert not list(tmp_path.glob("**/*.pdf"))
    with pytest.raises(ValueError):
        rag.search("recycle", grade=3, volume=2, unit=1)
    with pytest.raises(FileNotFoundError):
        rag.search("recycle", grade=3, volume=1, unit=2)


def test_kb_update_replaces_removed_stale_vectors(tmp_path):
    reader, rag, dataset_file = _fixture(tmp_path)
    initial = rag.sync_from_kb(3, 1, unit=1)
    first_chunks = rag.search("recycle", grade=3, volume=1, unit=1)
    assert first_chunks
    data = json.loads(dataset_file.read_text(encoding="utf8"))
    data["pages"][0]["blocks"][0]["normalized_text"] = (
        "Compost food and plant green trees instead of plastic bags."
    )
    data["pages"][0]["blocks"].pop(1)
    dataset_file.write_text(json.dumps(data), encoding="utf8")
    updated = rag.sync_from_kb(3, 1, unit=1)
    assert updated.embedded > 0 and updated.stale_removed > 0
    assert updated.chunks == len(rag.search("compost", grade=3, volume=1, unit=1))
    text = "\n".join(h.text for h in rag.search("compost", grade=3, volume=1, unit=1))
    assert "Comp​​ost".replace("​​", "") in text
    assert not any("We reuse water bottles" in h.text for h in
                   rag.search("recycle", grade=3, volume=1, unit=1))


def test_corrupt_dataset_identity_fails_closed(tmp_path):
    reader, rag, dataset_file = _fixture(tmp_path)
    data = json.loads(dataset_file.read_text(encoding="utf8"))
    data["source_sha256"] = "a" * 64
    dataset_file.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="định danh"):
        rag.sync_from_kb(3, 1, unit=1)


def test_index_cannot_reuse_vector_after_wrong_source(tmp_path):
    reader, rag, dataset_file = _fixture(tmp_path)
    rag.sync_from_kb(3, 1, unit=1)
    manifest = rag.rag_root / DATASET_ID / "unit-01" / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf8"))
    data["source_sha256"] = "b" * 64
    manifest.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="không tương thích"):
        rag.search("plastic", grade=3, volume=1, unit=1)


def test_live_official_kb_unit11_provenance_and_idempotence(tmp_path):
    real_reader = KBDataReader()
    source, chunks = real_reader.chunks(6, 2, unit=11)
    assert source.dataset_id == "ds-eaaaf74bc013a0c4"
    assert chunks and all(50 <= c.page <= 59 and c.unit == 11 for c in chunks)
    dataset_bytes = source.dataset_path.read_bytes()
    digest = sha256(dataset_bytes).hexdigest()
    rag = KBBackedRagService(reader=real_reader, rag_root=tmp_path / "rag")
    first = rag.sync_from_kb(6, 2, unit=11)
    second = rag.sync_from_kb(6, 2, unit=11)
    assert first.chunks == second.chunks > 5
    assert second.embedded == 0 and second.reused == second.chunks
    results = rag.search("Reduce Reuse Recycle rubbish", grade=6, volume=2, unit=11)
    assert results
    assert all(result.source_sha256 == source.source_sha256 for result in results)
    assert all(result.source_block_ids for result in results)
    assert any("Reduce" in r.text or "Recycle" in r.text for r in results)
    assert sha256(source.dataset_path.read_bytes()).hexdigest() == digest


def test_search_rejects_stale_dataset_until_explicit_sync(tmp_path):
    reader, rag, dataset_file = _fixture(tmp_path)
    rag.sync_from_kb(3, 1, unit=1)
    data = json.loads(dataset_file.read_text(encoding="utf8"))
    data["pages"][0]["blocks"][0]["normalized_text"] += " More data from KB."
    dataset_file.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="không tương thích"):
        rag.search("recycle", grade=3, volume=1, unit=1)
    rag.sync_from_kb(3, 1, unit=1)
    assert rag.search("recycle", grade=3, volume=1, unit=1)


def test_search_rejects_changed_unit_boundaries_without_reingesting_pdf(tmp_path):
    reader, rag, dataset_file = _fixture(tmp_path)
    rag.sync_from_kb(3, 1, unit=1)
    profile_path = reader.profiles_root / SHA / "unit-01.json"
    data = json.loads(profile_path.read_text(encoding="utf8"))
    data["pdf_pages"]["exclusive_end"] = 12
    profile_path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="không tương thích"):
        rag.search("recycle", grade=3, volume=1, unit=1)
