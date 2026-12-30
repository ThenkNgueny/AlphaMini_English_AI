"""Build one canonical E5 index per registered KB book; no PDF re-ingestion.

The lexical/semantic algorithms are reused from the supplied RAG ZIP through
src.rag.hybrid_fts and src.rag.e5_embedder. Only physical AlphaMini KB datasets
are indexed, and every vector retains original SHA/Unit/page/SourceBlock data.

Usage:
  . .\\scripts\\activate_e5_local.ps1
  .\\.venv\\Scripts\\python.exe -m scripts.sync_e5_corpus
  .\\.venv\\Scripts\\python.exe -m scripts.sync_e5_corpus --grade 8 --volume 1
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from src.rag.e5_embedder import E5SmallEmbedder
from src.rag.kb_adapter import KBDataReader
from src.rag.kb_service import KBBackedRagService

REPORT = Path("data/reports/rag/e5-corpus-sync.json")


def _registered(reader: KBDataReader, grade: int | None, volume: int | None):
    for g in range(1, 13) if grade is None else (grade,):
        for v in (1, 2) if volume is None else (volume,):
            try:
                source = reader.registered_source(g, v)
            except ValueError:
                if grade is not None and volume is not None:
                    raise
                continue
            yield (g, v, source)


def _atomic_report(report: dict, dest: Path = REPORT) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(dest.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def sync_corpus(*, grade: int | None = None, volume: int | None = None,
                report_path: Path = REPORT) -> dict:
    reader = KBDataReader()
    targets = list(_registered(reader, grade, volume))
    if not targets:
        raise RuntimeError("No registered KB source matches the requested scope")
    model = E5SmallEmbedder()
    service = KBBackedRagService(reader=reader, embedder=model)
    result = {
        "schema": "alphamini-e5-single-book-index-v1",
        "model": model.model_id,
        "model_signature": model.model_signature,
        "dim": model.dim,
        "index_layout": "one-all-units-index-per-registered-book",
        "source": "official_physical_kb_datasets_only",
        "books_expected": len(targets),
        "books": [],
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "status": "RUNNING",
    }
    print(f"E5 all-books targets={len(targets)}", flush=True)
    for g, v, source in targets:
        start = monotonic()
        entry = {"grade": g, "volume": v, "dataset_id": source.dataset_id,
                 "source_sha256": source.source_sha256}
        try:
            expected = set(reader._unit_pages(source).values())
            if not expected:
                raise ValueError("No verified Unit ranges in KB profiles")
            index = service.sync_from_kb(g, v, unit=None)
            manifest_path = index.index_dir / "manifest.json"
            chunks_path = index.index_dir / "chunks.jsonl"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (manifest.get("unit") is not None or manifest.get("dim") != 384
                    or manifest.get("source_sha256") != source.source_sha256
                    or manifest.get("embedder") != "E5SmallEmbedder"):
                raise ValueError("E5 canonical index manifest does not match KB")
            indexed_units: set[int] = set()
            chunk_count = 0
            unscoped_chunks = 0
            # Outside the registered Unit range, actual PDF book-maps,
            # review pages and glossaries are indexed as unit=0 by
            # KBDataReader.chunks(). This is legitimate book-level evidence,
            # not a fabricated Unit. Check EACH physical page to avoid leaks.
            registered_unit_pages = reader._unit_pages(source)
            with chunks_path.open(encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if (row["dataset_id"] != source.dataset_id
                            or row["source_sha256"] != source.source_sha256
                            or not row.get("source_block_ids")):
                        raise ValueError("Missing or mismatched SourceBlock provenance")
                    row_unit = int(row["unit"])
                    row_page = int(row["page"])
                    expected_unit = registered_unit_pages.get(row_page, 0)
                    if row_unit != expected_unit:
                        raise ValueError(
                            f"RAG Unit/page mismatch: grade={g} volume={v} "
                            f"page={row_page} index_unit={row_unit} expected={expected_unit}"
                        )
                    indexed_units.add(row_unit)
                    unscoped_chunks += int(row_unit == 0)
                    chunk_count += 1
            missing = sorted(expected - indexed_units)
            # unit=0 is allowed only after the per-page source check above.
            extra = sorted(indexed_units - expected - {0})
            if chunk_count != manifest["chunk_count"] or missing or extra:
                raise ValueError(
                    f"Unit coverage mismatch: missing={missing}, extra={extra}; chunks={chunk_count}"
                )
            entry.update(status="PASS", units=len(expected), chunks=index.chunks,
                         embedded=index.embedded, reused=index.reused,
                         unscoped_source_chunks=unscoped_chunks,
                         index_dir=str(index.index_dir))
        except Exception as exc:
            entry.update(status="FAIL", error=f"{type(exc).__name__}: {exc}")
        entry["duration_seconds"] = round(monotonic() - start, 2)
        result["books"].append(entry)
        _atomic_report(result, report_path)
        print(f"G{g} V{v} {entry['status']} units={entry.get('units', '?')}"
              f" chunks={entry.get('chunks', '?')} new={entry.get('embedded', '?')}"
              f" reused={entry.get('reused','?')} time={entry['duration_seconds']}s"
              + (f" ERROR={entry['error']}" if "error" in entry else ""), flush=True)
    passed = [entry for entry in result["books"] if entry["status"] == "PASS"]
    result["books_passed"] = len(passed)
    result["units_indexed"] = sum(entry["units"] for entry in passed)
    result["chunks_indexed"] = sum(entry["chunks"] for entry in passed)
    result["status"] = ("PASS" if len(passed) == len(targets) else "INCOMPLETE")
    result["completed_utc"] = datetime.now(timezone.utc).isoformat()
    _atomic_report(result, report_path)
    print("CORPUS_E5", result["status"], "books", len(passed), "/", len(targets),
          "units", result["units_indexed"], "chunks", result["chunks_indexed"], flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grade", type=int, choices=range(1, 13))
    parser.add_argument("--volume", type=int, choices=(1, 2))
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    outcome = sync_corpus(grade=args.grade, volume=args.volume, report_path=args.report)
    return 0 if outcome["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
