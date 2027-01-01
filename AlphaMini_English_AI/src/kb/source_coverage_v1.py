"""Fail-closed catalogue completeness, independent of language/embedding models.

A PDF may have every page ingested while its grade has an unregistered volume.
NOT_FOUND_IN_REGISTERED_SOURCES is NOT a claim of absence in the curriculum.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.ingestion.grade_collections import ALL_VOLUMES, build_collections

ROOT = Path(__file__).resolve().parents[2]
OFFICIAL = ROOT / "data/collections/official_sources.json"
REPORT = ROOT / "data/reports/coverage/source_coverage_v1.json"
SCHEMA_VERSION = 1


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fallback_catalogue_from_fuseki(manifest: dict[str, Any]) -> dict[str, Any]:
    """Build a minimal read-only catalogue from official_sources.json + Fuseki."""
    meta: dict[str, dict[str, Any]] = {}
    try:
        from src.kb.fuseki_client import FusekiClient
        from src.kb.publication_guard import PRODUCTION_DATASET
        ont = "https" + "://alphamini.edu.vn/ontology#"
        sparql = f"""PREFIX ex: <{ont}>
SELECT ?sha ?total ?proc ?status WHERE {{
  GRAPH <urn:alphamini:kb-v3:grade-catalogue> {{
    ?d a ex:SourceDataset ;
       ex:sourceSha256 ?sha .
    OPTIONAL {{ ?d ex:pdfTotalPages ?total }}
    OPTIONAL {{ ?d ex:processedPageCount ?proc }}
    OPTIONAL {{ ?d ex:datasetStatus ?status }}
  }}
}}"""
        fc = FusekiClient(dataset=PRODUCTION_DATASET, timeout=10.0, max_attempts=1)
        res = fc.query(sparql)
        for b in res.get("results", {}).get("bindings", []):
            sha = str((b.get("sha") or {}).get("value") or "").lower()
            if not sha:
                continue
            def _to_int(key: str) -> int | None:
                raw = (b.get(key) or {}).get("value")
                try:
                    return int(raw) if raw is not None else None
                except (TypeError, ValueError):
                    return None
            meta[sha] = {
                "total": _to_int("total"),
                "proc": _to_int("proc"),
                "status": str((b.get("status") or {}).get("value") or ""),
            }
    except Exception:
        pass

    by_grade: dict[int, list[dict[str, Any]]] = {}
    for item in manifest.get("sources", []):
        g = int(item["grade"])
        v = int(item["volume"])
        sha = str(item["source_sha256"]).lower()
        info = meta.get(sha, {})
        total = info.get("total")
        proc = info.get("proc")
        by_grade.setdefault(g, []).append({
            "volume": v,
            "source_sha256": sha,
            "dataset_id": item["dataset_id"],
            "pdf_total_pages": total or 0,
            "processed_pages": proc if proc is not None else 0,
            "_fuseki_status": info.get("status") or "",
        })
    return {
        "_fallback_fuseki": True,
        "collections": [{"grade": g, "children": books} for g, books in sorted(by_grade.items())],
    }


def build_source_coverage(
    *, catalogue: dict[str, Any] | None = None,
    datasets_root: Path | None = None,
    official_path: Path | None = None,
) -> dict[str, Any]:
    """Audit every locally configured grade/volume slot, without scanning PDFs.

    Source completeness, ingestion completeness, and human semantic review are
    different dimensions. Never silently treat an absent source as an empty book.
    """
    datasets_root = Path(datasets_root or ROOT / "data/datasets")
    official_path = Path(official_path or OFFICIAL)
    manifest = json.loads(official_path.read_text(encoding="utf-8"))
    if catalogue is None:
        try:
            catalogue = build_collections(datasets_root=datasets_root)
        except FileNotFoundError:
            catalogue = _fallback_catalogue_from_fuseki(manifest)
    registered = {}
    for item in manifest["sources"]:
        key = (int(item["grade"]), int(item["volume"]))
        if key in registered:
            raise ValueError(f"Duplicate registered grade/volume {key}")
        registered[key] = item
    actual = {
        (int(g["grade"]), int(book["volume"])): book
        for g in catalogue["collections"] for book in g["children"]
    }
    if set(registered) != set(actual):
        raise ValueError("Official SHA inventory and active collections disagree")
    slots = []
    for grade in range(1, 13):
        for volume in ALL_VOLUMES[grade]:
            key = grade, volume
            item = registered.get(key)
            if item is None:
                slots.append({
                    "grade": grade, "volume": volume,
                    "status": "SOURCE_NOT_REGISTERED",
                    "registered": False, "source_sha256": None,
                    "dataset_id": None, "total_pages": None,
                    "processed_pages": 0, "missing_pages": [],
                    "total_blocks": 0, "ocr_review_flags": None,
                    "source_semantics": "NO_CLAIM_ABOUT_UNREGISTERED_BOOK",
                })
                continue
            book = actual[key]
            if (book["source_sha256"] != item["source_sha256"] or
                    book["dataset_id"] != item["dataset_id"]):
                raise ValueError(f"Source SHA or dataset ID mismatch {key}")
            path = datasets_root / item["dataset_id"] / "dataset.json"
            if not path.is_file():
                if catalogue.get("_fallback_fuseki"):
                    f_total = int(book.get("pdf_total_pages") or 0)
                    f_proc = int(book.get("processed_pages") or 0)
                    f_status = str(book.get("_fuseki_status") or "")
                    status = (
                        "SOURCE_DATASET_COMPLETE"
                        if f_status == "COMPLETE" or (f_total > 0 and f_proc >= f_total)
                        else "SOURCE_PAGES_PARTIAL" if f_proc > 0
                        else "SOURCE_DATASET_MISSING"
                    )
                    slots.append({
                        "grade": grade, "volume": volume, "status": status,
                        "registered": True,
                        "source_sha256": item["source_sha256"],
                        "dataset_id": item["dataset_id"],
                        "source_filename": item["source_filename"],
                        "total_pages": f_total, "processed_pages": f_proc,
                        "missing_pages": [], "total_blocks": 0,
                        "ocr_review_flags": None,
                        "dataset_sha256": None,
                        "source_semantics": (
                            "SOURCE_TEXT_EXTRACTED_NOT_TEACHER_APPROVED"
                            if status == "SOURCE_DATASET_COMPLETE" else
                            "SOURCE_INCOMPLETE_OR_INVALID"
                        ),
                    })
                    continue
                status, dataset = "SOURCE_DATASET_MISSING", {}
            else:
                dataset = json.loads(path.read_text(encoding="utf-8"))
                status = "SOURCE_DATASET_COMPLETE"
            pages = dataset.get("pages") or []
            total = int(dataset.get("total_pages") or book["pdf_total_pages"])
            page_ids = [int(p["page_number"]) for p in pages]
            if dataset and (
                dataset.get("source_sha256") != item["source_sha256"]
                or dataset.get("dataset_id") != item["dataset_id"]
                or len(page_ids) != len(set(page_ids))
                or any(page < 1 or page > total for page in page_ids)
            ):
                status = "SOURCE_DATASET_INVALID"
            missing = sorted(set(range(1, total + 1)) - set(page_ids))
            if status == "SOURCE_DATASET_COMPLETE" and missing:
                status = "SOURCE_PAGES_PARTIAL"
            flags = sum(
                bool(block.get("needs_review"))
                for p in pages for block in p.get("blocks", [])
            )
            count = sum(len(p.get("blocks", [])) for p in pages)
            if dataset and int(dataset.get("total_blocks", count)) != count:
                status = "SOURCE_DATASET_INVALID"
            slots.append({
                "grade": grade, "volume": volume, "status": status,
                "registered": True,
                "source_sha256": item["source_sha256"],
                "dataset_id": item["dataset_id"],
                "source_filename": item["source_filename"],
                "total_pages": total, "processed_pages": len(pages),
                "missing_pages": missing, "total_blocks": count,
                "ocr_review_flags": flags,
                "dataset_sha256": _digest(path) if path.exists() else None,
                "source_semantics": (
                    "SOURCE_TEXT_EXTRACTED_NOT_TEACHER_APPROVED"
                    if status == "SOURCE_DATASET_COMPLETE" else
                    "SOURCE_INCOMPLETE_OR_INVALID"
                ),
            })
    summary = Counter(s["status"] for s in slots)
    return {
        "schema_version": SCHEMA_VERSION,
        "series": "GlobalSuccess",
        "inventory_sha256": _digest(official_path),
        "scope_policy": (
            "ALL_VOLUMES defines local expected slots, not an independently "
            "validated publisher-wide textbook bibliography"
        ),
        "absence_policy": (
            "An empty query means NOT_OBSERVED_IN_REGISTERED_SOURCES. "
            "Never claim absence from an unregistered source, unreadable "
            "page, or unreviewed OCR."
        ),
        "total_configured_slots": len(slots),
        "total_registered_sources": sum(s["registered"] for s in slots),
        "complete_source_datasets": summary["SOURCE_DATASET_COMPLETE"],
        "unregistered_slots": summary["SOURCE_NOT_REGISTERED"],
        "total_ingested_pages": sum(s["processed_pages"] for s in slots),
        "total_source_blocks": sum(s["total_blocks"] for s in slots),
        "source_status_counts": dict(summary),
        "slots": slots,
        "human_gold_semantic_accuracy": None,
    }


def coverage_scope(report: dict, *, grade: int | None = None,
                   volume: int | None = None, page: int | None = None) -> dict:
    """Bounded, machine-readable scope classification (not lexical absence)."""
    if grade is not None and grade not in ALL_VOLUMES:
        return {"status": "OUTSIDE_CONFIGURED_GRADES", "complete": False}
    if volume is not None and grade is None:
        return {"status": "GRADE_REQUIRED_FOR_VOLUME", "complete": False}
    allowed = list(ALL_VOLUMES[grade]) if grade is not None else None
    if volume is not None and volume not in allowed:
        return {
            "status": "OUTSIDE_CONFIGURED_VOLUMES", "complete": False,
            "grade": grade, "volume": volume, "page": page,
            "configured_volumes": allowed, "unregistered_volumes": [],
            "source_qualifier": "UNSUPPORTED_BOOK_VARIANT_NOT_MISSING_SOURCE",
        }
    slots = [s for s in report["slots"]
             if (grade is None or s["grade"] == grade)
             and (volume is None or s["volume"] == volume)]
    if not slots:
        return {"status": "SOURCE_NOT_REGISTERED", "complete": False}
    bad = [s for s in slots if s["status"] != "SOURCE_DATASET_COMPLETE"]
    status = ("REGISTERED_SCOPE_COMPLETE" if not bad
              else "SOURCE_NOT_REGISTERED" if all(
                  not s["registered"] for s in slots
              ) else "REGISTERED_SCOPE_PARTIAL")
    if page is not None:
        if len(slots) != 1 or page < 1:
            status = "PAGE_NEEDS_SINGLE_REGISTERED_BOOK"
        elif not slots[0]["registered"]:
            status = "SOURCE_NOT_REGISTERED"
        elif slots[0]["status"] in ("SOURCE_DATASET_INVALID", "SOURCE_DATASET_MISSING"):
            status = "SOURCE_DATASET_INVALID"
        elif page > slots[0]["total_pages"]:
            status = "PAGE_OUTSIDE_SOURCE_PDF"
        elif page in slots[0]["missing_pages"]:
            status = "PAGE_NOT_PROCESSED"
        else:
            status = "PAGE_IN_REGISTERED_DATASET"
    return {
        "status": status,
        "grade": grade, "volume": volume, "page": page,
        "complete": not bad,
        "registered_books": sum(s["registered"] for s in slots),
        "configured_slots": len(slots),
        **({"registered_books_by_volume": {
            str(s["volume"]): {
                "source_sha256": s["source_sha256"], "total_pages": s["total_pages"],
            } for s in slots if s["registered"]
        }} if grade is not None else {}),
        "unregistered_volumes": [
            {"grade": s["grade"], "volume": s["volume"]}
            for s in slots if not s["registered"]
        ],
        "source_qualifier": "ONLY_REGISTERED_AND_PROCESSED_SOURCE_DATA",
        "absence_policy": "NOT_OBSERVED_IN_REGISTERED_SOURCES",
    }


@lru_cache(maxsize=8)
def _cached_report(inventory_hash: str, dataset_versions: tuple) -> dict:
    return build_source_coverage()


def current_coverage() -> dict:
    """Cached until source manifest or an official dataset file changes."""
    official = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    versions = []
    for item in official["sources"]:
        p = ROOT / "data/datasets" / item["dataset_id"] / "dataset.json"
        st = p.stat() if p.exists() else None
        versions.append((item["dataset_id"], st.st_size if st else None,
                         st.st_mtime_ns if st else None))
    return _cached_report(_digest(OFFICIAL), tuple(versions))
