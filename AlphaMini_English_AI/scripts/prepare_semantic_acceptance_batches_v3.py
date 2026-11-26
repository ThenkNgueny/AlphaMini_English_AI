"""Source-pinned review batches for Identity, Word Sense and independent Gold QA.

Creates strictly read-only REVIEW AIDS from the exact current Dataset JSON and
the existing CSV/QA queues. Never approves, edits, assigns a human reviewer,
creates a WordSense ID, invents a Vietnamese meaning, or writes Fuseki. OCR
unit headings and source-provided POS are marked as hints, not evidence of
semantic identity. Human reviewers must still inspect ORIGINAL PDF pages.

Usage:
  .venv/Scripts/python.exe -m scripts.prepare_semantic_acceptance_batches_v3
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from scripts.review_identity_collisions_v3 import expected_collisions
from scripts.review_word_senses_v3 import expected_rows
from scripts.semantic_acceptance_readiness_v3 import _gold_draft_audit, _identity_key
from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256

REPORT_ROOT = Path("data/reports")
IDENTITY = REPORT_ROOT / "v3_identity_collision_review.csv"
SENSE = REPORT_ROOT / "v3_word_sense_review.csv"
QA = REPORT_ROOT / "v3_qa_multi_intent_review_draft.json"
DATASETS = Path("data/datasets")
UNIT_RE = re.compile(r"\bUnit\s+(\d{1,2})\b", re.I)
SOURCE_POS = re.compile(r"\(\s*(n|v|adj|adv|prep|pron|det|num)\s*\)", re.I)


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _source_index(dataset_root: Path = DATASETS) -> dict[str, dict]:
    result = {}
    catalogue = build_collections(datasets_root=dataset_root)
    for group in catalogue["collections"]:
        for child in group["children"]:
            folder = dataset_root / child["dataset_id"]
            key = validate_disk_dataset(folder)
            if key.sha256 != child["source_sha256"]:
                raise ValueError("Catalogue/Dataset physical SHA mismatch")
            source = json.loads((folder / "dataset.json").read_text(encoding="utf-8"))
            blocks = {}
            pages = {}
            unit_hint = None
            for page in sorted(source["pages"], key=lambda p: p["page_number"]):
                number = int(page["page_number"])
                pages[number] = page
                page_unit = unit_hint
                for i, block in enumerate(page["blocks"]):
                    sentence = str(block.get("normalized_text") or "")
                    # A heading is a *hint* only, never a trusted source graph
                    # identity or a reason for a semantic merge.
                    if block.get("content_type") == "heading":
                        m = UNIT_RE.search(sentence)
                        if m:
                            page_unit = int(m.group(1))
                    bid = block["block_id"]
                    if bid in blocks:
                        raise ValueError("Duplicate SourceBlock ID in Dataset")
                    blocks[bid] = (number, i, block, page["blocks"])
                unit_hint = page_unit
                page["_unit_hint"] = page_unit
            result[key.sha256] = {
                "dataset_id": child["dataset_id"],
                "grade": group["grade"], "volume": child["volume"],
                "pages": pages, "blocks": blocks,
                "source_filename": source.get("source_filename"),
            }
    if len(result) != 8:
        raise ValueError("Expected exactly eight physical Global Success PDFs")
    return result


def _context(source: dict, block_id: str) -> dict:
    found = source["blocks"].get(block_id)
    if not found:
        raise ValueError("Stale or missing physical SourceBlock: " + block_id)
    number, i, block, page_blocks = found
    def label(index: int) -> str | None:
        if 0 <= index < len(page_blocks):
            return str(page_blocks[index].get("normalized_text") or "")
        return None
    return {
        "block_id": block_id, "pdf_page": number,
        "source_content_type": block.get("content_type"),
        "ocr_text": label(i),
        "raw_source_text": str(block.get("raw_text") or ""),
        "previous_block": label(i-1),
        "next_block": label(i+1),
        "ocr_unit_hint_unverified": source["pages"][number].get("_unit_hint"),
    }


def _identity_kind(candidate: str) -> str:
    parts = candidate.split("-", 2)
    return parts[1] if len(parts) >= 3 and parts[0] == "GS" else "OTHER"


def _source_pos_hint(form: str, raw: str) -> str | None:
    # Hint only when explicitly annotated IN THE SAME ROW as the headword,
    # e.g. "medicine (n)"; do not read a POS label from the next entry.
    source = raw.strip()
    if not source.casefold().startswith(form.strip().casefold()):
        return None
    tail = source[len(form.strip()):]
    m = SOURCE_POS.match(tail.lstrip())
    return m.group(1).casefold() if m else None


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".pending")
    with pending.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    pending.replace(path)


def create_batches(
    *,
    identity: Path = IDENTITY, sense: Path = SENSE, qa: Path = QA,
    datasets_root: Path = DATASETS, output_root: Path = REPORT_ROOT,
) -> dict:
    sources = _source_index(datasets_root)
    collision_expected = expected_collisions()
    sense_expected = expected_rows()
    irows = _read_csv(identity)
    srows = _read_csv(sense)
    draft = json.loads(qa.read_text(encoding="utf-8"))
    qa_audit = _gold_draft_audit(draft, build_collections(datasets_root=datasets_root))
    if qa_audit["source_grounding_issues"]:
        raise ValueError("QA candidate citations changed or invalid")
    if len(irows) != len(collision_expected) or len(srows) != len(sense_expected):
        raise ValueError("Semantic review queue size changed/stale")
    ioutput, soutput, qoutput = [], [], []
    identity_kinds = Counter()
    identity_scope = Counter()
    sense_shared = defaultdict(set)
    for row in srows:
        sense_shared[row["normalized_form"]].add(row["source_sha256"])
    for row in irows:
        signature = _identity_key(row)
        expected = collision_expected.get(signature)
        if expected is None or any(row.get(k) != v for k, v in expected.items()):
            raise ValueError("Stale identity review evidence: " + signature)
        if row["original_decision"] != "UNKNOWN":
            continue
        source = sources[row["source_sha256"]]
        first = _context(source, row["first_block_id"])
        second = _context(source, row["block_id"])
        if (first["pdf_page"] != int(row["first_page_number"])
                or second["pdf_page"] != int(row["page_number"])):
            raise ValueError("Stale identity page provenance: " + signature)
        kind = _identity_kind(row["candidate_key"])
        same_page = first["pdf_page"] == second["pdf_page"]
        weak = any(len((entry["ocr_text"] or "").strip()) < 4 or
                   entry["source_content_type"] == "needs_review"
                   for entry in (first, second))
        priority = ("P0_SAME_PAGE_AMBIGUITY" if same_page else
                    "P1_WEAK_OCR_CONTEXT" if weak else
                    "P2_CROSS_PAGE_REPEAT")
        identity_kinds[kind] += 1
        identity_scope[priority] += 1
        ioutput.append({
            "review_key": signature,
            "source_sha256": row["source_sha256"],
            "dataset_id": row["dataset_id"],
            "grade": source["grade"], "volume": source["volume"],
            "candidate_key": row["candidate_key"], "entity_kind": kind,
            "priority": priority,
            "first": first, "second": second,
            "first_source_text_recorded": row["first_source_text"],
            "second_source_text_recorded": row["second_source_text"],
            "original_evidence_sha256": row["evidence_sha256"],
            "structural_observation": "DISTINCT_SOURCEBLOCK_OCCURRENCES",
            "semantic_identity_proposal": "REVIEW_REQUIRED_NOT_AUTOMATICALLY_SAME",
            "human_review_status": row["review_status"],
            "original_pdf_review_required": True,
        })
    if len(ioutput) != 678:
        raise ValueError(f"Expected 678 UNKNOWN cases, found {len(ioutput)}")

    word_pos_hints = Counter()
    for row in srows:
        expected = sense_expected.get(row["evidence_id"])
        if expected is None or any(row.get(k) != v for k, v in expected.items()):
            raise ValueError("Stale lexical source evidence: " + row["evidence_id"])
        source = sources[row["source_sha256"]]
        context = _context(source, row["block_id"])
        if context["pdf_page"] != int(row["page"]):
            raise ValueError("WordSense has wrong source page")
        hint = _source_pos_hint(row["form"], context["ocr_text"] or "")
        if hint:
            word_pos_hints[hint] += 1
        shared = len(sense_shared[row["normalized_form"]]) > 1
        soutput.append({
            "evidence_id": row["evidence_id"],
            "source_sha256": row["source_sha256"],
            "grade": row["grade"], "volume": row["volume"],
            "form": row["form"], "normalized_form": row["normalized_form"],
            "lexical_form_group": hashlib.sha256(
                row["normalized_form"].encode("utf-8")).hexdigest()[:20],
            "shared_across_pdf_sources": shared,
            "source_pdf_count_for_form": len(sense_shared[row["normalized_form"]]),
            "source_block": context,
            "source_pos_hint_unverified": hint,
            "pos_requires_source_review": True,
            "meaning_vi_requires_source_review": True,
            "meaning_vi_reviewed": None,
            "sense_id_reviewed": row.get("sense_id") or None,
            "human_review_status": row["review_status"],
            "priority": "P0_SHARED_FORM_POTENTIAL_POLYSEMY" if shared else
                        "P1_SINGLE_SOURCE_FORM",
            "original_pdf_review_required": True,
        })
    if len(soutput) != 2751:
        raise ValueError("Expected 2751 lexical occurrences")

    qflags = Counter()
    for case in draft["cases"]:
        source = sources[case["source_sha256"]]
        source_blocks = [
            _context(source, bid) for bid in case.get("source_block_ids") or []
        ]
        flags = []
        if case.get("expected_empty") is not True and case["page"] <= 6:
            flags.append("FRONT_MATTER_PDF_REVIEW")
        for block in source_blocks:
            text = (block["ocr_text"] or "").strip()
            if len(text) < 8:
                flags.append("SHORT_OCR_FRAGMENT")
            if block["source_content_type"] == "needs_review":
                flags.append("SOURCE_BLOCK_NEEDS_REVIEW")
        if case.get("expected_empty") is True:
            flags.append("VERIFY_NEGATIVE_QUESTION_BASIS")
        flags = sorted(set(flags))
        qflags.update(flags)
        qoutput.append({
            "qa_id": case["id"], "question": case["question"],
            "language": case["language"], "intent": case["intent"],
            "grade": case["grade"], "volume": case["volume"],
            "pdf_page": case["page"], "source_sha256": case["source_sha256"],
            "dataset_id": case["dataset_id"], "page_sha256": case.get("page_sha256"),
            "source_blocks": source_blocks,
            "expected_answer_fragments_to_check": case.get("expected_text") or [],
            "expected_empty": case["expected_empty"],
            "issues_to_review": flags,
            "priority": ("P0_CHECK_PDF_BEFORE_GOLD" if flags else
                         "P1_INDEPENDENT_PDF_REVIEW"),
            "human_review_status": case["review_status"],
            "original_pdf_review_required": True,
            "automatically_approved": False,
        })
    if len(qoutput) != len(draft["cases"]):
        raise ValueError("Incomplete QA batch")
    ioutput.sort(key=lambda x: (
        x["priority"], x["grade"], x["volume"], x["candidate_key"],
        x["first"]["pdf_page"], x["second"]["pdf_page"]))
    soutput.sort(key=lambda x: (
        x["priority"], x["normalized_form"], x["grade"],
        x["volume"], x["source_block"]["pdf_page"]))
    qoutput.sort(key=lambda x: (
        x["priority"], x["grade"], x["volume"], x["pdf_page"],
        x["qa_id"]))
    output_root.mkdir(parents=True, exist_ok=True)
    files = {
        "identity": output_root / "identity_678_source_review_batch_20261112.jsonl",
        "word_sense": output_root / "word_sense_2751_source_review_batch_20261112.jsonl",
        "gold_qa": output_root / "gold_qa_288_pdf_review_batch_20261112.jsonl",
    }
    for kind, path in files.items():
        _write_jsonl(path, {"identity": ioutput, "word_sense": soutput,
                            "gold_qa": qoutput}[kind])
    summary = {
        "status": "EVIDENCE_PREPARED_HUMAN_APPROVAL_PENDING",
        "source_pdf_count": len(sources),
        "identity": {
            "pending": len(ioutput),
            "by_entity_kind": dict(identity_kinds),
            "by_priority": dict(identity_scope),
        },
        "word_sense": {
            "pending": len(soutput),
            "shared_across_pdf_count": sum(x["shared_across_pdf_sources"] for x in soutput),
            "source_pos_hints_unverified": dict(word_pos_hints),
        },
        "gold_qa": {
            "candidate_count": len(qoutput),
            "review_flags": dict(qflags),
            "source_grounding_issues": len(qa_audit["source_grounding_issues"]),
            "approved_independently": sum(x["human_review_status"] == "APPROVED" for x in qoutput),
        },
        "artifacts": {k: {"path": str(p), "sha256": file_sha256(p)}
                      for k, p in files.items()},
        "source_csv_sha256": {
            "identity": file_sha256(identity),
            "word_sense": file_sha256(sense),
            "qa_draft": file_sha256(qa),
        },
        "annotations_changed": False,
        "gold_generated": False,
        "fuseki_modified": False,
        "note": "All OCR details are evidence hints; independent source PDF review and approval remain necessary.",
    }
    manifest = output_root / "source_pinned_acceptance_review_batches_20261112.json"
    pending = manifest.with_suffix(".json.pending")
    pending.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    pending.replace(manifest)
    return summary


def main() -> int:
    result = create_batches()
    print(json.dumps({
        "status": result["status"],
        "identity": result["identity"],
        "word_sense": result["word_sense"],
        "gold_qa": result["gold_qa"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
