"""Comparable read-only KB/RAG/Hybrid benchmark on one frozen Silver fixture.

Scores source evidence only, never pedagogical Gold. Native RAG evidence is
rebound to physical SourceBlock ID/page/sha before entering rubric. All arms
see identical selected questions. The original v2 artifacts remain untouched.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.competency_gold_v1 import (
    CANDIDATES, ROOT, select_bilingual_cases, source_issues,
)
from scripts.competency_rubrics_v2 import RUBRIC_VERSION, score_case
from scripts.rag_silver_evidence_v3 import verified_rag_rows

OUT = ROOT / "data/reports/qa/competency_three_arm_source_corrected_v4.json"
MODES = {
    "kb": {"kb_enabled": True, "rag_enabled": False},
    "rag": {"kb_enabled": False, "rag_enabled": True},
    "hybrid": {"kb_enabled": True, "rag_enabled": True},
}


def evidence_rows(response: dict, mode: str) -> tuple[list[dict], dict]:
    """Use KB's native rows and RAG's grounded SourceBlocks without leakage."""
    kb_rows = list(response.get("rows") or []) if mode != "rag" else []
    rag_rows, meta = verified_rag_rows(response) if mode != "kb" else (
        [], {"verified_rag_anchor_count": 0, "rejected_rag_citations": []}
    )
    # Explicit source tuple dedup makes Hybrid deterministic, but preserves
    # distinct typed rows for structured source facts.
    keys = set()
    combined = []
    for row in [*kb_rows, *rag_rows]:
        key = (row.get("graph") or row.get("source_graph"),
               str(row.get("page")), row.get("block") or row.get("block_id"),
               row.get("source_type"))
        if key not in keys:
            keys.add(key)
            combined.append(row)
    return combined, {"kb_rows": len(kb_rows),
                      "rag_cited_sourceblocks": len(rag_rows),
                      "rag_validation": meta}


def evaluate(limit: int = 28) -> dict:
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db as webdb
    from src.kb.source_coverage_v1 import current_coverage, coverage_scope

    if not 1 <= limit <= 28:
        raise ValueError("LIMIT_MUST_BE_1_TO_28")
    fixture_bytes = CANDIDATES.read_bytes()
    fixture = json.loads(fixture_bytes)
    if fixture.get("status") != "DRAFT_PENDING_INDEPENDENT_PDF_REVIEW":
        raise ValueError("FIXTURE_STATUS_CHANGED")
    selected = select_bilingual_cases(fixture["cases"], 28)[:limit]
    cover = current_coverage()
    result = {name: [] for name in MODES}
    with TemporaryDirectory() as temp:
        previous = webdb.DEFAULT_DB_PATH
        webdb.DEFAULT_DB_PATH = Path(temp) / "silver-v4.sqlite"
        try:
            with TestClient(app) as client:
                for case in selected:
                    issues = source_issues(case)
                    for mode, flags in MODES.items():
                        if issues:
                            result[mode].append({
                                "id": case["id"], "cq_id": case["cq_id"],
                                "verdict": "UNSCORABLE", "reason": "SOURCE_CASE_INVALID",
                                "source_issues": issues,
                            })
                            continue
                        response = client.post("/api/chat", json={
                            "question": case["question"], **flags,
                            "ollama_enabled": False,
                        })
                        payload = response.json()
                        rows, grounding = evidence_rows(payload, mode)
                        score_payload = {**payload, "rows": rows}
                        scope = coverage_scope(
                            cover, grade=case["grade"],
                            volume=None if case["cq_id"] == "CQ03" else case["volume"],
                        )
                        score = score_case(
                            case, score_payload, http_status=response.status_code,
                            source_ok=True, source_scope=scope,
                        )
                        rag_status = (payload.get("rag_telemetry") or {}).get("status")
                        result[mode].append({
                            "id": case["id"], "cq_id": case["cq_id"],
                            "language": case["language"], "grade": case["grade"],
                            "verdict": score["verdict"], "measure": score["measure"],
                            "reason": score["reason"], "facets": score["facet_results"],
                            "kb_rows": grounding["kb_rows"],
                            "verified_rag_sourceblocks": grounding["rag_cited_sourceblocks"],
                            "rag_rejected": grounding["rag_validation"].get("rejected_rag_citations", []),
                            "rag_status": rag_status, "api_status": response.status_code,
                            "source_mode": payload.get("source_mode"),
                            "duration_ms": payload.get("duration_ms"),
                            "api_error": payload.get("error"),
                        })
        finally:
            webdb.DEFAULT_DB_PATH = previous

    stats = {}
    for mode, rows in result.items():
        c = Counter(row["verdict"] for row in rows)
        stats[mode] = {
            "total": len(rows), "passed": c["PASS"], "failed": c["FAIL"],
            "unscorable": c["UNSCORABLE"],
            "rag_evidence_positive": sum(row.get("verified_rag_sourceblocks", 0) > 0 for row in rows),
            "rag_verified_sourceblock_citations": sum(row.get("verified_rag_sourceblocks", 0) for row in rows),
            "rejected_rag_citations": sum(len(row.get("rag_rejected", [])) for row in rows),
        }
    return {
        "schema_version": 4, "status": "CONTROLLED_SILVER_NOT_HUMAN_GOLD",
        "fixture_sha256": sha256(fixture_bytes).hexdigest(),
        "selected_case_ids": [c["id"] for c in selected],
        "rubric_version": RUBRIC_VERSION, "same_cases_all_modes": True,
        "fuseki_production_write": False, "llm_enabled": False,
        "metrics": stats, "cases": result,
        "limitations": [
            "No independently approved educational Gold answers",
            "RAG cited chunks are Dataset-anchored, not teacher-approved text",
            "Different modes have different intended capabilities; do not infer causal ontology improvement",
            "HTTP-only mode success does not prove semantic correctness",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=28)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    report = evaluate(args.limit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pending = args.out.with_suffix(".pending")
    pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    pending.replace(args.out)
    print(json.dumps({"status": report["status"], "metrics": report["metrics"],
                      "fixture_sha256": report["fixture_sha256"]}, ensure_ascii=False))
if __name__ == "__main__":
    main()
