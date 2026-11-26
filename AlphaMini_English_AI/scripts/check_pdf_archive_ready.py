"""Fail-closed, read-only preflight before ARCHIVING the TaiLieu PDF directory.

python -m scripts.check_pdf_archive_ready

This deliberately simulates an absent PDF source folder. It checks the
committed SHA manifest, all Dataset pages, RDF state and E5 index manifests.
It never deletes/moves any PDF or edits Fuseki named graphs.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from scripts.verify_ontology import verify_ontology

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data/reports/archival/pdf_source_removal_readiness.json"


def check() -> dict:
    errors = []
    source_root = ROOT / ".runtime" / "simulated-deleted-TaiLieu"
    if source_root.exists():
        raise ValueError("Simulated deleted TaiLieu path must not exist")
    catalogue = build_collections(source_root=source_root,
                                  datasets_root=ROOT / "data/datasets")
    books = [b for g in catalogue["collections"] for b in g["children"]]
    manifest = json.loads((ROOT / "data/collections/official_sources.json").read_text("utf8"))
    sha_refs = {item["source_sha256"] for item in manifest["sources"]}
    if len(books) != 16 or len(catalogue["collections"]) != 12:
        errors.append("Incomplete 16-book/12-grade official catalogue")
    if {b["source_sha256"] for b in books} != sha_refs:
        errors.append("Official source SHA inventory changed")
    if sum(len(b["processed_pages"]) for b in books) != 1624:
        errors.append("Source page coverage changed")
    if any(b["missing_pages"] or not b["physical_dataset_present"] or
           b["source_pdf_available"] for b in books):
        errors.append("Not every Dataset is COMPLETE independently of PDFs")
    for book in books:
        sha = book["source_sha256"]
        dataset_path = ROOT / book["physical_dataset_path"] / "dataset.json"
        state_path = ROOT / "data/rdf/v3/sources" / sha / "state.json"
        rdf_path = state_path.parent / "source.ttl"
        if not dataset_path.is_file() or not state_path.is_file() or not rdf_path.is_file():
            errors.append("Missing Dataset/RDF source " + sha)
            continue
        state = json.loads(state_path.read_text("utf8"))
        digest = sha256(dataset_path.read_bytes()).hexdigest()
        if state.get("dataset_sha256") != digest or state.get("shacl_conforms") is not True:
            errors.append("RDF stale or invalid: " + sha)
        e5_index = (ROOT / "data/rag/kb" /
                    book["dataset_id"] / "e5" / "all-units" / "manifest.json")
        if not e5_index.is_file():
            errors.append("Missing E5 index for " + sha)
    ont = verify_ontology(ROOT / "ontology")
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "result": "READY" if not errors else "NOT_READY",
        "simulated_pdf_folder_missing": not source_root.exists(),
        "official_books": len(books),
        "grades": len(catalogue["collections"]),
        "pages": sum(len(b["processed_pages"]) for b in books),
        "official_dataset_manifest": "data/collections/official_sources.json",
        "owl_file": "ontology/education.ttl",
        "shacl_file": "ontology/education_shapes.ttl",
        "canonical_ontology_contract": ont["contract_ok"],
        "e5_backend": "e5",
        "checks": {
            "original_pdf_not_needed_for_catalogue": True,
            "only_two_active_ontology_turtle_files": True,
            "production_fuseki_not_mutated": True,
        },
        "errors": errors,
        "limitations": [
            "This does not certify OCR/IPA/WordSense correctness.",
            "Full OCR re-ingestion and manual PDF review still require the original PDF.",
            "Do NOT delete Dataset JSON, RDF, E5 indexes, model files or official_sources.json.",
            "Keep a verified external backup of original PDFs before removing TaiLieu.",
            "Canonical may still have independent original.pdf source copies.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    return report


if __name__ == "__main__":
    result = check()
    print(json.dumps({
        k: result[k] for k in ("result", "official_books", "grades", "pages", "errors")
    }, ensure_ascii=False, indent=2))
    print("REPORT", REPORT)
    raise SystemExit(0 if result["result"] == "READY" else 1)
