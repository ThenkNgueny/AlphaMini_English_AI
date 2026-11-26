"""Paired CQ ablation: compare KB-only, RAG-only, and KB+RAG on identical cases.

This checks limited machine proxies, NOT teacher-reviewed semantic accuracy.
Do not claim an ontology improvement solely from these automated results.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data/reports/qa/competency_ablation_v1.json"



def _eligible_silver_success(row: dict, proxy: bool | None) -> bool:
    """A recognized domain abstention is not an API failure.

    'glossary_entry_not_verified' means the Gold reference lacks approved IPA/
    meaning, not that the server crashed. It is valid ONLY if the independent
    rubric also judged the explicit non-fabrication response PASS.
    """
    if proxy is not True or row.get("source_ok") is not True:
        return False
    if (row.get("expected_kind") == "LEXICAL_MEANING_IPA_REVIEW_REQUIRED"
        and row.get("error") == "glossary_entry_not_verified"):
        return row.get("verdict") == "PASS"
    return row.get("http_or_query_ok") is True


def compare(left: dict, right: dict) -> dict:
    for item in (left, right):
        if item.get("status") != "SILVER_MACHINE_ONLY_NOT_GOLD":
            raise ValueError("HUMAN_GOLD_NOT_A_MACHINE_ABLATION")
        if item.get("ollama_enabled") is not False:
            raise ValueError("NONDETERMINISTIC_GENERATOR_NOT_CONTROLLED")
        if item.get("mode") not in ("kb", "rag", "hybrid"):
            raise ValueError("BENCHMARK_MODE_NOT_PINNED")
    if left.get("rubric_version") != right.get("rubric_version"):
        raise ValueError("MISMATCHED_SCORING_RUBRIC_VERSIONS")
    for field in ("fixture_sha256", "coverage_inventory_sha256", "source_inventory"):
        if not left.get(field) or left[field] != right.get(field):
            raise ValueError("FIXTURE_OR_SOURCE_INVENTORY_CHANGED:" + field)
    for field in ("rubric_code_sha256", "selected_cases_sha256",
                  "local_source_dataset_snapshot_sha256", "sample_strategy",
                  "configured_grade_volume_policy_sha256"):
        if left.get(field) != right.get(field):
            raise ValueError("EXPERIMENT_PIN_CHANGED:" + field)
        # New balanced Silver runs must pin the evaluator implementation,
        # exact sample and local Dataset snapshot; legacy reports retain
        # their old weaker interpretation without claiming a strict lock.
        if left.get("sample_strategy") == "stratified_balanced" and not left.get(field):
            raise ValueError("EXPERIMENT_PIN_MISSING:" + field)
    a = {r["id"]: r for r in left["cases"]}
    b = {r["id"]: r for r in right["cases"]}
    if not a or set(a) != set(b) or len(a) != len(left["cases"]) or len(b) != len(right["cases"]):
        raise ValueError("PAIRED_CASE_SET_MISMATCH")
    scored = []
    unscored = []
    improved = []
    regressed = []
    by_cq: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    by_lang: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    by_measure: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    issues = []
    for ident in sorted(a):
        old, new = a[ident], b[ident]
        if (not old.get("evidence_signature") or
                old["evidence_signature"] != new.get("evidence_signature") or
                old.get("cq_id") != new.get("cq_id") or
                old.get("language") != new.get("language") or
                old.get("grade") != new.get("grade")):
            raise ValueError("CASE_CHANGED_OR_UNIDENTIFIED:" + ident)
        if old.get("expected_kind") != new.get("expected_kind"):
            raise ValueError("CASE_EXPECTED_KIND_CHANGED:" + ident)
        # Category is determined by the declared rubric, never by whether
        # a request happened to error. Older v2 runs labeled failed safety
        # requests SOURCE_ONLY before the static category fix.
        kind = old.get("expected_kind")
        measure = ("SILVER_ABSTENTION_SAFETY" if kind in {
            "LEXICAL_MEANING_IPA_REVIEW_REQUIRED", "SOURCE_COVERAGE_STATUS",
            "CLARIFICATION_REQUIRED"} else
            "SILVER_SOURCE_CONTRACT" if kind else old.get("measure") or "LEGACY_TEXT_PROXY")
        if not kind and old.get("measure") != new.get("measure"):
            raise ValueError("CASE_RUBRIC_MEASURE_CHANGED:" + ident)
        before, after = old.get("answer_text_coverage_proxy"), new.get("answer_text_coverage_proxy")
        if before is None or after is None:
            unscored.append(ident)
            continue
        # Fail closed when API errored or evidence is stale; never award an empty negative.
        left_ok = _eligible_silver_success(old, before)
        right_ok = _eligible_silver_success(new, after)
        scored.append(ident)
        by_cq[old["cq_id"]].append((left_ok, right_ok))
        by_lang[old["language"]].append((left_ok, right_ok))
        by_measure[measure].append((left_ok, right_ok))
        if not left_ok and right_ok:
            improved.append(ident)
        elif left_ok and not right_ok:
            regressed.append(ident)
        def _actual_query_error(row: dict) -> bool:
            return bool(
                row.get("http_or_query_ok") is False
                and not (row.get("expected_kind") == "LEXICAL_MEANING_IPA_REVIEW_REQUIRED"
                         and row.get("error") == "glossary_entry_not_verified"
                         and row.get("verdict") == "PASS")
            )
        if _actual_query_error(old) or _actual_query_error(new):
            issues.append({"case": ident, "kind": "API_OR_QUERY_ERROR"})
    if not scored:
        raise ValueError("NO_MATCHED_SCORABLE_CASES")

    def rates(group):
        n = len(group)
        x, y = sum(pair[0] for pair in group), sum(pair[1] for pair in group)
        return {"n": n, "before_passed": x, "after_passed": y,
                "before_proxy_rate": x / n, "after_proxy_rate": y / n,
                "delta_percentage_points": round(100 * (y - x) / n, 3)}

    pairs = [pair for group in by_cq.values() for pair in group]
    main = rates(pairs)
    macro = sum(rates(group)["delta_percentage_points"] for group in by_cq.values()) / len(by_cq)
    return {
        "schema_version": 1, "status": "PAIRED_SILVER_ABLATION_NOT_HUMAN_GOLD",
        "source_inventory": left["source_inventory"],
        "fixture_sha256": left["fixture_sha256"],
        "coverage_inventory_sha256": left["coverage_inventory_sha256"],
        "rubric_version": left.get("rubric_version"),
        "configured_grade_volume_policy_sha256": left.get("configured_grade_volume_policy_sha256"),
        "rubric_code_sha256": left.get("rubric_code_sha256"),
        "sample_strategy": left.get("sample_strategy"),
        "selected_cases_sha256": left.get("selected_cases_sha256"),
        "local_source_dataset_snapshot_sha256": left.get("local_source_dataset_snapshot_sha256"),
        "fuseki_source_graph_snapshot_verified": (
            left.get("fuseki_source_graph_snapshot_verified") is True and
            right.get("fuseki_source_graph_snapshot_verified") is True),
        "before": {"mode": left["mode"], "ontology_sha256": left.get("ontology_sha256")},
        "after": {"mode": right["mode"], "ontology_sha256": right.get("ontology_sha256")},
        "total_matched_cases": len(a), "machine_proxy_scored_cases": len(scored),
        "cases_without_valid_machine_scoring": len(unscored),
        "unscored_case_ids": unscored,
        "micro": main, "macro_cq_delta_percentage_points": round(macro, 3),
        "by_cq": {k: rates(v) for k, v in sorted(by_cq.items())},
        "by_language": {k: rates(v) for k, v in sorted(by_lang.items())},
        "by_measure": {k: rates(v) for k, v in sorted(by_measure.items())},
        "improved_case_ids": improved, "regressed_case_ids": regressed,
        "api_or_query_issues": issues,
        "human_gold_semantic_accuracy": None,
        "claim_gate": {
            "reasoning_improvement_proven": False,
            "same_ontology_before_and_after": left.get("ontology_sha256") == right.get("ontology_sha256"),
            "need": ("Human-approved Gold across all targeted reasoning CQs; "
                     "identical source inventory, model config and test cases; "
                     "independent answer and citation grading; control latency/coverage."),
        },
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args()
    result = compare(
        json.loads(args.before.read_text("utf8")),
        json.loads(args.after.read_text("utf8")),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    staging = args.out.with_suffix(args.out.suffix + ".pending")
    staging.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(staging, args.out)
    print(json.dumps({
        "status": result["status"], "before": result["before"], "after": result["after"],
        "total_cases": result["total_matched_cases"],
        "scored": result["machine_proxy_scored_cases"],
        "micro": result["micro"], "macro_by_cq_delta": result["macro_cq_delta_percentage_points"],
        "improved": len(result["improved_case_ids"]),
        "regressed": len(result["regressed_case_ids"]),
        "out": str(args.out),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
