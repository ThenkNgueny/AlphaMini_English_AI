"""Read-only, evidence-pinned readiness audit for the three true v3 blockers.

The checker NEVER approves identities, assigns POS or Word Sense, promotes
source data, makes a Gold dataset, starts Fuseki, or modifies the source CSV.
It checks ALL review rows against the current eight PDF SHA Dataset/RDF
revisions and reports exactly what remains for independent human review.

Usage:
  .venv/Scripts/python.exe -m scripts.semantic_acceptance_readiness_v3
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from scripts.acceptance_v3 import assess
from scripts.review_identity_collisions_v3 import expected_collisions
from scripts.review_word_senses_v3 import expected_rows
from src.ingestion.grade_collections import build_collections
from src.kb.incremental_v3 import file_sha256


DEFAULT_IDENTITY = Path("data/reports/v3_identity_collision_review.csv")
DEFAULT_SENSES = Path("data/reports/v3_word_sense_review.csv")
DEFAULT_QA = Path("data/reports/v3_qa_multi_intent_review_draft.json")
SOURCE_DIR = Path("data/datasets")


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Missing review CSV header: " + str(path))
        return list(reader)


def _identity_key(row: dict) -> str:
    return hashlib.sha256((
        row["source_sha256"] + "|" + row["first_block_id"] + "|" +
        row["block_id"] + "|" + row["candidate_key"]
    ).encode("utf-8")).hexdigest()


def review_integrity(identity_rows: list[dict],
                     identity_expected: dict[str, dict],
                     lexical_rows: list[dict],
                     lexical_expected: dict[str, dict]) -> dict:
    """Verify immutable source fields; no reviewer decision is fabricated."""
    errors = []
    seen = set()
    approved_identity = 0
    pending_identity = 0
    no_match = 0
    by_pdf = defaultdict(lambda: Counter())
    def reviewer_is_independent(row: dict) -> bool:
        reviewer = (row.get("reviewer") or "").strip()
        return (len(reviewer) >= 3 and reviewer.casefold() not in
                {"ai", "gpt", "llm", "auto", "automated", "pending", "generated"}
                and len((row.get("review_note") or "").strip()) >= 10)

    for row in identity_rows:
        key = _identity_key(row)
        expected = identity_expected.get(key)
        if key in seen or expected is None:
            errors.append("Identity collision key missing/duplicate: " + key)
            continue
        seen.add(key)
        if any(row.get(k) != v for k, v in expected.items()):
            errors.append("Identity source evidence changed: " + key)
            continue
        pdf = row["source_sha256"]
        if row["original_decision"] == "UNKNOWN":
            if (row.get("review_status") == "APPROVED"
                    and reviewer_is_independent(row)
                    and row.get("reviewed_decision") == "KEEP_DISTINCT_OCCURRENCES"):
                approved_identity += 1
                by_pdf[pdf]["reviewed_unknown"] += 1
            else:
                pending_identity += 1
                by_pdf[pdf]["pending_unknown"] += 1
        else:
            no_match += 1
            by_pdf[pdf]["already_no_match"] += 1
    if seen != set(identity_expected):
        errors.append("Identity queue incomplete: " +
                      str(len(set(identity_expected) - seen)) + " keys absent")

    lex_seen = set()
    approved_senses = 0
    pending_senses = 0
    shared_words = defaultdict(set)
    by_grade = defaultdict(lambda: Counter())
    for row in lexical_rows:
        evidence = row["evidence_id"]
        reference = lexical_expected.get(evidence)
        if evidence in lex_seen or reference is None:
            errors.append("Lexical evidence key missing/duplicate: " + evidence)
            continue
        lex_seen.add(evidence)
        if any(row.get(k) != v for k, v in reference.items()):
            errors.append("Lexical source evidence changed: " + evidence)
            continue
        shared_words[row["normalized_form"]].add(row["dataset_id"])
        grade = row["grade"]
        by_grade[grade]["occurrences"] += 1
        if (row.get("review_status") == "APPROVED"
                and reviewer_is_independent(row)
                and (row.get("pos") or "").strip()
                and len((row.get("sense_id") or "").strip()) >= 3):
            approved_senses += 1
            by_grade[grade]["approved"] += 1
        else:
            pending_senses += 1
            by_grade[grade]["pending"] += 1
    if lex_seen != set(lexical_expected):
        errors.append("WordSense queue incomplete: " +
                      str(len(set(lexical_expected) - lex_seen)) + " keys absent")
    return {
        "identity": {
            "all_collisions": len(identity_expected),
            "unknown_pending": pending_identity,
            "unknown_approved_labelled": approved_identity,
            "no_match_already_structurally_distinct": no_match,
            "by_pdf": {key: dict(value) for key, value in sorted(by_pdf.items())},
        },
        "word_sense": {
            "total_source_occurrences": len(lexical_expected),
            "pending": pending_senses,
            "approved_labelled": approved_senses,
            "forms_shared_across_sources": sum(len(datasets) > 1 for datasets in shared_words.values()),
            "by_grade": {str(g): dict(value) for g, value in sorted(by_grade.items())},
        },
        "source_evidence_integrity_errors": errors,
    }


def _gold_draft_audit(draft: dict, catalogue: dict) -> dict:
    candidates = draft.get("cases", [])
    sources = {}
    for group in catalogue["collections"]:
        for b in group["children"]:
            sources[b["source_sha256"]] = (
                group["grade"], b["volume"], b["dataset_id"]
            )
    cache = {}
    issues = []
    review = Counter()
    lang = Counter()
    intents = Counter()
    books = set()
    negative = 0
    front_matter = []
    for case in candidates:
        cid = case.get("id", "MISSING_ID")
        sha = case.get("source_sha256")
        src = sources.get(sha)
        if (case.get("review_status") == "APPROVED"
                and not (len((case.get("reviewer") or "").strip()) >= 3
                         and len((case.get("review_note") or "").strip()) >= 10)):
            issues.append(cid + ":UNJUSTIFIED_APPROVAL")
        review[case.get("review_status", "MISSING")] += 1
        lang[case.get("language", "MISSING")] += 1
        intents[case.get("intent", "MISSING")] += 1
        negative += case.get("expected_empty") is True
        if src is None:
            issues.append(cid + ":UNKNOWN_SOURCE")
            continue
        grade, volume, dsid = src
        books.add(sha)
        if (case.get("grade"), case.get("volume"), case.get("dataset_id")) != (
            grade, volume, dsid
        ):
            issues.append(cid + ":WRONG_GRADE_VOLUME_DATASET")
            continue
        if sha not in cache:
            srcpath = SOURCE_DIR / dsid / "dataset.json"
            data = json.loads(srcpath.read_text(encoding="utf-8"))
            cache[sha] = (
                data, {p["page_number"]: p for p in data["pages"]}
            )
        data, pages = cache[sha]
        number = case.get("page")
        if type(number) is not int or number < 1:
            issues.append(cid + ":BAD_PAGE")
            continue
        # Page 1-6 may be credits, publisher notes, characters or a book
        # map. A real OCR block is not automatically a good learning QA item.
        # Only independent original-PDF review may approve such a case.
        if number <= 6 and case.get("expected_empty") is not True:
            front_matter.append(cid)
        if case.get("expected_empty") is True:
            if number <= data["total_pages"] or case.get("source_block_ids"):
                issues.append(cid + ":UNVERIFIABLE_NEGATIVE")
            continue
        page = pages.get(number)
        if not page:
            issues.append(cid + ":MISSING_SOURCE_PAGE")
            continue
        page_hash = hashlib.sha256(json.dumps(
            page, ensure_ascii=False, sort_keys=True,
        ).encode("utf-8")).hexdigest()
        if case.get("page_sha256") != page_hash:
            issues.append(cid + ":STALE_PAGE")
        available = {
            b["block_id"]: str(b.get("normalized_text") or "")
            for b in page["blocks"]
        }
        evidence = case.get("source_block_ids") or []
        expected = case.get("expected_text") or []
        if not evidence or any(bid not in available for bid in evidence):
            issues.append(cid + ":BAD_SOURCE_BLOCK")
        elif not expected or not any(
            str(text).strip().casefold() in available[bid].casefold()
            for bid in evidence for text in expected
        ):
            issues.append(cid + ":EXPECTED_NOT_IN_SOURCE_BLOCK")
    if len({c.get("id") for c in candidates}) != len(candidates):
        issues.append("DUPLICATED_CASE_IDS")
    if len({c.get("question") for c in candidates}) != len(candidates):
        issues.append("DUPLICATED_QUESTIONS")
    return {
        "draft_status": draft.get("status"),
        "candidate_count": len(candidates),
        "review_states": dict(review),
        "languages": dict(lang),
        "intents": dict(intents),
        "negative_examples": negative,
        "front_matter_candidates_needing_pdf_review": len(front_matter),
        "front_matter_sample_ids": front_matter[:25],
        "sources_represented": len(books),
        "expected_sources": len(sources),
        "source_grounding_issues": issues,
        "approved_independent_gold_path": "data/gold/v3_qa_gold.json",
    }


def readiness(
    identity_csv: Path = DEFAULT_IDENTITY,
    sense_csv: Path = DEFAULT_SENSES,
    draft_path: Path = DEFAULT_QA,
) -> dict:
    expected_identity = expected_collisions()
    expected_lexical = expected_rows()
    rows = review_integrity(
        _rows(identity_csv), expected_identity, _rows(sense_csv),
        expected_lexical,
    )
    catalogue = build_collections()
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    qa = _gold_draft_audit(draft, catalogue)
    if rows["source_evidence_integrity_errors"]:
        raise ValueError("Review queues no longer source-grounded: " +
                         repr(rows["source_evidence_integrity_errors"][:6]))
    if qa["source_grounding_issues"]:
        raise ValueError("QA draft contains invalid source evidence: " +
                         repr(qa["source_grounding_issues"][:6]))
    current = assess()
    return {
        "status": "READY_FOR_INDEPENDENT_REVIEW_NOT_ACCEPTED",
        "acceptance_status": current["acceptance_status"],
        "source_pdfs": current["source_pdfs"],
        "source_pages_validated": current["processed_pages_validated"],
        **rows, "gold_qa": qa,
        "review_queue_sha256": {
            "identity": file_sha256(identity_csv),
            "word_sense": file_sha256(sense_csv),
            "qa_draft": file_sha256(draft_path),
        },
        "blocking_reasons": current["blocking_reasons"],
        "review_commands": {
            "identity": ".venv/Scripts/python.exe -m scripts.semantic_review_session_v3 --kind identity --next --with-source",
            "word_sense": ".venv/Scripts/python.exe -m scripts.semantic_review_session_v3 --kind word-sense --next --with-source",
            "gold": ".venv/Scripts/python.exe -m scripts.review_qa_gold_v3 --next --with-source",
            "reviewed_rdf_publish": ".venv/Scripts/python.exe -m scripts.publish_reviewed_semantic_primary_v3",
            "gold_evaluation": ".venv/Scripts/python.exe -m scripts.qa_gold_acceptance_v3",
            "final_acceptance": ".venv/Scripts/python.exe -m scripts.acceptance_v3",
        },
        "approval_created_automatically": False,
        "production_modified": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path("data/reports/semantic_acceptance_readiness_20261112.json"))
    args = parser.parse_args()
    outcome = readiness()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(outcome, ensure_ascii=False, indent=2) +
                           "\n", encoding="utf-8")
    print(json.dumps({
        "status": outcome["status"],
        "acceptance_status": outcome["acceptance_status"],
        "identity": outcome["identity"],
        "word_sense": {
            k: v for k, v in outcome["word_sense"].items() if k != "by_grade"
        },
        "gold_qa": {
            k: v for k, v in outcome["gold_qa"].items()
            if k not in ("source_grounding_issues",)
        },
        "source_evidence_integrity_errors": len(outcome["source_evidence_integrity_errors"]),
        "output": str(args.output),
    }, ensure_ascii=False))
    return 0 if not outcome["source_evidence_integrity_errors"] and not outcome["gold_qa"]["source_grounding_issues"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
