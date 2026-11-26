"""Source-grounded machine observations for the two rare encoding warnings.

Both are content_type=other: one is a printed footer with an en dash and
one is a translucent publisher watermark, not lesson vocabulary.
No raw OCR, Dataset, SourceBlock or Fuseki mutation.
"""
from __future__ import annotations
import csv,json
from pathlib import Path
from scripts.execute_ocr_gold_audit_v3 import ROOT,OUTPUT,load,sha_file,atomic_json

FIXES={
    (3,1,68):{
       "visual_text":"68 Unit 10 – Break time activities",
       "visual_type":"PAGE_FOOTER",
       "suggested_action":"Keep original raw text; if exposing page footer, replace U+FFFD with printed en dash in reviewed overlay",
    },
    (5,1,63):{
       "visual_text":"VỚI CUỘC SỐNG",
       "visual_type":"TRANSLUCENT_WATERMARK_NON_LESSON",
       "suggested_action":"Exclude watermark from active KB/RAG lesson retrieval; preserve original OCR/source block in archival provenance",
    },
}
def run():
    path=OUTPUT/"p3_merged_25487_priority.csv"
    with path.open(encoding="utf-8-sig",newline="") as stream:
        candidates=[r for r in csv.DictReader(stream) if r["priority"]=="P0_SUSPECT_ENCODING"]
    if len(candidates)!=2:
        raise ValueError("SUSPICIOUS_ENCODING_SCOPE_CHANGED")
    report=[]
    for row in candidates:
        grade,volume,page=int(row["grade"]),int(row["volume"]),int(row["page"])
        key=(grade,volume,page)
        if key not in FIXES:
            raise ValueError("UNEXPECTED_SOURCE_ENCODING_CASE")
        sha=row["source_sha256"]
        pdf=ROOT/row["source_pdf_path"]
        if sha_file(pdf)!=sha:
            raise ValueError("PDF_SHA_NOT_VERIFIED")
        img=OUTPUT/"p3_encoding_visual"/f"g{grade}v{volume}_p{page}_full.jpg"
        if not img.is_file():
            raise ValueError("MISSING_ENCODING_VISUAL_PAGE")
        report.append({
            "source_sha256":sha,"grade":grade,"volume":volume,
            "pdf_page":page,"block_id":row["block_id"],
            "original_ocr_text":row["original_dataset_text"],
            "original_ocr_reasons":row["ocr_quality_reasons"],
            "original_content_type":"other",
            "visual_observation_machine":FIXES[key]["visual_text"],
            "visual_type":FIXES[key]["visual_type"],
            "proposed_action":FIXES[key]["suggested_action"],
            "original_pdf_sha256_verified":True,
            "original_pdf":row["source_pdf_path"],
            "source_image":str(img.relative_to(ROOT)),
            "source_image_sha256":sha_file(img),
            "review_status":"MACHINE_VISUAL_SUGGESTION_NOT_GOLD_OR_INDEPENDENT_HUMAN_REVIEW",
            "applied":False,
        })
    result={
        "schema_version":1,
        "status":"TWO_ENCODING_RISKS_VISUALLY_CLASSIFIED_PENDING_INDEPENDENT_SOURCE_CONFIRMATION",
        "cases":report,
        "machine_cases":len(report),
        "published_source_mutated":False,
        "remaining_encoding_candidates_before_independent_signoff":len(report),
    }
    atomic_json(OUTPUT/"p3_encoding_two_visual_observations_v1.json",result)
    return result

if __name__=="__main__":
    data=run()
    print(json.dumps(data,ensure_ascii=False,indent=2))
