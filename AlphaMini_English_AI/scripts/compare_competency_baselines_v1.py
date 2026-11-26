"""Compare two immutable source-anchored Silver benchmarks by case identity.

Produces an explicit per-CQ delta and refuses to compare different test sets.
This is not an expert Gold accuracy metric.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "data/reports/qa/competency_machine_baseline_pre_scopefix_v1.json"
AFTER = ROOT / "data/reports/qa/competency_machine_baseline_v1.json"
DELTA = ROOT / "data/reports/qa/competency_scopefix_delta_v1.json"


def compare(before: dict, after: dict) -> dict:
    if any(report.get("status") != "SILVER_MACHINE_ONLY_NOT_GOLD"
           for report in (before, after)):
        raise ValueError("Never compare unreviewed machine baseline as Gold")
    if before.get("fixture_path") != after.get("fixture_path"):
        raise ValueError("Cannot compare different source-grounded fixtures")
    older = {row["id"]: row for row in before["cases"]}
    newer = {row["id"]: row for row in after["cases"]}
    if set(older) != set(newer) or not older:
        raise ValueError("Case IDs differ or benchmark empty")
    comparable = [
        key for key in older
        if older[key].get("answer_text_coverage_proxy") is not None
        and newer[key].get("answer_text_coverage_proxy") is not None
    ]
    if not comparable:
        raise ValueError("No cases with matched evaluation rules")
    gains = []
    regressions = []
    by_cq = defaultdict(lambda: {"evaluated": 0, "before_passed": 0,
                                 "after_passed": 0})
    for key in comparable:
        x, y = older[key], newer[key]
        category = x["cq_id"]
        if category != y["cq_id"]:
            raise ValueError("Case CQ changed: " + key)
        by_cq[category]["evaluated"] += 1
        by_cq[category]["before_passed"] += int(x["answer_text_coverage_proxy"] is True)
        by_cq[category]["after_passed"] += int(y["answer_text_coverage_proxy"] is True)
        if x["answer_text_coverage_proxy"] is False and y["answer_text_coverage_proxy"] is True:
            gains.append(key)
        if x["answer_text_coverage_proxy"] is True and y["answer_text_coverage_proxy"] is False:
            regressions.append(key)
    before_score = sum(older[k]["answer_text_coverage_proxy"] is True for k in comparable)
    after_score = sum(newer[k]["answer_text_coverage_proxy"] is True for k in comparable)
    return {
        "schema_version": 1,
        "status": "SOURCE_ANCHORED_SILVER_DELTA_NOT_HUMAN_GOLD",
        "sample_cases": len(older),
        "comparable_proxy_scored_cases": len(comparable),
        "before_proxy_successes": before_score,
        "after_proxy_successes": after_score,
        "before_proxy_rate": before_score / len(comparable),
        "after_proxy_rate": after_score / len(comparable),
        "proxy_delta_percentage_points": round(
            100 * (after_score - before_score) / len(comparable), 4
        ),
        "improved_case_ids": gains,
        "regressed_case_ids": regressions,
        "by_cq": dict(sorted(by_cq.items())),
        "human_gold_semantic_accuracy": None,
        "interpretation": (
            "This measures exact output anchor coverage, not teacher judgment. "
            "Unscored cases and valid alternative examples are not measured. "
            "A larger frozen, independently reviewed Gold QA set is needed."
        ),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, default=BEFORE)
    p.add_argument("--after", type=Path, default=AFTER)
    p.add_argument("--out", type=Path, default=DELTA)
    args = p.parse_args()
    report = compare(
        json.loads(args.before.read_text(encoding="utf8")),
        json.loads(args.after.read_text(encoding="utf8")),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temp = args.out.with_suffix(".json.pending")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf8")
    os.replace(temp, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
