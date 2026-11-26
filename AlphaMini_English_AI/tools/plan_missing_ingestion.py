"""Read-only, fail-closed preflight for a list of PDF ingestion candidates.

Usage: python tools/plan_missing_ingestion.py PDF [PDF ...]
No OCR, Dataset/Canonical writes or job submission. Approval is per PDF.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_identity import DatasetIdentityConflict, resolve_dataset
from src.kb.book_identity import parse_book_identity


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plan_batch(
    pdfs: list[Path],
    datasets_root: Path = Path("data/datasets"),
    canonical_root: Path = Path("data/canonical"),
    working_root: Path = Path("data/working"),
) -> dict:
    """Inspect inputs and current output roots without modifying anything.

    READY_FOR_APPROVAL is not permission to run OCR. Existing partial output
    blocks automatically; a human must choose a resume/reconciliation strategy.
    """
    datasets_root, canonical_root, working_root = (
        Path(datasets_root), Path(canonical_root), Path(working_root)
    )
    roots_ok = datasets_root.is_dir() and canonical_root.is_dir()
    seen: set[str] = set()
    items: list[dict] = []
    for candidate in pdfs:
        path = Path(candidate)
        blockers: list[str] = []
        item = {"path": str(path), "sha256": None, "page_count": None,
                "grade": None, "volume": None, "blockers": blockers,
                "approval_required": True}
        items.append(item)
        if not roots_ok:
            blockers.append("STORAGE_ROOT_UNAVAILABLE")
        if not path.is_file() or path.suffix.lower() != ".pdf":
            blockers.append("MISSING_OR_NOT_PDF")
            item["status"] = "BLOCKED"
            continue
        identity = parse_book_identity(path.name)
        item["grade"], item["volume"] = identity.grade_number, identity.tap_number
        if not identity.is_known:
            blockers.append("UNKNOWN_BOOK_IDENTITY")
        sha = None
        try:
            sha = _sha256(path)
            item["sha256"] = sha
            if sha in seen:
                blockers.append("DUPLICATE_SHA")
            seen.add(sha)
            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                blockers.append("ENCRYPTED_PDF")
            else:
                item["page_count"] = len(reader.pages)
                if not item["page_count"]:
                    blockers.append("INVALID_PDF")
        except Exception:
            blockers.append("INVALID_PDF")
        if roots_ok and sha is not None:
            try:
                if resolve_dataset(sha, datasets_root).exists:
                    blockers.append("DATASET_EXISTS")
            except DatasetIdentityConflict:
                blockers.append("DATASET_IDENTITY_CONFLICT")
            except OSError:
                blockers.append("STORAGE_READ_ERROR")
            try:
                if (canonical_root / f"s-{sha[:32]}").exists():
                    blockers.append("CANONICAL_EXISTS")
                # Legacy canonical layout may live outside the deterministic
                # directory; conservatively inspect manifests if present.
                for manifest in canonical_root.glob("*/manifest.json"):
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("Invalid canonical manifest")
                    if data.get("source_hash") == sha or data.get("source_sha256") == sha:
                        if "CANONICAL_EXISTS" not in blockers:
                            blockers.append("CANONICAL_EXISTS")
                for canonical_file in canonical_root.glob("*/canonical.json"):
                    data = json.loads(canonical_file.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("Invalid canonical data")
                    book = data.get("book")
                    if isinstance(book, dict) and book.get("source_sha256") == sha:
                        if "CANONICAL_EXISTS" not in blockers:
                            blockers.append("CANONICAL_EXISTS")
            except (OSError, ValueError, TypeError):
                blockers.append("STORAGE_READ_ERROR")
        if sha is not None and working_root.exists():
            try:
                if not working_root.is_dir():
                    raise OSError("Working root is not a directory")
                for state_file in working_root.glob("*/run_state.json"):
                    state = json.loads(state_file.read_text(encoding="utf-8"))
                    if not isinstance(state, dict):
                        raise ValueError("Invalid working state")
                    if state.get("source_sha256") == sha:
                        blockers.append("WORKING_CHECKPOINT_EXISTS")
            except (OSError, ValueError, TypeError):
                blockers.append("STORAGE_READ_ERROR")
        item["status"] = "BLOCKED" if blockers else "READY_FOR_APPROVAL"
    return {"ready": bool(items) and all(not item["blockers"] for item in items),
            "items": items, "read_only": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdfs", nargs="+", type=Path)
    parser.add_argument("--datasets-root", type=Path, default=Path("data/datasets"))
    parser.add_argument("--canonical-root", type=Path, default=Path("data/canonical"))
    parser.add_argument("--working-root", type=Path, default=Path("data/working"))
    args = parser.parse_args()
    result = plan_batch(args.pdfs, args.datasets_root, args.canonical_root, args.working_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
