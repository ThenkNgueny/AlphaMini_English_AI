"""Register explicitly visually-reviewed nonlesson PDF pages as 0-block JSON.

Never guesses blank status from failed OCR. Reviews are bound to the full
source SHA-256 AND exact deterministic 72-DPI page render pixel SHA-256.
No extracted image or OCR output is written; the existing SHA Dataset is
updated by the original writer, preserving its identity.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pymupdf

from src.ingestion.dataset_writer import write_dataset
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256


def _check_review(entry: dict, *, source_root: Path) -> tuple[Path, dict]:
    filename=Path(str(entry["source_filename"]))
    if filename.name!=str(entry["source_filename"]):
        raise ValueError("Review source_filename must be a simple filename, not a path")
    source=source_root/filename
    sha=file_sha256(source)
    if sha!=entry.get("source_sha256"):
        raise ValueError(f"Source SHA-256 mismatch for reviewed PDF: {filename}")
    page_number=entry.get("pdf_page")
    if type(page_number) is not int or page_number<1:
        raise ValueError("Invalid 1-based PDF page number")
    if entry.get("kind")!="VERIFIED_NONLESSON" or entry.get("inspection_method")!="visual_inspection":
        raise ValueError("Only explicit visually-reviewed nonlesson pages are accepted")
    if not str(entry.get("reviewer") or "").strip() or not str(entry.get("observed_content") or "").strip():
        raise ValueError("Reviewer and observed visual evidence are mandatory")
    with pymupdf.open(source) as doc:
        if len(doc)!=entry.get("pdf_total_pages") or page_number>len(doc):
            raise ValueError("Source PDF page boundary does not match review")
        page=doc[page_number-1]
        native=page.get_text().strip()
        if native:
            raise ValueError("Native source page has text; cannot register as nonlesson with this path")
        # In-memory page render fingerprint. No PNG/JPG is saved anywhere.
        bitmap=page.get_pixmap(matrix=pymupdf.Matrix(1,1),
                               colorspace=pymupdf.csRGB,alpha=False)
        fingerprint=hashlib.sha256(bitmap.samples).hexdigest()
        if fingerprint!=entry.get("render_sha256"):
            raise ValueError("Source page pixels changed; prior visual review is invalid")
    return source,{
        "kind":"VERIFIED_NONLESSON",
        "source_sha256":sha,
        "pdf_page":page_number,
        "render_sha256":fingerprint,
        "inspection_method":entry["inspection_method"],
        "reviewer":entry["reviewer"],
        "observed_content":entry["observed_content"],
        "reviewed_date":entry["reviewed_date"],
    }


def register_verified_nonlesson(
    *,
    manifest_path: Path=Path("data/curation/verified_nonlesson_pages_v3.json"),
    source_root: Path=Path("TaiLieu"),
    datasets_root: Path=Path("data/datasets"),
    execute: bool=False,
)->list[dict]:
    spec=json.loads(manifest_path.read_text(encoding="utf-8"))
    records=spec.get("entries") or []
    if not records:
        raise ValueError("No signed-off visual review entries provided")
    checked=[]
    seen=set()
    for entry in records:
        source,proof=_check_review(entry,source_root=source_root)
        primary=(proof["source_sha256"],proof["pdf_page"])
        if primary in seen:
            raise ValueError(f"Duplicate nonlesson page proof {primary}")
        seen.add(primary)
        checked.append((source,proof,entry))
    results=[]
    for source,proof,entry in checked:
        item={
            "source_filename":source.name,
            "sha256":proof["source_sha256"],
            "page":proof["pdf_page"],
            "reviewed_nonlesson":True,
            "mode":"APPLIED" if execute else "VALIDATED_ONLY",
        }
        if execute:
            dataset_id,folder,meta=write_dataset(
                pdf_path=source,
                pages=[{"page_number":proof["pdf_page"],"status":"SUCCESS",
                        "blocks":[],"verified_empty_page":proof}],
                book_info={"source_sha256":proof["source_sha256"],
                           "source_filename":source.name,
                           "source_file":str(source),
                           "total_pages":entry["pdf_total_pages"],
                           "source_page_count":entry["pdf_total_pages"]},
                datasets_root=datasets_root,
                requested_pages=[proof["pdf_page"]],
            )
            keys=validate_disk_dataset(folder)
            if proof["pdf_page"] not in keys.seen_pages:
                raise RuntimeError(f"Writer did not persist verified nonlesson page: {proof['pdf_page']}")
            item["dataset_id"]=dataset_id
            item["total_pages_registered"]=len(keys.seen_pages)
        results.append(item)
    return results


def main()->int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute",action="store_true")
    ap.add_argument("--manifest",type=Path,
                    default=Path("data/curation/verified_nonlesson_pages_v3.json"))
    args=ap.parse_args()
    print(json.dumps(register_verified_nonlesson(
        manifest_path=args.manifest,execute=args.execute
    ),ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
