"""Grounded POS/gloss WordSense triage across the 16 official Global Success PDFs.

This does not invent senses from overlapping spelling. Any unverified OCR
gloss/POS stays a reviewer proposal; only explicitly printed Wordlist cells
are included, with precise SHA/page/SourceBlock evidence.
"""
from __future__ import annotations
from collections import defaultdict,Counter
import json,re
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, normalize_headword, _visually_checked_overrides,
)

SOURCE=Path("data/rdf/v3/semantic/review_queue.json")
OUT=Path("data/reports/gs_1_12_pos_wordsense_evidence_review.json")
POS_RE=re.compile(r"\((n|v|adj|adv|prep|pron|det|conj|pl)\)\s*$",re.I)


def build():
    lexical=json.loads(SOURCE.read_text('utf8'))
    candidates=lexical["candidates"]
    shared={x["form"]:x for x in candidates}
    print("SHARED_FORMS",len(shared),flush=True)
    glossary=defaultdict(list)
    source_count=0
    for group in build_collections()["collections"]:
        for child in group["children"]:
            folder=Path("data/datasets")/child["dataset_id"]
            keys=validate_disk_dataset(folder)
            if not keys.complete or keys.sha256!=child["source_sha256"]:
                raise ValueError("Cross-source glossary identity mismatch")
            d=json.loads((folder/"dataset.json").read_text('utf8'))
            source_count+=1
            rows=glossary_rows_for_term(
                d,None,grade=group["grade"],volume=child["volume"]
            )
            source_blocks={b["block_id"] for p in d["pages"] for b in p["blocks"]}
            for row in rows:
                form=normalize_headword(row.word)
                if form not in shared:
                    continue
                if not row.parts or any(bid not in source_blocks for _,bid,_ in row.parts):
                    raise ValueError("Glossary proposal with invalid source evidence")
                fixed_gloss,fixed_ipa,visually_checked=_visually_checked_overrides(row)
                pos_match=POS_RE.search(row.word)
                proposal={
                    "grade":group["grade"],"volume":child["volume"],
                    "source_sha256":keys.sha256,
                    "pdf_page":row.page,
                    "headword_ocr":row.word,
                    "part_of_speech_printed":pos_match.group(1).lower() if pos_match else None,
                    "meaning_vi_ocr":row.meaning_ocr,
                    "ipa_ocr":row.ipa_ocr,
                    "source_blocks":[{"field":field,"id":block,
                        "verbatim_text":text} for field,block,text in row.parts],
                    "human_image_checked":bool(visually_checked),
                    "corrected_meaning_vi":fixed_gloss,
                    "corrected_ipa":fixed_ipa,
                    "approval_status":"SOURCE_IMAGE_CHECKED" if visually_checked
                                      else "AWAITING_SOURCE_PDF_REVIEW",
                }
                glossary[form].append(proposal)
    out=[]
    for form,record in sorted(shared.items()):
        entries=glossary.get(form,[])
        explicit_parts=sorted({x["part_of_speech_printed"] for x in entries
                               if x["part_of_speech_printed"]})
        meanings=sorted({x["corrected_meaning_vi"] or x["meaning_vi_ocr"]
                         for x in entries
                         if x["corrected_meaning_vi"] or x["meaning_vi_ocr"]})
        checked=sum(x["human_image_checked"] for x in entries)
        # Evidence-only: agreement of unreviewed OCR glosses cannot prove
        # identical WordSense or authorize owl:sameAs.
        out.append({
            "form":form,
            "different_source_pdfs":len(record["datasets"]),
            "lexical_occurrences":record["occurrences"],
            "glossary_source_rows":len(entries),
            "explicit_printed_pos_candidates":explicit_parts,
            "source_meaning_candidates_vi":meanings,
            "human_checked_rows":checked,
            "proof_rows":entries,
            "word_sense_equivalence":"UNVERIFIED",
            "proposed_action":(
                "COMPARE_PRINTED_POS_AND_MEANING"
                if len(entries)>1 else
                "INSUFFICIENT_SOURCE_GLOSSARY_EVIDENCE"
            ),
            "approve_word_sense_automatically":False,
        })
    report={
        "status":"SOURCE_GLOSSARY_POS_SENSE_TRIAGE_READY",
        "source_datasets":source_count,
        "shared_forms":len(out),
        "forms_with_glossary_source_proof":sum(bool(x["glossary_source_rows"]) for x in out),
        "forms_with_multiple_glossary_proofs":sum(x["glossary_source_rows"]>1 for x in out),
        "forms_with_printed_pos_candidates":sum(bool(x["explicit_printed_pos_candidates"]) for x in out),
        "forms_with_human_checked_glossary":sum(bool(x["human_checked_rows"]) for x in out),
        "word_sense_certified":False,
        "no_auto_sameas":True,
        "candidates":out,
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".pending")
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    tmp.replace(OUT)
    print("SENSE_TRIAGE_SUMMARY",{k:v for k,v in report.items() if k!="candidates"},flush=True)
    return report


if __name__=="__main__":build()
