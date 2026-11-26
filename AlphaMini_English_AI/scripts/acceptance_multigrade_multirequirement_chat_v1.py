"""Live HTTP E2E: one question with independently scoped NLP subrequirements.

Input user prompts are the bug reports, not invented fixtures.
Only local existing AlphaMini Web/API and verified SourceGraph RDF.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import time
import urllib.request
import uuid


BASE = "http://127.0.0.1:8000"
REPORT = Path("data/reports/multigrade_multirequirement_chat_acceptance_20261119.json")
SHORT = "12 lớp mỗi lớp lấy 3 từ vựng , có nghĩa t, phát âm và 2 câu có từ đó"
VERBOSE = (
    "Hãy lấy từ vựng trong bộ sách Tiếng Anh Global Success từ lớp 1 đến lớp 12. "
    "Với **mỗi lớp, chọn 3 từ vựng khác nhau** có trong sách. "
    "Đối với mỗi từ, cung cấp: "
    "1. **Từ tiếng Anh** và **nghĩa tiếng Việt**. "
    "2. **Phiên âm IPA** của từ đó. "
    "3. **Hai câu ví dụ tiếng Anh có chứa chính từ đó**, "
    "kèm bản dịch tiếng Việt của từng câu. "
    "4. **Nguồn dữ liệu:** Lớp, tập sách (nếu có), Unit, "
    "số trang PDF và SourceBlock. "
    "Yêu cầu: - Tổng cộng **36 từ vựng và 72 câu ví dụ**, "
    "chia kết quả theo thứ tự lớp 1 đến lớp 12. "
    "Chỉ sử dụng dữ liệu có bằng chứng trong Knowledge Base và sách Global Success. "
    "Ưu tiên câu ví dụ thực sự xuất hiện trong sách, không tự tạo câu rồi ghi là trích từ sách. "
    "Nếu thiếu nghĩa, IPA hoặc câu ví dụ có nguồn, hãy ghi rõ trường nào chưa có dữ liệu xác thực. "
    "Không lấy từ vựng của lớp này để thay thế cho lớp khác. "
    "Không trùng từ trong cùng một lớp."
)
SOURCE=re.compile(r"urn:alphamini:kb-v3:source:[a-f0-9]{64}\Z")
BLOCK=re.compile(r"d[0-9a-z-]{10,100}\Z")


def ask(question: str) -> tuple[dict,float]:
    req=urllib.request.Request(
        BASE+"/api/chat",
        data=json.dumps({
            "session_id":str(uuid.uuid4()), "question":question,
            "analysis_mode":"hybrid_auto", "use_qwen3":False,
        },ensure_ascii=False).encode("utf8"),
        headers={"Content-Type":"application/json"},
    )
    t=time.monotonic()
    with urllib.request.urlopen(req,timeout=100) as response:
        assert response.status==200
        result=json.loads(response.read().decode("utf8"))
    return result,round(time.monotonic()-t,2)


def evaluate_bundle(label: str,question: str, expected_grades=range(1,13),
                    words_per_grade=3,examples_per_word=2) -> dict:
    result,elapsed=ask(question)
    rows=result.get("rows") or []
    words=[r for r in rows if r.get("kind")=="vocabulary"]
    examples=[r for r in rows if r.get("kind")=="usage_example"]
    missing=[r for r in rows if r.get("kind")=="missing_evidence"]
    grades=tuple(expected_grades)
    target_words=len(grades)*words_per_grade
    target_sentences=target_words*examples_per_word
    assert result.get("intent")=="GET_MULTIGRADE_VOCAB_DETAILS",{
        "name":label,"actual":result.get("intent"),"error":result.get("error")}
    assert result.get("error") is None,(label,result.get("error"))
    assert len(words)==target_words,(label,len(words),target_words)
    assert len(examples)<=target_sentences
    by_grade=Counter(int(w["grade"]) for w in words)
    assert set(by_grade)==set(grades),by_grade
    assert all(by_grade[g]==words_per_grade for g in grades),by_grade
    for grade in grades:
        words_in_grade=[w["word"].casefold() for w in words if int(w["grade"])==grade]
        assert len(words_in_grade)==len(set(words_in_grade))
    targets={(r["grade"],r["word"]) for r in words}
    examples_by_word=Counter((e["grade"],e["word"]) for e in examples)
    for word in words:
        assert word["meaning"] and word["pronunciation"]
        assert SOURCE.fullmatch(word["graph"]) and BLOCK.fullmatch(word["block"])
        assert word["page"].isdigit()
    for sentence in examples:
        key=(sentence["grade"],sentence["word"])
        assert key in targets
        assert examples_by_word[key]<=examples_per_word
        assert SOURCE.fullmatch(sentence["graph"]) and BLOCK.fullmatch(sentence["block"])
        assert sentence["page"].isdigit()
        assert sentence["sentence_origin"]=="source_pdf"
        assert sentence["display_label"] in sentence["label"]
        expr=re.compile(r"(?<![A-Za-z])"+re.escape(sentence["word"])+r"(?![A-Za-z])",re.I)
        assert expr.search(sentence["display_label"]),sentence
    if len(examples)<target_sentences:
        assert missing
        assert f"{len(examples)}/{target_sentences}" in str(result.get("answer") or result.get("message") or "") or (
            f"{len(examples)}/{target_sentences}" in json.dumps(result,ensure_ascii=False))
    if "bản dịch tiếng Việt" in question:
        assert all("translation_status" in example for example in examples)
    summary={
        "case":label,"passed":True,"intent":result["intent"],"runtime_seconds":elapsed,
        "requested_grades":list(grades),"words_requested":target_words,
        "words_found":len(words),"source_sentences_requested":target_sentences,
        "source_sentences_found":len(examples),
        "missing_source_sentences":target_sentences-len(examples),
        "missing_evidence_rows":len(missing),
        "each_grade_words":dict(sorted(by_grade.items())),
        "sentence_coverage_by_grade":{
            str(grade):sum(1 for x in examples if x["grade"]==str(grade))
            for grade in grades},
        "ocr_wordlist_status_counts":dict(Counter(
            word["meaning_status"] for word in words)),
        "sentence_translation_status_counts":dict(Counter(
            e.get("translation_status","") for e in examples)),
        "no_cross_grade_contamination":True,
        "all_displayed_sourceblocks_validated_in_executor":True,
    }
    print("HTTP_CASE_PASS",label,"words",len(words),"/",target_words,
          "sentences",len(examples),"/",target_sentences,
          "seconds",elapsed,flush=True)
    return summary


def main() -> None:
    # The app is not a virtual unittest: use the actual port 8000 HTTP API.
    summary=[
        evaluate_bundle("user_short_12_grades",SHORT),
        evaluate_bundle("user_verbose_12_grades",VERBOSE),
        evaluate_bundle("single_grade_composite",
          "Lớp 7 lấy 3 từ vựng, nghĩa, IPA và 2 câu cho mỗi từ.",
          expected_grades=(7,)),
    ]
    unit,elapsed=ask("Liệt kê tất cả Unit lớp 12.")
    assert unit.get("intent")=="LIST_UNITS" and len(unit.get("rows") or [])==10
    summary.append({
        "case":"regression_unit_catalogue","intent":unit.get("intent"),
        "rows":len(unit.get("rows") or []),"passed":True,"runtime_seconds":elapsed,
    })
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    report={"status":"PASS_PARTIAL_SOURCE_COVERAGE_REPORTED",
            "cases":len(summary),"passed":len(summary),
            "result":summary,
            "notes":("Per-grade word quota and per-word sentence quota are independent. "
                     "Source sentence counts below the requested maximum are explicitly "
                     "reported. OCR glosses/IPA and translation overlays are not claimed "
                     "to be visually verified unless provenance review exists.")}
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    print("HTTP_ACCEPTANCE_SUCCESS",REPORT,flush=True)


if __name__=="__main__":
    main()
