"""Resume-safe OCR to SHA Dataset to SHACL RDF for official Global Success 6-12.

One process per source PDF. Never copy PDFs, publish Fuseki, modify baseline
grades 1-5 or assert unreviewed WordSense/owl:sameAs.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time
import traceback

import pymupdf

from src.ingestion.grade_collections import grade_volume, sha256_file
from src.ingestion.service import IngestOptions, run_ingest
from src.ingestion.canonical_pipeline import CanonicalStore
from src.ingestion.dataset_writer import write_dataset
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import build_source_rdf

BASE = Path.cwd()
BOOKS = BASE / "TaiLieu"
DATASETS = BASE / "data" / "datasets"
CANONICAL = BASE / "data" / "canonical"
REPORTS = BASE / "data" / "reports" / "global_success_6_12_ingestion"


def save_status(path: Path, **updates) -> dict:
    result = {}
    if path.is_file():
        try:
            result = json.loads(path.read_text("utf-8"))
        except (ValueError, OSError):
            pass
    result.update(updates)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.pending")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8")
    os.replace(tmp, path)
    return result


def select_source(grade: int, volume: int) -> Path:
    matching = [
        source for source in BOOKS.glob("*.pdf")
        if grade_volume(source.name) == (grade, volume)
    ]
    if len(matching) != 1:
        raise ValueError(
            f"Expected exactly one Grade {grade} Volume {volume} PDF in TaiLieu; "
            f"found {[x.name for x in matching]}"
        )
    return matching[0]


def ingest_book(grade: int, volume: int) -> dict:
    source = select_source(grade, volume)
    sha = sha256_file(source)
    ds_dir = DATASETS / ("ds-" + sha[:16])
    report = REPORTS / f"g{grade:02d}-v{volume}.json"
    with pymupdf.open(source) as book:
        total = len(book)
    prior = save_status(
        report, grade=grade, volume=volume, source_filename=source.name,
        source_sha256=sha, total_pdf_pages=total,
        dataset_id=ds_dir.name,
    )
    print(f"START G{grade} V{volume}: {total} scanned pages; SHA={sha}", flush=True)
    if prior.get("status") == "PASS_SOURCE_RDF_SHACL" and ds_dir.exists():
        source_path = BASE / "data" / "rdf" / "v3" / "sources" / sha / "state.json"
        if source_path.is_file():
            cached = json.loads(source_path.read_text("utf-8"))
            if cached.get("source_sha256") == sha and cached.get("shacl_conforms") is True:
                fresh = build_source_rdf(ds_dir)
                if fresh.get("cache_hit"):
                    print(f"REUSE G{grade} V{volume} validated graph", flush=True)
                    return save_status(report, status="PASS_SOURCE_RDF_SHACL",
                                       rdf_triples=fresh["rdf_triples"], cache_hit=True)

    began = time.monotonic()
    last_checkpoint = [0]
    save_status(report, status="OCR_RUNNING")

    def on_progress(event: dict):
        if event.get("event") == "page_processed":
            current = int(event.get("page_number") or 0)
            if current >= last_checkpoint[0] + 10 or current == total:
                last_checkpoint[0] = current
                save_status(report, last_processed_page=current,
                            elapsed_seconds=round(time.monotonic()-began, 1))
                print(f"OCR G{grade} V{volume} page={current}/{total} "
                      f"elapsed={round(time.monotonic()-began,1)}s", flush=True)

    try:
        result = run_ingest(
            source,
            IngestOptions(
                canonical_root=CANONICAL, pages=None,
                ocr_backend="rapidocr_persistent", render_scale=1.7,
                det_model="ch_PP-OCRv4_det", rec_model="ch_PP-OCRv4_rec",
            ),
            working_root=BASE/"data"/"working"/"global_success_6_12"/f"g{grade:02d}-v{volume}",
            progress=on_progress,
        )
        if result.status != "SUCCESS" or not result.canonical_path:
            raise RuntimeError(f"OCR incomplete: status={result.status}; "
                               f"review_items={len(result.review_items)}")
        folder = Path(result.canonical_path)
        canonical = CanonicalStore(folder.parent).load(folder)
        pages = canonical["pages"]
        nums = [int(page["page_number"]) for page in pages]
        if sorted(nums) != list(range(1, total+1)):
            raise RuntimeError(
                f"Canonical pages mismatch: expected 1..{total}, "
                f"got {sorted(set(nums))}")
        empty = [page["page_number"] for page in pages
                 if not page.get("blocks") or page.get("status") != "SUCCESS"]
        if empty:
            raise RuntimeError(
                f"Review these OCR-empty/failed pages before publishing: {empty}")
        save_status(report, status="OCR_VERIFIED", processed_pages=len(pages),
                    extracted_blocks=sum(len(p["blocks"]) for p in pages),
                    review_queue_count=len(result.review_items),
                    elapsed_seconds=round(time.monotonic()-began,1))
        book = dict(canonical["book"])
        book.update(source_filename=source.name,
                    total_pages=total, source_page_count=total)
        original_pages = []
        for page in pages:
            row = dict(page)
            row["blocks"] = [{**block, "source_filename": source.name}
                             for block in page["blocks"]]
            original_pages.append(row)
        dataset_id, physical, meta = write_dataset(
            pdf_path=source, pages=original_pages, book_info=book,
            datasets_root=DATASETS, failed_page_numbers=[],
            requested_pages=list(range(1, total+1)),
        )
        keys = validate_disk_dataset(physical)
        if not keys.complete or keys.sha256 != sha or keys.total_pages != total:
            raise RuntimeError("Dataset SHA identity, pages or FK audit failed")
        save_status(report,status="DATASET_VERIFIED",
                    dataset_id=dataset_id, processed_pages=len(keys.seen_pages),
                    dataset_blocks=len(keys.seen_blocks))
        print(f"DATASET G{grade} V{volume}: {dataset_id} "
              f"blocks={len(keys.seen_blocks)}", flush=True)
        build = build_source_rdf(physical)
        if (not build.get("shacl_conforms")
                or build.get("published_to_production")
                or build.get("source_sha256") != sha
                or not build.get("complete_source")):
            raise RuntimeError("SHACL / provenance / source guard failed")
        # Registration is a shared file update. The finalizer performs it
        # sequentially after all eight OCR workers pass SHACL, not concurrently.
        output = save_status(
            report, status="PASS_SOURCE_RDF_SHACL",
            rdf_triples=build["rdf_triples"],
            upper_grade_unit_sections=build["upper_grade_unit_sections"],
            verified_source_graph_uri=build["graph_uri"],
            published_to_production=False, registry_pending=True,
            elapsed_seconds=round(time.monotonic()-began,1),
        )
        print(f"PASS G{grade} V{volume}: RDF={build['rdf_triples']} "
              f"SHACL=true sections={build['upper_grade_unit_sections']}",
              flush=True)
        return output
    except Exception as exc:
        save_status(report, status="NEEDS_REVIEW_OR_FAILED",
                    error=f"{type(exc).__name__}: {exc}",
                    traceback=traceback.format_exc(limit=12),
                    elapsed_seconds=round(time.monotonic()-began,1))
        print(f"ERROR G{grade} V{volume}: {type(exc).__name__}: {exc}",
              flush=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--grade", type=int, required=True, choices=range(6,13))
    parser.add_argument("--volume", type=int, default=1, choices=[1,2])
    args = parser.parse_args()
    if args.volume == 2 and args.grade != 6:
        parser.error("Only Grade 6 currently has two physical volumes")
    ingest_book(args.grade, args.volume)


if __name__ == "__main__":
    main()
