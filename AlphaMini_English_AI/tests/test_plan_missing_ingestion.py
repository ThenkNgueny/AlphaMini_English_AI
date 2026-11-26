"""Read-only batch ingestion preflight regression tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pypdf import PdfWriter

from tools.plan_missing_ingestion import plan_batch


def _pdf(path: Path) -> tuple[Path, str]:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_metadata({"/Title": path.stem})
    with path.open("wb") as handle:
        writer.write(handle)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _roots(tmp_path: Path) -> tuple[Path, Path]:
    datasets, canonical = tmp_path / "datasets", tmp_path / "canonical"
    datasets.mkdir()
    canonical.mkdir()
    return datasets, canonical


def test_ready_is_read_only_and_requires_individual_approval(tmp_path):
    datasets, canonical = _roots(tmp_path)
    first, sha1 = _pdf(tmp_path / "Tieng-anh-2-Global-Success.pdf")
    second, sha2 = _pdf(tmp_path / "Tieng-anh-4-Global-Success-Tap-2.pdf")
    result = plan_batch([first, second], datasets, canonical)
    assert result["ready"] is True
    assert [item["sha256"] for item in result["items"]] == [sha1, sha2]
    assert all(item["status"] == "READY_FOR_APPROVAL" for item in result["items"])
    assert all(item["approval_required"] is True for item in result["items"])
    assert list(datasets.iterdir()) == []
    assert list(canonical.iterdir()) == []


def test_rejects_same_pdf_by_path_or_content(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, _ = _pdf(tmp_path / "Tieng-anh-2.pdf")
    copy = tmp_path / "Tieng-anh-4.pdf"
    copy.write_bytes(pdf.read_bytes())
    for inputs in ([pdf, pdf], [pdf, copy]):
        result = plan_batch(inputs, datasets, canonical)
        assert result["ready"] is False
        assert "DUPLICATE_SHA" in result["items"][1]["blockers"]


def test_rejects_existing_dataset_even_if_partial(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, sha = _pdf(tmp_path / "Tieng-anh-2.pdf")
    (datasets / f"ds-{sha[:16]}").mkdir()
    result = plan_batch([pdf], datasets, canonical)
    assert result["ready"] is False
    assert "DATASET_EXISTS" in result["items"][0]["blockers"]


def test_rejects_existing_canonical_even_without_dataset(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, sha = _pdf(tmp_path / "Tieng-anh-2.pdf")
    target = canonical / f"s-{sha[:32]}"
    target.mkdir()
    (target / "canonical.json").write_text(json.dumps({"book": {"source_sha256": sha}}))
    result = plan_batch([pdf], datasets, canonical)
    assert result["ready"] is False
    assert "CANONICAL_EXISTS" in result["items"][0]["blockers"]


def test_missing_or_unknown_inputs_fail_closed(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, _ = _pdf(tmp_path / "unknown.pdf")
    result = plan_batch([pdf, tmp_path / "missing.pdf"], datasets, canonical)
    assert result["ready"] is False
    assert "UNKNOWN_BOOK_IDENTITY" in result["items"][0]["blockers"]
    assert "MISSING_OR_NOT_PDF" in result["items"][1]["blockers"]


def test_legacy_dataset_claim_blocks(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, sha = _pdf(tmp_path / "Tieng-anh-2.pdf")
    legacy = datasets / "legacy-book"
    legacy.mkdir()
    (legacy / "metadata.json").write_text(json.dumps({"source_sha256": sha}))
    result = plan_batch([pdf], datasets, canonical)
    assert result["ready"] is False
    assert "DATASET_IDENTITY_CONFLICT" in result["items"][0]["blockers"]


def test_missing_storage_root_fails_closed(tmp_path):
    pdf, _ = _pdf(tmp_path / "Tieng-anh-2.pdf")
    result = plan_batch([pdf], tmp_path / "missing-datasets", tmp_path / "missing-canonical")
    assert result["ready"] is False
    assert "STORAGE_ROOT_UNAVAILABLE" in result["items"][0]["blockers"]
    assert not (tmp_path / "missing-datasets").exists()


def test_existing_partial_canonical_directory_blocks(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, sha = _pdf(tmp_path / "Tieng-anh-2.pdf")
    (canonical / f"s-{sha[:32]}").mkdir()
    result = plan_batch([pdf], datasets, canonical)
    assert "CANONICAL_EXISTS" in result["items"][0]["blockers"]
    assert result["ready"] is False


def test_existing_working_checkpoint_blocks(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, sha = _pdf(tmp_path / "Tieng-anh-2.pdf")
    work = tmp_path / "working"
    run = work / "run-1"
    run.mkdir(parents=True)
    (run / "run_state.json").write_text(json.dumps({
        "source_sha256": sha, "status": "PARTIAL", "completed_pages": [1],
    }))
    result = plan_batch([pdf], datasets, canonical, work)
    assert result["ready"] is False
    assert "WORKING_CHECKPOINT_EXISTS" in result["items"][0]["blockers"]


def test_broken_working_checkpoint_fails_closed(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf, _ = _pdf(tmp_path / "Tieng-anh-2.pdf")
    work = tmp_path / "working"
    run = work / "run-1"
    run.mkdir(parents=True)
    (run / "run_state.json").write_text("broken json")
    assert "STORAGE_READ_ERROR" in plan_batch([pdf], datasets, canonical, work)["items"][0]["blockers"]


def test_invalid_pdf_blocks(tmp_path):
    datasets, canonical = _roots(tmp_path)
    pdf = tmp_path / "Tieng-anh-2.pdf"
    pdf.write_bytes(b"not a pdf")
    result = plan_batch([pdf], datasets, canonical)
    assert "INVALID_PDF" in result["items"][0]["blockers"]
    assert result["ready"] is False


def test_empty_batch_fails_closed(tmp_path):
    datasets, canonical = _roots(tmp_path)
    assert plan_batch([], datasets, canonical)["ready"] is False
