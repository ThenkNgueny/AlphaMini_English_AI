"""Resume missing PDF pages through Canonical -> SHA-addressed Dataset writer.

Only one physical Dataset per PDF. Never writes Fuseki, RDF, or images.
Default is READ-ONLY planning; --execute explicitly allows OCR and merges.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections, write_collections
from src.ingestion.service import IngestOptions, run_ingest
from src.ingestion.canonical_pipeline import CanonicalStore
from src.ingestion.dataset_state import classify_pages
from src.ingestion.dataset_writer import read_dataset, write_dataset


def build_batches(collections, *, grade=None, volume=None, batch_size=4, max_pages=None, only_pages=None):
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    tasks = []
    for collection in collections["collections"]:
        if grade is not None and collection["grade"] != grade:
            continue
        for child in collection["children"]:
            if volume is not None and child["volume"] != volume:
                continue
            pages = child["missing_pages"][:max_pages] if max_pages is not None else child["missing_pages"]
            if only_pages is not None:
                if not set(only_pages) <= set(child["missing_pages"]):
                    raise ValueError("Only missing pages may be requested; refresh the manifest")
                pages = sorted(set(only_pages))
            for start in range(0, len(pages), batch_size):
                tasks.append({"grade": collection["grade"], "volume": child["volume"],
                              "source_filename": child["source_filename"],
                              "source_path": child.get("source_path"),
                              "source_sha256": child["source_sha256"],
                              "dataset_id": child["dataset_id"],
                              "total_pages": child["pdf_total_pages"],
                              "requested_pages": pages[start:start + batch_size]})
    return tasks


def process_batch(task, *, source_root, canonical_root, datasets_root, ocr_backend="paddle"):
    from src.ingestion.grade_collections import sha256_file

    source = Path(task["source_path"]) if task.get("source_path") else Path(source_root) / task["source_filename"]
    if sha256_file(source) != task["source_sha256"]:
        raise ValueError("PDF SHA changed since batch planning")
    existing = Path(datasets_root) / task["dataset_id"] / "dataset.json"
    if existing.exists():
        data = json.loads(existing.read_text(encoding="utf-8"))
        already = {int(p["page_number"]) for p in data.get("pages", [])}
        if already.intersection(task["requested_pages"]):
            raise ValueError("Requested pages became processed; refresh batch plan first")

    opts = IngestOptions(canonical_root=Path(canonical_root),
                         pages=list(task["requested_pages"]), ocr_backend=ocr_backend)
    result = run_ingest(source, opts)
    if result.status not in ("SUCCESS", "PARTIAL") or result.canonical_path is None:
        raise RuntimeError(f"canonical ingest status: {result.status}")
    if result.source_sha256 != task["source_sha256"]:
        raise ValueError("OCR canonical source identity mismatch")
    path = Path(result.canonical_path)
    canonical = CanonicalStore(path.parent).load(path)
    pages = canonical.get("pages") or []
    selected = {int(p) for p in task["requested_pages"]}
    available = {int(p["page_number"]) for p in pages}
    if selected - available:
        raise RuntimeError(f"canonical missing requested pages: {sorted(selected - available)}")
    successful = [page for page in pages
                  if int(page["page_number"]) in selected and page.get("status") != "FAILED"
                  and page.get("blocks")]
    failed = selected - {int(p["page_number"]) for p in successful}
    if not successful:
        raise RuntimeError(f"no successful OCR pages for {task['source_filename']}")
    info = dict(canonical.get("book") or {})
    info.update(source_sha256=task["source_sha256"], source_filename=task["source_filename"],
                total_pages=task["total_pages"], source_page_count=task["total_pages"])
    dataset_id, dataset_path, _ = write_dataset(
        pdf_path=source,
        pages=successful,
        book_info=info,
        datasets_root=Path(datasets_root),
        failed_page_numbers=failed,
        requested_pages=list(task["requested_pages"]),
    )
    if dataset_id != task["dataset_id"] or dataset_path.name != task["dataset_id"]:
        raise ValueError("Physical dataset identity changed unexpectedly")
    verified = read_dataset(dataset_path)
    now = {int(p["page_number"]) for p in verified.get("pages") or []}
    if not {int(p["page_number"]) for p in successful} <= now:
        raise ValueError("dataset writer did not preserve successful pages")
    return {"dataset_id": dataset_id, "requested_pages": sorted(selected),
            "written_pages": sorted(int(p["page_number"]) for p in successful),
            "failed_pages": sorted(failed), "canonical_status": result.status,
            "dataset_pages_total": len(now), "dataset_path": str(dataset_path)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true", help="Run OCR and write Dataset JSON")
    ap.add_argument("--grade", type=int, choices=range(1, 13))
    ap.add_argument("--volume", type=int, choices=(1, 2))
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--max-pages-per-book", type=int, default=None)
    ap.add_argument("--only-pages", help="Comma separated missing page numbers; requires --grade and --volume")
    ap.add_argument("--source-root", type=Path, default=Path("TaiLieu"))
    ap.add_argument("--datasets-root", type=Path, default=Path("data/datasets"))
    ap.add_argument("--canonical-root", type=Path, default=Path("data/canonical"))
    ap.add_argument("--collections-root", type=Path, default=Path("data/collections"))
    ap.add_argument("--ocr-backend", choices=("paddle", "rapidocr"), default="paddle")
    args = ap.parse_args()
    if args.max_pages_per_book is not None and args.max_pages_per_book < 1:
        ap.error("--max-pages-per-book must be >= 1")
    if args.only_pages and (args.grade is None or args.volume is None):
        ap.error("--only-pages requires a single grade AND volume")
    only_pages = [int(x.strip()) for x in args.only_pages.split(",")] if args.only_pages else None
    if only_pages and (min(only_pages) < 1 or len(only_pages) != len(set(only_pages))):
        ap.error("--only-pages must contain unique positive integers")
    catalogue = build_collections(args.source_root, args.datasets_root)
    tasks = build_batches(catalogue, grade=args.grade, volume=args.volume,
                          batch_size=args.batch_size, max_pages=args.max_pages_per_book,
                          only_pages=only_pages)
    print(json.dumps({"mode": "EXECUTE" if args.execute else "PLAN",
                      "batch_count": len(tasks),
                      "missing_pages_planned": sum(len(x["requested_pages"]) for x in tasks),
                      "jobs_preview": tasks[:8]}, ensure_ascii=False))
    if not args.execute:
        return 0
    failures = []
    for i, task in enumerate(tasks, 1):
        print(json.dumps({"event": "batch_start", "index": i, "total": len(tasks),
                          "dataset_id": task["dataset_id"], "pages": task["requested_pages"]}), flush=True)
        try:
            result = process_batch(task, source_root=args.source_root,
                                   canonical_root=args.canonical_root,
                                   datasets_root=args.datasets_root,
                                   ocr_backend=args.ocr_backend)
            print(json.dumps({"event": "batch_complete", **result}, ensure_ascii=False), flush=True)
        except Exception as exc:
            failures.append({"batch": i, "dataset": task["dataset_id"], "error": str(exc)})
            print(json.dumps({"event": "batch_failed", **failures[-1]}, ensure_ascii=False), flush=True)
            break  # Never skip a failing batch silently.
    final = build_collections(args.source_root, args.datasets_root)
    write_collections(final, args.collections_root)
    print(json.dumps({"event": "summary", "failures": failures,
                      "pages_processed_total": sum(len(x["processed_pages"]) for c in final["collections"] for x in c["children"])},ensure_ascii=False))
    return 2 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
