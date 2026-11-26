"""Build a reproducible source/Dataset/Canonical inventory.

The report stores references and measured counts only. It does not copy Dataset,
Canonical blocks, OCR text, or PDF images.

Usage:
    python tools/build_knowledge_inventory.py
    python tools/build_knowledge_inventory.py --output data/reports/knowledge_inventory.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

# Allow the script to be run directly from the repository root, matching the
# existing ``python tools/<script>.py`` workflow.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.book_identity import parse_book_identity

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - reported in the output, not hidden
    PdfReader = None


REPORT_SCHEMA_VERSION = "1.0"
DEFAULT_PDF_ROOT = Path("TaiLieu")
DEFAULT_DATASET_ROOT = Path("data/datasets")
DEFAULT_CANONICAL_ROOT = Path("data/canonical")
DEFAULT_OUTPUT = Path("data/reports/knowledge_inventory.json")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(path: Path) -> str:
    return path.as_posix()


def _source_kind(path: Path) -> str:
    """Classify repository fixtures without changing production identity rules."""
    return "test_fixture" if "test" in path.stem.casefold() else "textbook"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _pdf_measurements(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "page_count": None,
        "text_layer_pages": None,
        "text_layer_status": "unavailable",
        "extraction_errors": [],
    }
    if PdfReader is None:
        result["extraction_errors"] = ["pypdf_unavailable"]
        return result
    try:
        pages = PdfReader(str(path)).pages
        text_pages = 0
        errors: list[str] = []
        for index, page in enumerate(pages, start=1):
            try:
                if (page.extract_text() or "").strip():
                    text_pages += 1
            except Exception as exc:  # keep the inventory usable for one bad page
                errors.append(f"page_{index}:{type(exc).__name__}")
        total = len(pages)
        result["page_count"] = total
        result["text_layer_pages"] = text_pages
        result["text_layer_status"] = (
            "absent_or_unavailable"
            if text_pages == 0
            else "complete"
            if text_pages == total
            else "partial_or_absent"
        )
        result["extraction_errors"] = errors
    except Exception as exc:
        result["extraction_errors"] = [type(exc).__name__]
    return result


def _dataset_record(dataset_dir: Path) -> dict[str, Any] | None:
    payload = _read_json(dataset_dir / "dataset.json")
    if payload is None:
        return None
    pages = payload.get("pages")
    pages = pages if isinstance(pages, list) else []
    page_numbers = sorted(
        {
            page.get("page_number")
            for page in pages
            if isinstance(page, dict) and isinstance(page.get("page_number"), int)
        }
    )
    blocks = [
        block
        for page in pages
        if isinstance(page, dict)
        for block in (page.get("blocks") or [])
        if isinstance(block, dict)
    ]
    content_types = Counter(
        str(block.get("content_type", "unknown")) for block in blocks
    )
    regions = Counter(str(block.get("region", "unknown")) for block in blocks)
    metadata = _read_json(dataset_dir / "metadata.json") or {}
    return {
        "dataset_dir": _relative(dataset_dir),
        "dataset_id": str(payload.get("dataset_id") or dataset_dir.name),
        "schema_version": str(payload.get("version") or payload.get("schema_version") or ""),
        "source_sha256": str(payload.get("source_sha256") or ""),
        "processed_pages": len(page_numbers),
        "processed_page_numbers": page_numbers,
        "block_count": len(blocks),
        "declared_total_pages": payload.get("total_pages"),
        "declared_total_blocks": payload.get("total_blocks"),
        "content_type_counts": dict(sorted(content_types.items())),
        "region_counts": dict(sorted(regions.items())),
        "metadata_status": metadata.get("status"),
    }


def _canonical_record(canonical_dir: Path) -> dict[str, Any] | None:
    payload = _read_json(canonical_dir / "canonical.json")
    if payload is None:
        return None
    book = payload.get("book") if isinstance(payload.get("book"), dict) else {}
    report = payload.get("validation_report")
    report = report if isinstance(report, dict) else {}
    pages = payload.get("pages")
    blocks = payload.get("blocks")
    return {
        "canonical_dir": _relative(canonical_dir),
        "source_sha256": str(book.get("source_sha256") or ""),
        "canonical_version": payload.get("canonical_version", 1),
        "status": book.get("status"),
        "processed_pages": len(pages) if isinstance(pages, list) else 0,
        "block_count": len(blocks) if isinstance(blocks, list) else 0,
        "declared_page_count": book.get("page_count"),
        "declared_block_count": book.get("block_count"),
        "validation_status": report.get("status"),
        "validation_errors": len(report.get("errors", []))
        if isinstance(report.get("errors"), list)
        else None,
    }


def _index_records(root: Path, filename: str, builder) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for path in sorted(root.glob(f"*/{filename}")):
        record = builder(path.parent)
        if record and record.get("source_sha256"):
            records[record["source_sha256"]] = record
    return records


def build_inventory(
    pdf_root: Path = DEFAULT_PDF_ROOT,
    dataset_root: Path = DEFAULT_DATASET_ROOT,
    canonical_root: Path = DEFAULT_CANONICAL_ROOT,
) -> dict[str, Any]:
    datasets = _index_records(dataset_root, "dataset.json", _dataset_record)
    canonicals = _index_records(canonical_root, "canonical.json", _canonical_record)
    pdfs: list[dict[str, Any]] = []
    for path in sorted(pdf_root.glob("*.pdf")):
        identity = parse_book_identity(path.name)
        sha = _sha256(path)
        pdf = {
            "relative_path": _relative(path),
            "filename": path.name,
            "source_kind": _source_kind(path),
            "sha256": sha,
            "file_size": path.stat().st_size,
            "identity": {
                "grade": identity.grade_number,
                "volume": identity.tap_number,
                "pdf_label": identity.pdf_label,
                "book_uri": identity.book_uri,
            },
            "source": _pdf_measurements(path),
            "dataset": datasets.get(sha),
            "canonical": canonicals.get(sha),
        }
        pdfs.append(pdf)

    sha_counts = Counter(pdf["sha256"] for pdf in pdfs)
    textbooks = [pdf for pdf in pdfs if pdf["source_kind"] == "textbook"]
    grade_volume = Counter(
        f"G{pdf['identity']['grade']}-T{pdf['identity']['volume'] or 1}"
        for pdf in textbooks
        if pdf["identity"]["grade"] is not None
    )
    with_dataset = [pdf for pdf in textbooks if pdf["dataset"] is not None]
    with_canonical = [pdf for pdf in textbooks if pdf["canonical"] is not None]
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "generator": "tools/build_knowledge_inventory.py",
        "scope": {
            "pdf_root": _relative(pdf_root),
            "dataset_root": _relative(dataset_root),
            "canonical_root": _relative(canonical_root),
            "description": "References and measured counts; no text/block/image copy.",
        },
        "summary": {
            "pdf_count": len(pdfs),
            "textbook_pdf_count": len(textbooks),
            "test_fixture_pdf_count": len(pdfs) - len(textbooks),
            "known_identity_count": sum(
                pdf["identity"]["grade"] is not None for pdf in textbooks
            ),
            "all_source_identity_count": sum(
                pdf["identity"]["grade"] is not None for pdf in pdfs
            ),
            "duplicate_sha_groups": sum(count > 1 for count in sha_counts.values()),
            "dataset_count": len(with_dataset),
            "canonical_count": len(with_canonical),
            "dataset_coverage_by_pdf": f"{len(with_dataset)}/{len(textbooks)}",
            "canonical_coverage_by_pdf": f"{len(with_canonical)}/{len(textbooks)}",
            "grade_volume_counts": dict(sorted(grade_volume.items())),
            "missing_dataset_paths": [
                pdf["relative_path"] for pdf in textbooks if pdf["dataset"] is None
            ],
            "missing_canonical_paths": [
                pdf["relative_path"] for pdf in textbooks if pdf["canonical"] is None
            ],
        },
        "pdfs": pdfs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-root", type=Path, default=DEFAULT_PDF_ROOT)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--canonical-root", type=Path, default=DEFAULT_CANONICAL_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build_inventory(args.pdf_root, args.dataset_root, args.canonical_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary = report["summary"]
    print(
        f"KNOWLEDGE_INVENTORY: {summary['pdf_count']} PDFs; "
        f"{summary['dataset_coverage_by_pdf']} Dataset; "
        f"{summary['canonical_coverage_by_pdf']} Canonical; "
        f"output={args.output.as_posix()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
