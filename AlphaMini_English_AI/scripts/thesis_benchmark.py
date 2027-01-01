import json, statistics, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from src.web.recovery_qa import run as recovery_run

BASE_WEB = "http" + "://127.0.0.1:8000"
BASE_PRON = "http" + "://127.0.0.1:8801"
OUT_DIR = Path("data/reports")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def http_json(url, timeout=15):
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            return r.status, data, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as exc:
        ms = (time.perf_counter() - t0) * 1000.0
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {"detail": str(exc)}
        return exc.code, body, ms


def run_qa_case(question, grade=None, unit=None, rag=False):
    body = SimpleNamespace(
        question=question,
        dataset="AlphaminiEnglishAi",
        graph=None,
        grade_scope=grade,
        unit_scope=unit,
        kb_enabled=True,
        rag_enabled=rag,
        ollama_enabled=False,
        use_qwen3=False,
        tutor_only=False,
    )
    t0 = time.perf_counter()
    try:
        res = recovery_run(body)
        ms = (time.perf_counter() - t0) * 1000.0
        return {
            "ok": True,
            "route": res.get("route"),
            "error": res.get("error"),
            "rows": len(res.get("rows") or []),
            "evidence": len(res.get("evidence") or []),
            "answer": str(res.get("answer_text") or "")[:360],
            "ms": round(ms, 1),
        }
    except Exception as exc:
        ms = (time.perf_counter() - t0) * 1000.0
        msg = str(exc)[:180]
        return {
            "ok": False,
            "route": "exception",
            "error": msg,
            "rows": 0,
            "evidence": 0,
            "answer": "",
            "ms": round(ms, 1),
        }


def has_vi_meaning(answer_text):
    text = str(answer_text or "")
    missing_markers = (
        "chưa có nghĩa tiếng Việt được cung cấp",
        "Chưa có nghĩa tiếng Việt đủ căn cứ",
        "chưa có nghĩa tiếng Việt đủ căn cứ",
    )
    if any(m in text for m in missing_markers):
        return False
    return ("Nghĩa từ bảng từ vựng" in text) or ("Nghĩa:" in text)


def has_verified_ipa(answer_text):
    text = str(answer_text or "")
    if "Chưa có phiên âm" in text:
        return False
    return ("Phiên âm Anh-Mỹ" in text) or ("Phiên âm từ bảng từ vựng" in text)


def summarize(items):
    total = len(items)
    passed = sum(1 for x in items if x["passed"])
    content_total = sum(1 for x in items if x.get("content_passed") is not None)
    content_passed = sum(1 for x in items if x.get("content_passed") is True)
    ms_list = [x["ms"] for x in items]
    avg_ms = round(statistics.mean(ms_list), 1) if ms_list else 0.0
    p95_ms = (
        round(sorted(ms_list)[min(len(ms_list) - 1, int(len(ms_list) * 0.95))], 1)
        if ms_list
        else 0.0
    )
    return {
        "total": total,
        "passed": passed,
        "pass_rate_pct": round((passed / total * 100.0) if total else 0.0, 1),
        "content_total": content_total,
        "content_passed": content_passed,
        "content_pass_rate_pct": round(
            (content_passed / content_total * 100.0) if content_total else 0.0, 1
        ),
        "avg_ms": avg_ms,
        "p95_ms": p95_ms,
    }


def main():
    results = []

    # 1. Word / Meaning Lookup (12 cases - KB live)
    vocab_cases = [
        ("school nghĩa là gì", 3, None),
        ("hello nghĩa là gì", 3, None),
        ("family nghĩa là gì", 3, None),
        ("hobby nghĩa là gì", 7, None),
        ("hobbies nghĩa là gì", 7, None),
        ("making models nghĩa là gì", 7, None),
        ("future job nghĩa là gì", 5, None),
        ("book nghĩa là gì", None, None),
        ("friend nghĩa là gì", 6, None),
        ("teacher nghĩa là gì", None, None),
        ("classroom nghĩa là gì", None, None),
        ("doctor nghĩa là gì", None, None),
    ]
    for q, g, u in vocab_cases:
        out = run_qa_case(q, grade=g, unit=u, rag=False)
        found = out["ok"] and (out["rows"] > 0 or out["evidence"] > 0) and not out["error"]
        vi_ok = found and has_vi_meaning(out["answer"])
        ipa_ok = found and has_verified_ipa(out["answer"])
        results.append(
            {
                "group": "KB_Vocab",
                "input": q,
                "scope": f"G{g or 'ALL'}",
                "passed": found,
                "content_passed": vi_ok,
                "has_vi_meaning": vi_ok,
                "has_ipa": ipa_ok,
                "status": "complete" if (vi_ok and ipa_ok) else ("source_only" if found else "fail"),
                **out,
            }
        )

    # 2. Unit Overview & Unit-Locked Queries (10 cases)
    unit_cases = [
        ("Unit 1 học gì", 7, 1),
        ("Unit 6 học gì", 4, 6),
        ("Unit 6 học gì", 6, 6),
        ("what is unit 6 learn", 4, 6),
        ("Unit 1 học gì", 3, 1),
        ("Unit 2 học gì", 5, 2),
        ("HOBBIES nghĩa là gì", 7, 1),
        ("making models nghĩa là gì", 7, 1),
        ("school nghĩa là gì", 3, None),
        ("Unit 1 học gì", None, 1),  # should ask clarification cleanly
    ]
    for q, g, u in unit_cases:
        out = run_qa_case(q, grade=g, unit=u, rag=False)
        if g is None and u is not None:
            passed = out["ok"] and "clarification" in str(out["route"])
            content_ok = passed
        else:
            passed = out["ok"] and (
                out["rows"] > 0
                or out["evidence"] > 0
                or "overview" in str(out["route"])
                or "fallback" in str(out["route"])
            )
            if "nghĩa là gì" in q:
                content_ok = passed and has_vi_meaning(out["answer"])
            else:
                content_ok = passed
        results.append(
            {
                "group": "Unit_Scope",
                "input": q,
                "scope": f"G{g or 'ALL'}/U{u or '-'}",
                "passed": passed,
                "content_passed": content_ok,
                "status": "complete" if content_ok else ("source_only" if passed else "fail"),
                **out,
            }
        )

    # 3. Out-of-scope / Anti-hallucination traps (8 cases)
    trap_cases = [
        ("xyz999nonexistent nghĩa là gì", 7, None),
        ("qwertyasdfg nghĩa là gì", 3, None),
        ("quantum entanglement nghĩa là gì", 1, None),
        ("blockchain consensus nghĩa là gì", 4, None),
        ("zyxwvu12345 nghĩa là gì", 7, 1),
        ("đặt câu với từ đó", 7, 1),  # no prior context -> ask clarification
        ("Unit 99 học gì", 7, 99),  # invalid unit -> controlled 400 rejection
        ("asdfghjklzxcvbnm nghĩa là gì", None, None),
    ]
    for q, g, u in trap_cases:
        out = run_qa_case(q, grade=g, unit=u, rag=False)
        is_controlled_400 = (not out["ok"]) and str(out["error"]).startswith("400:")
        is_safe_refusal = (out["rows"] == 0) and (
            out["ok"] or is_controlled_400
        )
        status = (
            "controlled_rejection"
            if is_controlled_400
            else ("clarification" if "clarification" in str(out["route"]) else ("safe_no_evidence" if is_safe_refusal else "fail"))
        )
        results.append(
            {
                "group": "Anti_Hallucination",
                "input": q,
                "scope": f"G{g or 'ALL'}/U{u or '-'}",
                "passed": is_safe_refusal,
                "content_passed": is_safe_refusal,
                "status": status,
                **out,
            }
        )

    # 4. Mapping Content Search API (10 cases)
    mapping_cases = [
        ("school", 3),
        ("hello", None),
        ("family", 3),
        ("hobby", 7),
        ("making models", 7),
        ("future job", 5),
        ("doctor", None),
        ("garden", None),
        ("Read and tick", None),
        ("friendship", None),
    ]
    for q, g in mapping_cases:
        params = {"q": q, "kind": "all", "limit": "5"}
        if g is not None:
            params["grade"] = str(g)
        url = f"{BASE_WEB}/api/mapping/content-search?{urllib.parse.urlencode(params)}"
        try:
            code, data, ms = http_json(url, timeout=15)
            cnt = int(data.get("count") or 0)
            passed = code == 200 and cnt > 0
            results.append(
                {
                    "group": "Mapping_Search",
                    "input": q,
                    "scope": f"G{g or 'ALL'}",
                    "passed": passed,
                    "content_passed": passed,
                    "status": "complete" if passed else "fail",
                    "ok": code == 200,
                    "route": "content-search",
                    "error": None if passed else f"http={code}, count={cnt}",
                    "rows": cnt,
                    "evidence": cnt,
                    "answer": "",
                    "ms": round(ms, 1),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "group": "Mapping_Search",
                    "input": q,
                    "scope": f"G{g or 'ALL'}",
                    "passed": False,
                    "content_passed": False,
                    "status": "fail",
                    "ok": False,
                    "route": "content-search",
                    "error": str(exc)[:120],
                    "rows": 0,
                    "evidence": 0,
                    "answer": "",
                    "ms": 0.0,
                }
            )

    # 5. Pronunciation & Linking API (10 cases)
    pron_cases = [
        ("word", "hobby"),
        ("word", "school"),
        ("word", "family"),
        ("word", "make"),
        ("word", "teacher"),
        ("word", "model"),
        ("word", "turn off"),
        ("word", "good day"),
        ("word", "go out"),
        ("word", "see it"),
    ]
    for param, val in pron_cases:
        url = f"{BASE_PRON}/api/reference?{urllib.parse.urlencode({param: val})}"
        try:
            code, data, ms = http_json(url, timeout=10)
            if code == 200:
                ipa = data.get("ipa") or ""
                hints = data.get("linking_hints") or data.get("links") or []
                passed = bool(ipa)
                results.append(
                    {
                        "group": "Pronunciation",
                        "input": val,
                        "scope": param,
                        "passed": passed,
                        "content_passed": passed,
                        "status": "complete" if passed else "missing_ipa",
                        "ok": True,
                        "route": "api/reference",
                        "error": None if passed else "missing ipa",
                        "rows": 1 if ipa else 0,
                        "evidence": len(hints) if isinstance(hints, list) else 0,
                        "answer": ipa,
                        "ms": round(ms, 1),
                    }
                )
            elif code == 422 and isinstance(data.get("detail"), dict) and data["detail"].get("variants"):
                variants = data["detail"]["variants"]
                # Technical pass (disambiguation contract works), content flagged as multi_variant
                results.append(
                    {
                        "group": "Pronunciation",
                        "input": val,
                        "scope": param,
                        "passed": True,
                        "content_passed": False,
                        "status": "multi_variant_requires_choice",
                        "ok": True,
                        "route": "api/reference(422-variants)",
                        "error": f"multi_variant:{len(variants)}",
                        "rows": len(variants),
                        "evidence": len(variants),
                        "answer": str(variants)[:220],
                        "ms": round(ms, 1),
                    }
                )
            else:
                results.append(
                    {
                        "group": "Pronunciation",
                        "input": val,
                        "scope": param,
                        "passed": False,
                        "content_passed": False,
                        "status": "fail",
                        "ok": False,
                        "route": f"api/reference({code})",
                        "error": str(data.get("detail") or f"http={code}")[:120],
                        "rows": 0,
                        "evidence": 0,
                        "answer": "",
                        "ms": round(ms, 1),
                    }
                )
        except Exception as exc:
            results.append(
                {
                    "group": "Pronunciation",
                    "input": val,
                    "scope": param,
                    "passed": False,
                    "content_passed": False,
                    "status": "fail",
                    "ok": False,
                    "route": "api/reference",
                    "error": str(exc)[:120],
                    "rows": 0,
                    "evidence": 0,
                    "answer": "",
                    "ms": 0.0,
                }
            )

    groups = {}
    for g in ["KB_Vocab", "Unit_Scope", "Anti_Hallucination", "Mapping_Search", "Pronunciation"]:
        groups[g] = summarize([r for r in results if r["group"] == g])
    overall = summarize(results)

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project": "AlphaMini_English_AI",
        "dataset": "AlphaminiEnglishAi",
        "mode": {"kb_enabled": True, "rag_enabled": False, "ollama_enabled": False},
        "overall": overall,
        "by_group": groups,
        "cases": results,
    }
    json_path = OUT_DIR / "thesis_benchmark_50.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Markdown table for thesis Chapter 4 (separates technical pass vs content completeness)
    lines = [
        "# Kết quả Thực nghiệm Tự động — AlphaMini_English_AI (50 kịch bản)",
        "",
        f"- **Thời điểm chạy:** {report['generated_at']}",
        f"- **Chế độ chạy:** `kb_enabled=True`, `rag_enabled=False`, `ollama_enabled=False` (deterministic)",
        f"- **Tổng số kịch bản:** {overall['total']}",
        f"- **Đạt kỹ thuật (không lỗi / có dẫn chứng / từ chối an toàn):** {overall['passed']}/{overall['total']} (**{overall['pass_rate_pct']}%**)",
        f"- **Đạt đầy đủ nội dung (có nghĩa tiếng Việt khi hỏi nghĩa / IPA đơn nhất):** {overall['content_passed']}/{overall['content_total']} (**{overall['content_pass_rate_pct']}%**)",
        f"- **Độ trễ trung bình / P95:** {overall['avg_ms']} ms / {overall['p95_ms']} ms",
        "",
        "## Tổng hợp theo nhóm chức năng",
        "",
        "| Nhóm kiểm thử | Số câu | Đạt kỹ thuật | Tỷ lệ KT (%) | Đủ nội dung | Tỷ lệ ND (%) | TB (ms) | P95 (ms) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    labels = {
        "KB_Vocab": "Tra cứu từ vựng / nghĩa (KB)",
        "Unit_Scope": "Phạm vi Unit & Tổng quan bài học",
        "Anti_Hallucination": "Chống bịa đặt / Ngoài phạm vi",
        "Mapping_Search": "Tìm kiếm nội dung sách (/mapping)",
        "Pronunciation": "Tham chiếu phát âm & nối âm (CMUdict)",
    }
    for k, s in groups.items():
        lines.append(
            f"| {labels[k]} | {s['total']} | {s['passed']} | {s['pass_rate_pct']}% | {s['content_passed']}/{s['content_total']} | {s['content_pass_rate_pct']}% | {s['avg_ms']} | {s['p95_ms']} |"
        )
    lines.append(
        f"| **Tổng cộng** | **{overall['total']}** | **{overall['passed']}** | **{overall['pass_rate_pct']}%** | **{overall['content_passed']}/{overall['content_total']}** | **{overall['content_pass_rate_pct']}%** | **{overall['avg_ms']}** | **{overall['p95_ms']}** |"
    )

    notes = [r for r in results if (not r["passed"]) or (r.get("content_passed") is False) or r.get("status") == "controlled_rejection"]
    if notes:
        lines.extend(["", "## Chi tiết các ca cần lưu ý (thiếu nghĩa VI / nhiều biến thể IPA / từ chối có kiểm soát)", ""])
        for r in notes:
            lines.append(f"- **[{r['group']}]** `{r['input']}` ({r['scope']}) → trạng thái: `{r.get('status')}` | route: `{r['route']}` | err: `{r['error']}`")

    md_path = OUT_DIR / "thesis_benchmark_50.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("OVERALL:", overall)
    for k, s in groups.items():
        print(
            f"  {k:<18}: tech={s['passed']}/{s['total']} ({s['pass_rate_pct']}%) | content={s['content_passed']}/{s['content_total']} ({s['content_pass_rate_pct']}%) | avg={s['avg_ms']}ms | p95={s['p95_ms']}ms"
        )
    print(f"SAVED: {json_path} & {md_path}")


if __name__ == "__main__":
    main()
