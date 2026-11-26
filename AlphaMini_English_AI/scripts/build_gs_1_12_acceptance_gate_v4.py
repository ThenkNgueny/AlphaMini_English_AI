"""Non-claiming acceptance gate for all 12 Global Success grades.

Only trust validated on-disk reports. Full semantic/OCR sign-off requires
separate source-image human decisions; never infer acceptance from SHACL.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections

ROOT = Path("data/reports")
OUT = ROOT / "gs_1_12_acceptance_gate_v4.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run() -> dict:
    catalogue = build_collections()
    all_sources = [(group["grade"], child["volume"], child)
                   for group in catalogue["collections"]
                   for child in group["children"]]
    assert len(all_sources) == 16, "Expected 16 genuine PDF sources"
    live_graphs = _load(ROOT / "gs_1_12_rdf_relations_acceptance_v4.json")
    upper = _load(ROOT / "grade6_12_verified_unit_chapters_v4.json")
    ocr = _load(ROOT / "gs_6_12_ocr_audit" / "summary.json")
    linking = _load(ROOT / "gs_1_12_pos_wordsense_evidence_review.json")
    listed = _load(ROOT / "global_success_chat_acceptance_1_12.json")
    profiled = _load(ROOT / "gs_1_12_all_units_qa_acceptance.json")
    page_grammar = _load(ROOT / "global_success_grammar_page_acceptance_1_12.json")

    section_stats = []
    for grade, volume, source in all_sources:
        if grade <= 5:
            continue
        state = _load(Path("data/rdf/v3/sources") /
                      source["source_sha256"] / "state.json")
        sec = state.get("upper_grade_unit_sections") or {}
        section_stats.append({
            "grade": grade, "volume": volume,
            "verified_chapters": sec.get("confirmed_unit_starts", 0),
            "mapped_sections": sec.get("mapped_sections", 0),
            "unresolved_section_candidates": sec.get("unresolved_sections", 0),
            "index_only_ignored": sec.get("index_only_unit_numbers", []),
            "excluded_non_section_labels": sec.get("excluded_non_unit_section_labels", 0),
        })

    counts = live_graphs["counts"]
    baseline = {
        "rdf_live_source_graphs": counts["source_book_graphs"] == 16,
        "rdf_source_pages_complete": counts["source_pages"] == 1624,
        "rdf_source_blocks_complete": counts["source_blocks"] == 89088,
        "rdf_no_dangling_page_links": counts["orphan_source_blocks"] == 0,
        "rdf_no_dangling_section_links": counts["unit_sections_missing_source_fk"] == 0,
        "rdf_linked_16_books": counts["book_catalogue_links"] == 16,
        "rdf_live_checks_passed": live_graphs["status"] == "PASS",
        "source_unit_chapter_count": sum(s["verified_chapters"] for s in section_stats) == 78,
        "source_unit_section_no_orphans": all(
            s["unresolved_section_candidates"] == 0 for s in section_stats),
        "chat_grade_smoke_passed": listed["status"] == "PASS_ALL" and listed["passed"] == 48,
        "all_unit_profiles_passed": profiled["tested"] == profiled["passed"] == 170,
        "grammar_page_smoke_passed": page_grammar["status"] == "PASS_ALL"
            and page_grammar["passed"] == 34,
        "lexical_snapshot_16_sources": linking["source_datasets"] == 16,
        "lexical_no_unproven_same_as": linking["no_auto_sameas"] is True,
    }
    manual = {
        "pdf_scanned_ocr_text_reviewed": False,
        "ocr_review_candidates_remaining": ocr["manual_review_candidates"],
        "word_sense_certified": bool(linking["word_sense_certified"]),
        "semantic_shared_forms_for_review": linking["shared_forms"],
        "printed_glossary_proof_forms": linking["forms_with_glossary_source_proof"],
        "explicit_source_pos_candidate_forms": linking["forms_with_printed_pos_candidates"],
        "human_checked_glossary_forms": linking["forms_with_human_checked_glossary"],
    }
    status = (
        "AUTOMATED_INTEGRATION_PASS_MANUAL_SEMANTIC_OCR_REVIEW_REQUIRED"
        if all(baseline.values())
        else "AUTOMATED_ACCEPTANCE_FAILED"
    )
    report = {
        "status": status,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "sources": len(all_sources),
        "grades": len(catalogue["collections"]),
        "chapters_verified": sum(s["verified_chapters"] for s in section_stats),
        "source_sections_verified": sum(s["mapped_sections"] for s in section_stats),
        "structural_checks": baseline,
        "manual_quality_gates": manual,
        "per_book_sections": section_stats,
        "data_integrity": counts,
        "source_reports": [
            str(ROOT / "gs_1_12_rdf_relations_acceptance_v4.json"),
            str(ROOT / "grade6_12_verified_unit_chapters_v4.json"),
            str(ROOT / "gs_6_12_ocr_audit" / "summary.json"),
            str(ROOT / "gs_1_12_pos_wordsense_evidence_review.json"),
            str(ROOT / "gs_1_12_all_units_qa_acceptance.json"),
            str(ROOT / "global_success_chat_acceptance_1_12.json"),
        ],
        "critical_disclaimer": (
            "SHACL and SourceBlock provenance establish structural integrity "
            "but do not prove OCR spelling correctness, WordSense equivalence "
            "or teacher approval. INDEX_ONLY resources are not instructional Units."
        ),
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print("ACCEPTANCE_GATE", status, "chapters", report["chapters_verified"],
          "section_links", report["source_sections_verified"],
          "OCR_REVIEW", manual["ocr_review_candidates_remaining"],
          "SENSE_REVIEW", manual["semantic_shared_forms_for_review"],
          flush=True)
    if not all(baseline.values()):
        raise RuntimeError("One or more structural or Chat acceptance gates failed")
    return report


if __name__ == "__main__":
    run()
