"""Cross-grade reader-mode audit: inspect answers, never edit source or Gold."""
from __future__ import annotations
from collections import Counter
from datetime import datetime,timezone
import json
from pathlib import Path
import re

from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/reports/qa/student_unit_reader_cleanup_v5.json"
FORBIDDEN=("Dịch tham khảo", "chưa duyệt", "chưa xác minh được nghĩa",
           "OCR Wordlist, cần", "AI đối chiếu", "chưa phải Gold",
           "các phiên âm còn thiếu")


def main() -> dict:
    profiles=sorted((ROOT/"data/working/unit_profiles_v1").glob("*/unit-*.json"))
    counters=Counter()
    per_grade={}
    failures=[]
    for path in profiles:
        p=json.loads(path.read_text("utf8"))
        answer,_=render_unit_profile_compact(p,use_model=False)
        grade=p["grade"]
        group=per_grade.setdefault(str(grade),{"units":0,
            "words_with_meaning":0,"english_only_words":0,
            "english_sentences":0,"translated_sentences":0})
        group["units"]+=1
        if "**Từ vựng trong Unit:**" in answer:
            section=answer.split("**Từ vựng trong Unit:**",1)[1].split(
                "**Mẫu câu trong Unit:**",1)[0].split(
                "**Kỹ năng thực hành:**",1)[0]
            for line in section.splitlines():
                if not line.startswith("- **"):
                    continue
                if " — " in line:
                    group["words_with_meaning"]+=1
                else:
                    group["english_only_words"]+=1
        if "**Mẫu câu trong Unit:**" in answer:
            section=answer.split("**Mẫu câu trong Unit:**",1)[1].split(
                "**Kỹ năng thực hành:**",1)[0]
            for line in section.splitlines():
                if line.startswith("- "):
                    group["english_sentences"]+=1
                elif "  - Dịch:" in line:
                    group["translated_sentences"]+=1
        found=[term for term in FORBIDDEN if term.casefold() in answer.casefold()]
        if found:
            failures.append({"grade":grade,"volume":p["volume"],
                             "unit":p["unit"],"terms":found})
        counters["units"]+=1
    assert counters["units"]==170
    assert not failures,failures[:10]
    summary=Counter()
    for grade,data in per_grade.items():
        for key,val in data.items():
            summary[key]+=val
    report={
        "schema_version":5,
        "checked_at_utc":datetime.now(timezone.utc).isoformat(),
        "status":"ALL_170_STUDENT_ANSWERS_NO_INTERNAL_MACHINE_LABELS",
        "profiles_checked":170,"forbidden_labels_found":len(failures),
        "read_only_original_pdfs_dataset_canonical_fuseki":True,
        "human_gold_created":False,
        "totals":dict(summary),"by_grade":per_grade,
        "policy":"student answers include original English source words; only grounded Vietnamese glosses shown",
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("QA_GLOBAL_READER",json.dumps(report["totals"],ensure_ascii=False))
    print("REPORT",OUT)
    return report

if __name__=="__main__":
    main()
