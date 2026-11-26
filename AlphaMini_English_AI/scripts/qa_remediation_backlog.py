"""Prioritized, read-only QA remediation queue from the measured 110-case run.

A 95% source-anchor score is NOT semantic educational accuracy; make every
unreviewed and ungrounded case visible to reviewers without modifying fixtures.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.qa_grade1_12_benchmark import FIXTURE, REPORT, validate_fixture
from src.ingestion.grade_collections import build_collections

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "data/reports/qa/grade1_12_remediation_queue.json"
OUT_MD = ROOT / "data/reports/qa/grade1_12_remediation_queue.md"


def generate() -> dict:
    fixture = json.loads(FIXTURE.read_text("utf8"))
    result = json.loads(REPORT.read_text("utf8"))
    validate_fixture(fixture)
    by_id = {c["id"]: c for c in fixture["cases"]}
    records = result["rows"]
    if (len(records) != len(by_id) or
            {r["id"] for r in records} != set(by_id)):
        raise ValueError("Full measured 110-case run is required")
    source_books = {
        source["source_sha256"]: source
        for group in build_collections()["collections"]
        for source in group["children"]
    }
    tasks = []
    for row in records:
        case = by_id[row["id"]]
        reasons = []
        if not row.get("grounded"):
            reasons.append("MISSING_VERIFIED_PROVENANCE")
        if row.get("completeness") == 0.0:
            reasons.append("SOURCE_ANCHOR_NOT_RETRIEVED")
        if row.get("completeness") is None:
            reasons.append(
                "PAGE_CONTENT_GOLD_LABEL_REQUIRED"
                if case["kind"] == "page" else
                "TEACHER_GOLD_SEMANTIC_REVIEW_REQUIRED"
            )
        if not reasons:
            continue
        source = source_books.get(case.get("source_sha256"), {})
        tasks.append({
            "case_id": case["id"],
            "grade": case.get("grade"), "language": case["language"],
            "kind": case["kind"], "question": case["question"],
            "reasons": reasons,
            "priority": (
                "P0" if "MISSING_VERIFIED_PROVENANCE" in reasons
                else "P1"
            ),
            "source_pdf": source.get("source_path"),
            "source_sha256": case.get("source_sha256"),
            "current_answer": row.get("answer_preview", ""),
            "human_review_status": "PENDING",
            "teacher_verified_answer": None,
            "teacher_verified_source_blocks": [],
            "notes": (
                "Do not infer a meaning, pronunciation or grammar form from "
                "the surface spelling; check original PDF and RDF evidence"
            ),
        })
    summary = {
        "schema": 1,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source_benchmark": str(FIXTURE.relative_to(ROOT)),
        "source_report": str(REPORT.relative_to(ROOT)),
        "executed": len(records),
        "grounded_rate": result["grounded_rate"],
        "strict_anchored_success_rate": result["strict_anchored_success_rate"],
        "human_gold_accuracy": None,
        "ungrounded": sum(not x.get("grounded") for x in records),
        "source_anchor_failures": sum(
            x.get("completeness") == 0 for x in records),
        "pending_teacher_semantic": sum(
            r["kind"] in ("grammar", "ipa", "meaning", "cross_grade")
            and r.get("completeness") is None
            for r in records),
        "page_content_unlabelled": sum(
            r["kind"] == "page" and r.get("completeness") is None
            for r in records),
        "priority_cases": tasks,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", "utf8")
    lines = [
        "# AlphaMini QA — backlog xác minh nguồn và đáp án chuẩn",
        f"- Đã thực thi: **{len(records)}/110**",
        f"- Có dẫn chứng: **{result['grounded_rate'] * 100:.1f}%**",
        f"- Đạt cả mốc và nguồn (chỉ câu chấm được): "
        f"**{result['strict_anchored_success_rate'] * 100:.1f}%**",
        f"- Thiếu dẫn chứng: **{summary['ungrounded']}** câu",
        f"- Cần giáo viên duyệt nội dung: **{summary['pending_teacher_semantic']}** câu",
        f"- Cần đáp án trang PDF độc lập: **{summary['page_content_unlabelled']}** câu",
        "",
        "Không được tính các nhãn PENDING là GOLD. Các bài về IPA/nghĩa từ "
        "cần so trực tiếp Wordlist/Glossary trong PDF.",
        "",
        "## Các ca thiếu dẫn chứng (P0)",
    ]
    for item in tasks:
        if item["priority"] != "P0":
            continue
        lines.extend([
            f"- **{item['case_id']}** ({item['kind']}; lớp {item['grade']}): "
            f"{item['question']}",
            f"  - Sách: `{item['source_pdf']}`",
            f"  - Nguyên nhân: {', '.join(item['reasons'])}",
        ])
    lines.extend([
        "",
        "## Lưu ý khi hoàn thiện",
        "1. Kiểm tra từng câu trong PDF, Unit profile, Dataset JSON và RDF.",
        "2. Gán mốc SourceBlock chính xác; nếu OCR sai thì sửa dữ liệu từ nguồn "
        "qua quy trình có phiên bản, không thêm chuỗi chỉ để tăng điểm.",
        "3. Nhờ giáo viên duyệt nghĩa, IPA, ngữ pháp; giữ lại cả câu không có "
        "dữ liệu và đối chiếu đúng số trang.",
        "4. Chạy lại 110 câu và so sánh tỷ lệ trước/sau; giữ báo cáo gốc.",
    ])
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf8")
    return summary


if __name__ == "__main__":
    data = generate()
    print(json.dumps({
        "executed": data["executed"],
        "ungrounded": data["ungrounded"],
        "pending_teacher_semantic": data["pending_teacher_semantic"],
        "page_content_unlabelled": data["page_content_unlabelled"],
        "backlog_json": str(OUT_JSON),
        "backlog_markdown": str(OUT_MD),
    }, ensure_ascii=False, indent=2))
