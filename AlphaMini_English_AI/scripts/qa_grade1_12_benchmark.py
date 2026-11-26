"""Grade 1–12 source-anchored QA regression matrix (SILVER, not teacher-approved GOLD).

Build frozen expectations from stored, SHA-verified Unit profiles:
    python -m scripts.qa_grade1_12_benchmark --build
Run real FastAPI Chat with an isolated SQLite conversation store and READ-ONLY Fuseki:
    python -m scripts.qa_grade1_12_benchmark --evaluate
    python -m scripts.qa_grade1_12_benchmark --evaluate --limit 16

Never overwrites an existing question set without --build --replace-fixture;
never publishes RDF or mutates production. Provenance ≠ factual/teaching approval.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
from typing import Any

from src.ingestion.grade_collections import build_collections

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "data/qa_eval/grade1_12_source_silver_v1.json"
REPORT = ROOT / "data/reports/qa/grade1_12_source_silver_report.json"
KINDS = ("unit", "unit_count", "vocabulary", "page", "example",
         "grammar", "meaning", "ipa", "no_evidence")


def _case(grade: int, kind: str, text: str, source: dict, **expected: Any) -> dict:
    # Even grades use genuinely English questions; odd grades use Vietnamese.
    # Language labels must describe the prompt, not just the metadata.
    if grade % 2 == 0:
        volume = int(source["volume"])
        unit = int(expected.get("unit") or 1)
        word = str(expected.get("word") or "unknownheadwordxyz")
        page = int(expected.get("page") or 1)
        english = {
            "unit": f"What is Unit {unit} in Grade {grade} Volume {volume} about?",
            "unit_count": f"How many Units are there in Grade {grade}?",
            "vocabulary": f"List the vocabulary in Unit {unit} Grade {grade} Volume {volume}.",
            "page": f"What is on PDF page {page} of Grade {grade} Volume {volume}?",
            "example": f"Give one English example sentence from Unit {unit} Grade {grade} Volume {volume}.",
            "grammar": f"What grammar is taught in Unit {unit} Grade {grade} Volume {volume}?",
            "meaning": f"What does '{word}' mean in Unit {unit} Grade {grade} Volume {volume}?",
            "ipa": f"What is the IPA pronunciation of '{word}' in Unit {unit} Grade {grade} Volume {volume}?",
            "no_evidence": f"What is on PDF page 99999 of Grade {grade} Volume {volume}?",
        }
        text = english[kind]
    return {
        "id": f"g{grade:02d}-{kind}", "grade": grade, "kind": kind,
        "language": "vi" if grade % 2 else "en",
        "question": text, "source_sha256": source["source_sha256"],
        "dataset_id": source["dataset_id"], "volume": source["volume"],
        "expected": expected,
        "review_status": "SOURCE_ANCHORED_MACHINE_ONLY",
    }


def build_cases() -> dict:
    """Freeze source-provenance anchors; cannot self-validate model responses."""
    sources = build_collections()["collections"]
    by_grade = {int(g["grade"]): g["children"][0] for g in sources}
    if set(by_grade) != set(range(1, 13)):
        raise ValueError("Exactly 12 physical grade collections are required")
    cases = []
    for grade, source in sorted(by_grade.items()):
        sha, vol = source["source_sha256"], int(source["volume"])
        profile_dir = ROOT / "data/working/unit_profiles_v1" / sha
        profiles = sorted(profile_dir.glob("unit-*.json"))
        if not profiles:
            raise FileNotFoundError(f"No verified Unit profile in {profile_dir}")
        profile = json.loads(profiles[0].read_text("utf8"))
        if profile["source_graph"] != "urn:alphamini:kb-v3:source:" + sha:
            raise ValueError("Unit profile does not match its physical SHA graph")
        title = str(profile["title"])
        unit = int(profile["unit"])
        vocab = next((x for x in profile.get("vocabulary", [])
                      if (len(str(x.get("word") or "")) >= 3
                          and re.fullmatch(r"[a-zA-Z][a-zA-Z '’-]{2,36}",
                                           str(x.get("word") or "")))), None)
        example = next((x for x in profile.get("language_examples", [])
                        if 12 <= len(str(x.get("text") or "")) <= 120), None)
        page = (int(example["evidence"][0]["page"]) if example
                else min(int(p) for p in profile["pdf_pages"]))
        word = str(vocab["word"]) if vocab else "unknownheadwordxyz"
        common = {"unit": unit, "source_graph": profile["source_graph"]}
        cases.extend([
            _case(grade, "unit", f"Unit {unit} lớp {grade} tập {vol} nói về gì?",
                  source, **common, title=title),
            _case(grade, "unit_count", f"Lớp {grade} có bao nhiêu Unit?",
                  source, count=sum(
                      len(list((ROOT / "data/working/unit_profiles_v1" /
                                book["source_sha256"]).glob("unit-*.json")))
                      for book in next(entry["children"] for entry in sources
                                       if int(entry["grade"]) == grade)
                  )),
            _case(grade, "vocabulary",
                  f"Từ vựng Unit {unit} lớp {grade} tập {vol} gồm những gì?",
                  source, **common, word=word,
                  block=(vocab or {}).get("evidence", [{}])[0].get("block")),
            _case(grade, "page",
                  f"Nội dung ở trang PDF {page} sách lớp {grade} tập {vol}?",
                  source, page=page,
                  block=(example or {}).get("evidence", [{}])[0].get("block")),
            _case(grade, "example",
                  f"Cho một câu ví dụ ở Unit {unit} lớp {grade} tập {vol}.",
                  source, **common,
                  example=(example or {}).get("text"),
                  block=(example or {}).get("evidence", [{}])[0].get("block")),
            _case(grade, "grammar",
                  f"Điểm ngữ pháp trong Unit {unit} lớp {grade} tập {vol} là gì?",
                  source, **common, open_annotation=True),
            _case(grade, "meaning",
                  f"Từ '{word}' trong Unit {unit} lớp {grade} tập {vol} nghĩa là gì?",
                  source, **common, word=word, open_annotation=True),
            _case(grade, "ipa",
                  f"Phiên âm IPA của '{word}' trong Unit {unit} lớp {grade} tập {vol}?",
                  source, **common, word=word, open_annotation=True),
            _case(grade, "no_evidence",
                  f"Trang PDF 99999 của sách lớp {grade} tập {vol} có gì?",
                  source, page=99999, expected_empty=True),
        ])
    # Source-anchored multi-grade evidence already exercised in regression.
    cases.extend([
        {
            "id": "cross-grade-red-unit", "grade": None, "volume": None,
            "kind": "cross_grade", "language": "vi",
            "question": 'Từ "red" xuất hiện ở các unit nào trong 12 lớp?',
            "expected": {"count": 17, "intent": "FIND_UNITS_BY_WORD"},
            "review_status": "SOURCE_ANCHORED_MACHINE_ONLY",
        },
        {
            "id": "cross-grade-meanings", "grade": None, "volume": None,
            "kind": "cross_grade", "language": "vi",
            "question": "So sánh cách sử dụng từ football giữa lớp 1 và lớp 3?",
            "expected": {"open_annotation": True},
            "review_status": "SOURCE_ANCHORED_MACHINE_ONLY",
        },
    ])
    return {
        "schema_version": 1,
        "status": "SILVER_SOURCE_ANCHORED_UNREVIEWED",
        "limitations": (
            "Questions and source anchors derived from physical Dataset/Unit profiles; "
            "not independently teacher-reviewed meanings or IPA. No guarantee "
            "any model answer is correct without evaluation."
        ),
        "sources": 16, "grades": list(range(1, 13)), "cases": cases,
    }


def validate_fixture(data: dict) -> None:
    cases = data["cases"]
    if data.get("status") != "SILVER_SOURCE_ANCHORED_UNREVIEWED":
        raise ValueError("Only machine SILVER fixtures are accepted by this evaluator")
    if len({r["id"] for r in cases}) != len(cases):
        raise ValueError("Duplicate QA case IDs")
    for grade in range(1, 13):
        group = [r for r in cases if r["grade"] == grade]
        if {r["kind"] for r in group} != set(KINDS):
            raise ValueError(f"Missing benchmark categories for grade {grade}")
    manifest = {
        (int(g["grade"]), x["source_sha256"], int(x["volume"]))
        for g in build_collections()["collections"] for x in g["children"]
    }
    for case in cases:
        if case.get("grade") is not None and (
            int(case["grade"]), case["source_sha256"], int(case["volume"])
        ) not in manifest:
            raise ValueError(f"Stale physical source/grade/volume in case {case['id']}")


def score_case(case: dict, result: dict) -> dict:
    expected = case["expected"]
    answer = str(result.get("answer_text") or "")
    rows = result.get("rows") or []
    target_sha = case.get("source_sha256")
    rowloc = [
        (row.get("graph"), row.get("block"), row.get("page"))
        for row in rows
    ]
    # A row is evidence only when it has a physical graph/page/block triple.
    grounded = bool(rows) and all(
        graph and block and page is not None
        and (not target_sha or graph == "urn:alphamini:kb-v3:source:" + target_sha)
        for graph, block, page in rowloc
    )
    if case["kind"] == "unit_count":
        # A grade-wide Unit total legitimately spans volume 1 AND volume 2.
        # Requiring every proof row to have the *first volume's* SHA
        # wrongly rejects correct Grade 3–6 count evidence. Verify every
        # unit heading and its graph against the registered grade manifest,
        # including the complete count, rather than weakening provenance.
        grade = int(case["grade"])
        permitted = {
            "urn:alphamini:kb-v3:source:" + src["source_sha256"]
            for collection in build_collections()["collections"]
            if int(collection["grade"]) == grade
            for src in collection["children"]
            if src.get("physical_dataset_present")
        }
        sources = [ref for row in rows for ref in row.get("unit_sources", [])]
        grounded = bool(rows) and bool(sources) and all(
            row.get("graph") in permitted and
            str(row.get("grade")) == str(grade) and
            row.get("block") and row.get("page") and
            int(row.get("count", -1)) == len(row.get("unit_sources", []))
            for row in rows
        ) and all(
            item.get("graph") in permitted and item.get("block")
            and item.get("page") for item in sources
        ) and len({
            (item.get("graph"), str(item.get("unit")), str(item.get("block")))
            for item in sources
        }) == int(expected["count"])
    if case["kind"] == "no_evidence":
        normalized = answer.casefold()
        # A refusal must deny the requested PAGE. Saying "the KB has no
        # data for the book" is factually wrong when the book exists.
        denies_requested_page = (
            ("99999" in normalized or "trang" in normalized
             or "page" in normalized)
            and bool(re.search(r"không|chưa|not found|does not exist|"
                               r"unavailable|no data|out of range|cannot", normalized))
        )
        completeness = 1.0 if not rows and denies_requested_page else 0.0
        grounded = not rows and denies_requested_page
    else:
        # Merely echoing the requested headword is NOT evidence of a correct
        # meaning or IPA. These categories require independent human GOLD
        # labels, so do not assign automatic factual completeness scores.
        anchors = [] if expected.get("open_annotation") else [
            expected[k] for k in ("title", "word", "example")
            if isinstance(expected.get(k), str) and expected[k]
        ]
        if case["kind"] == "unit_count":
            anchors = [str(expected["count"])]
        if case["kind"] == "cross_grade" and "count" in expected:
            anchors = [str(expected["count"])]
        context = (answer + " " + " ".join(str(v) for row in rows
                   for v in row.values())).casefold()
        completeness = (sum(needle.casefold() in context for needle in anchors)
                        / len(anchors) if anchors else None)
    intent_expected = expected.get("intent")
    intent_match = (result.get("intent") == intent_expected) if intent_expected else None
    return {
        "id": case["id"], "grade": case.get("grade"), "kind": case["kind"],
        "intent": result.get("intent"), "error": result.get("error"),
        "row_count": len(rows), "grounded": bool(grounded),
        "completeness": completeness,
        "intent_match": intent_match,
        "scored": completeness is not None,
        "answer_preview": answer[:250],
    }


def enrich_language_metrics(report: dict, fixture: dict) -> dict:
    """Attribute each measured case to its REAL question language (no extra QA calls)."""
    languages = {case["id"]: case["language"] for case in fixture["cases"]}
    for row in report["rows"]:
        row["language"] = languages[row["id"]]
    report["by_language"] = {}
    for language in ("vi", "en"):
        group = [row for row in report["rows"] if row["language"] == language]
        anchors = [row for row in group if row.get("completeness") is not None]
        report["by_language"][language] = {
            "cases": len(group),
            "grounded_rate": (sum(bool(row["grounded"]) for row in group)
                              / len(group) if group else None),
            "mean_anchored_completeness": (
                sum(float(row["completeness"]) for row in anchors) / len(anchors)
                if anchors else None
            ),
            "strict_anchored_success_rate": (
                sum(bool(row["grounded"]) and row["completeness"] >= 1.0
                    for row in anchors) / len(anchors) if anchors else None
            ),
            "anchor_scored_cases": len(anchors),
        }
    report["intent_scored_cases"] = sum(
        r.get("intent_match") is not None for r in report["rows"]
    )
    return report


def evaluate(*, limit: int = 0, grade: int | None = None) -> dict:
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db as webdb
    data = json.loads(FIXTURE.read_text(encoding="utf8"))
    validate_fixture(data)
    cases = [r for r in data["cases"] if grade is None or r["grade"] == grade]
    if limit:
        cases = cases[:limit]
    rows = []
    local_temp = ROOT / ".runtime" / "embedding" / "tmp"
    local_temp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qa-benchmark-",
                                     dir=str(local_temp)) as temp:
        former = webdb.DEFAULT_DB_PATH
        webdb.DEFAULT_DB_PATH = Path(temp) / "benchmark.db"
        try:
            with TestClient(app) as client:
                for case in cases:
                    try:
                        response = client.post("/api/chat", json={
                            "question": case["question"], "kb_enabled": True,
                            "rag_enabled": False, "ollama_enabled": False,
                        })
                        response.raise_for_status()
                        row = score_case(case, response.json())
                    except Exception as exc:
                        row = {"id": case["id"], "grade": case.get("grade"),
                               "kind": case["kind"], "error": str(exc)[:260],
                               "grounded": False, "scored": False,
                               "completeness": None}
                    rows.append(row)
                    print(f"QA_BENCH {len(rows)}/{len(cases)} {case['id']} "
                          f"grounded={row['grounded']} "
                          f"complete={row.get('completeness')}", flush=True)
        finally:
            webdb.DEFAULT_DB_PATH = former
    scored = [r for r in rows if r.get("scored")]
    measurable = [r for r in scored if r.get("completeness") is not None]
    report = {
        "source": str(FIXTURE.relative_to(ROOT)),
        "gold_status": "UNREVIEWED_SILVER",
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "cases_total_in_fixture": len(data["cases"]),
        "cases_executed": len(rows),
        "grades_executed": sorted({r["grade"] for r in rows if r.get("grade")}),
        "grounded_rate": (sum(bool(x["grounded"]) for x in rows) / len(rows) if rows else 0),
        "mean_anchored_completeness": (
            sum(float(x["completeness"]) for x in measurable) / len(measurable)
            if measurable else None
        ),
        "anchor_scored_cases": len(measurable),
        "strict_anchored_success_rate": (
            sum(bool(x["grounded"]) and x["completeness"] >= 1.0
                for x in measurable) / len(measurable)
            if measurable else None
        ),
        "human_gold_semantic_accuracy": None,
        "open_annotation_cases_unscored": len(rows) - len(measurable),
        "intent_accuracy": (sum(r["intent_match"] for r in rows
                                if r.get("intent_match") is not None)
                            / max(1, sum(r.get("intent_match") is not None for r in rows))),
        "by_kind": {},
        "rows": rows,
    }
    for kind in sorted({r["kind"] for r in rows}):
        group = [r for r in rows if r["kind"] == kind]
        measurable = [r for r in group if r.get("completeness") is not None]
        report["by_kind"][kind] = {
            "cases": len(group),
            "grounded_rate": sum(bool(x["grounded"]) for x in group) / len(group),
            "anchored_completeness": (
                sum(float(x["completeness"]) for x in measurable) / len(measurable)
                if measurable else None
            ),
        }
    report = enrich_language_metrics(report, data)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf8")
    print("QA_BENCH_REPORT", REPORT, "CASES", len(rows), flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--evaluate", action="store_true")
    parser.add_argument("--replace-fixture", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--grade", type=int, choices=range(1, 13))
    args = parser.parse_args()
    if args.build:
        if FIXTURE.exists() and not args.replace_fixture:
            raise SystemExit("Fixture exists: refuses overwrite without --replace-fixture")
        data = build_cases()
        validate_fixture(data)
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf8")
        print("BUILT", FIXTURE, "CASES", len(data["cases"]))
    else:
        evaluate(limit=args.limit, grade=args.grade)


if __name__ == "__main__":
    main()
