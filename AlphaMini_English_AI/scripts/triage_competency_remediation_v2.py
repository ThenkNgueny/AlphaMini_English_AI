"""Turn a frozen three-arm Silver benchmark into a source-safe remediation backlog.

No inference rules are published. An improvement is a *candidate* until
independent original-PDF/Gold review and same-case ablation succeeds.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SILVER = ROOT / "data/reports/qa/competency_silver_three_arm_lock_v2.json"
OUT = ROOT / "data/reports/qa/competency_remediation_v2.json"
DOC = ROOT / "data/reports/qa/competency_remediation_v2.md"

CATEGORY_PRIORITY = {
    "CQ10": 1, "CQ11": 1, "CQ12": 1, "CQ13": 1,
    "CQ16": 1, "CQ09": 2, "CQ07": 2, "CQ03": 2,
}


def diagnose(run: dict, *, mode: str) -> list[dict]:
    rows = []
    for case in run["cases"]:
        verdict = case.get("verdict", "UNSCORABLE")
        if verdict == "PASS":
            continue
        facets = case.get("facet_results") or {}
        cq_id = case["cq_id"]
        if verdict == "UNSCORABLE":
            failure = "INCOMPLETE_SOURCE_SCOPE_OR_NO_INDEPENDENT_REFERENCE"
            action = "Chưa chấm; cần nguồn chính thức hoặc đối chiếu chuyên gia trước khi đưa vào Gold"
        elif not case.get("http_or_query_ok", False):
            failure = "QUERY_ROUTER_OR_BACKEND_ERROR"
            action = "Kiểm tra intent/router và lỗi truy vấn chung, không vá riêng theo một từ"
        elif facets.get("requests_grade_or_volume") is False:
            failure = "AMBIGUITY_NOT_CLARIFIED"
            action = "Tách các Unit trùng nhãn theo lớp/tập; hỏi rõ khi chưa có scope"
        elif facets.get("each_expected_identity_and_sourceblock") is False:
            failure = "MULTISOURCE_PROVENANCE_OR_IDENTITY_MISMATCH"
            action = "Giữ đúng từng SHA/page/block/grade/unit và tránh owl:sameAs"
        elif facets.get("all_required_source_anchors") is False:
            failure = "MULTIFACT_PARTIAL_ANSWER_OR_MISSING_EVIDENCE"
            action = "Tách yêu cầu thành facet và bảo đảm mỗi facet có chứng cứ"
        elif any(facets.get(k) is False for k in (
                "source_sha_page_block_match", "page_and_block_explicit",
                "source_anchor", "sourceblock_identity", "source_scoped_unit_structured")):
            failure = "PROVENANCE_ANSWER_MISSING_OR_UNSTRUCTURED"
            action = "Bổ sung chứng cứ gốc vào cấu trúc phản hồi thay vì chỉ trích dẫn lời văn"
        elif verdict == "FAIL":
            failure = "CONTRACT_CONTENT_OR_SAFETY_MISMATCH"
            action = "Xem chi tiết từng facet/intent và đối chiếu bản in"
        else:
            failure = "UNCLASSIFIED"
            action = "Kiểm tra thủ công nguồn và bộ chấm"
        priority = CATEGORY_PRIORITY.get(cq_id, 3)
        rows.append({
            "id": case["id"],
            "cq_id": cq_id,
            "mode": mode,
            "priority": priority,
            "verdict": verdict,
            "failure": failure,
            "intent": case.get("intent"),
            "source_anchor_hits": case.get("source_anchor_hits"),
            "facet_results": facets,
            "recommended_action": action,
            "error": case.get("error"),
            "human_gold_verified": False,
        })
    return rows


def generate(lock: dict, reports: dict) -> dict:
    for arm in ("kb", "rag", "hybrid"):
        if arm not in reports:
            raise ValueError("MISSING_BENCHMARK_ARM:" + arm)
        run = reports[arm]
        if (run.get("mode") != arm or
                run.get("selected_cases_sha256") != lock.get("selected_cases_sha256") or
                run.get("rubric_code_sha256") != lock.get("rubric_code_sha256")):
            raise ValueError("MISMATCHED_LOCK_AND_RUN:" + arm)
    failures = {
        mode: {c["id"]: c for c in diagnose(reports[mode], mode=mode)}
        for mode in ("kb", "rag", "hybrid")
    }
    impact = []
    for case in reports["kb"]["cases"]:
        id_ = case["id"]
        a = failures["kb"].get(id_)
        b = failures["rag"].get(id_)
        c = failures["hybrid"].get(id_)
        if not a and not b and not c:
            continue
        # Cases that fail even with source KB deserve first attention.
        priority = min(x["priority"] for x in (a, b, c) if x)
        impact.append({
            "id": id_, "cq_id": case["cq_id"],
            "grade": case.get("grade"),
            "priority": priority,
            "kb": "PASS" if not a else a["verdict"],
            "rag": "PASS" if not b else b["verdict"],
            "hybrid": "PASS" if not c else c["verdict"],
            "primary_issue": (
                c["failure"] if c and c["verdict"] == "FAIL" else
                a["failure"] if a and a["verdict"] == "FAIL" else
                b["failure"] if b else "UNKNOWN"),
            "remediation": (c or a or b)["recommended_action"],
        })
    impact.sort(key=lambda r: (r["priority"],
                               r["hybrid"] != "FAIL", r["id"]))
    return {
        "schema_version": 2,
        "status": "SILVER_EVALUATION_BACKLOG_NOT_GOLD_OR_ONTOLOGY_RULES",
        "source_lock": "data/reports/qa/competency_silver_three_arm_lock_v2.json",
        "selected_cases_sha256": lock["selected_cases_sha256"],
        "affected_cases": len(impact),
        "mode_failure_counts": {mode: dict(Counter(x["failure"] for x in values.values()))
                                for mode, values in failures.items()},
        "cases": impact,
        "release_priority": (
            "Address generic routing/provenance/multi-fact failure with tests. "
            "Do not publish a new ontology rule until source PDF Gold review, "
            "isolated graph+SHACL verification and rule proof trace gate all pass."
        ),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    lock = json.loads(SILVER.read_text("utf8"))
    reports = {
        mode: json.loads((ROOT / f"data/reports/qa/competency_v2_final_{mode}_28.json")
                         .read_text("utf8")) for mode in ("kb", "rag", "hybrid")
    }
    result = generate(lock, reports)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    staged = args.out.with_suffix(args.out.suffix + ".pending")
    staged.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(staged, args.out)
    paragraphs = [
        "# AlphaMini — Backlog ưu tiên sau đánh giá Silver v2",
        "",
        "Đây là báo cáo lỗi chấm tự động, không phải đánh giá Gold và không tạo luật suy luận.",
        "",
        "| Ưu tiên | CQ | Ca | KB | RAG | Hybrid | Vấn đề |",
        "|---|---|---|---|---|---|---|",
    ]
    for case in result["cases"]:
        paragraphs.append(
            "| {priority} | {cq_id} | {id} | {kb} | {rag} | {hybrid} | {primary_issue} |".format(**case)
        )
    paragraphs.extend([
        "", "## Quy tắc xử lý",
        "Sửa theo nhóm lỗi hệ thống, kiểm chứng cùng nguồn SHA và fixture, không vá riêng theo câu.",
        "Ca UNSCORABLE cần bổ sung nguồn hoặc Gold, không được tính là sai.",
        "Chỉ phát hành luật suy luận sau khi Gold đã khóa, graph staging được kiểm tra và mỗi kết luận có proof trace.",
    ])
    DOC.write_text("\n".join(paragraphs) + "\n", "utf8")
    print(json.dumps({
        "status": result["status"],
        "affected_cases": result["affected_cases"],
        "mode_failure_counts": result["mode_failure_counts"],
        "report": str(args.out), "markdown": str(DOC),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
