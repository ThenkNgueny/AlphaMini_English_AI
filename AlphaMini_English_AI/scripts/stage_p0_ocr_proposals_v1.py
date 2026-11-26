"""Prepare source-bound machine OCR/Unit-title proposals without publishing them.

Only defects visually inspected on original PDF renders are listed. No reviewer
identity, Ground Truth or Gold approval is manufactured by this script.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, load, sha_file, sha_text, atomic_json

POSSIBLE_SPACING_DEFECT = {
    "grade": 9, "volume": 1, "page": 63,
    "original_text": "akite", "proposed_text": "a kite",
    "observation": "PDF p63 clearly prints 'a kite'; OCR joined the two words into 'akite'.",
    "risk": "Word boundary corruption can contaminate word search and contextual QA.",
}

def proposals() -> dict:
    p0 = load(OUTPUT / "p0_gold_35_visual_review_pack.json")
    titles = load(OUTPUT / "p2_unit_title_reconstruction_proposals_v1.json")
    official = load(ROOT / "data/collections/official_sources.json")
    by_book = {(int(s["grade"]), int(s["volume"])): s for s in official["sources"]}
    out = []
    defect = POSSIBLE_SPACING_DEFECT
    src = by_book[(defect["grade"], defect["volume"])]
    hit = [b for b in p0["items"] if
           (int(b["grade"]), int(b["volume"]), int(b["pdf_page"]),b["original_ocr_text"])
           == (defect["grade"],defect["volume"],defect["page"],defect["original_text"])]
    if len(hit)!=1:
        raise ValueError("MACHINE_DEFECT_EVIDENCE_CHANGED")
    case=hit[0]
    original=ROOT/case["pdf_source"]
    image=ROOT/case["crop_image"]
    if sha_file(original)!=src["source_sha256"] or not image.is_file():
        raise ValueError("PDF_SHA_OR_IMAGE_MISSING")
    out.append({
        "proposal_id":"p0-ocr-spacing-"+case["block_id"][-12:],
        "kind":"OCR_BLOCK_TEXT_SPACING_CORRECTION",
        "grade":defect["grade"],"volume":defect["volume"],
        "source_sha256":src["source_sha256"],
        "dataset_id":src["dataset_id"],
        "pdf_page":defect["page"],
        "source_block_ids":[case["block_id"]],
        "before_text":defect["original_text"],
        "before_text_sha256":sha_text(defect["original_text"]),
        "proposed_text":defect["proposed_text"],
        "visual_observation":defect["observation"],
        "risk":defect["risk"],
        "pdf_path":case["pdf_source"],
        "pdf_image_path":case["crop_image"],
        "pdf_image_sha256":sha_file(image),
        "dataset_snapshot_sha256":sha_file(ROOT/"data/datasets"/src["dataset_id"]/"dataset.json"),
        "status":"MACHINE_CANDIDATE_PENDING_INDEPENDENT_PDF_REVIEW",
        "approved":False,
        "applied_to_canonical_or_fuseki":False,
    })
    for item in titles["proposals"]:
        b=by_book[(item["grade"],item["volume"])]
        sha=b["source_sha256"]
        src_p=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        if sha_file(src_p)!=sha:
            raise ValueError("TITLE_SOURCE_PDF_SHA_CHANGED")
        dataset=load(ROOT/"data/datasets"/b["dataset_id"]/"dataset.json")
        page=next((p for p in dataset["pages"] if p["page_number"]==item["pdf_page"]),None)
        if not page:
            raise ValueError("TITLE_PDF_PAGE_MISSING")
        blocks={bl["block_id"]:bl for bl in page["blocks"]}
        if len(item["existing_block_ids"])!=3:
            raise ValueError("THREE_SOURCE_BLOCKS_REQUIRED")
        for block_id, expected in zip(item["existing_block_ids"],item["existing_block_texts"]):
            if block_id not in blocks or blocks[block_id]["normalized_text"]!=expected:
                raise ValueError("TITLE_SOURCE_TEXT_CHANGED")
        img=OUTPUT/"pdf_pages"/f"g{item['grade']:02d}v{item['volume']}_p{item['pdf_page']:04d}.png"
        if not img.is_file():
            raise ValueError("MISSING_TITLE_PDF_RENDER: "+str(img))
        out.append({
            "proposal_id":f"p0-unit-title-g{item['grade']}v{item['volume']}-u{item['unit_number']}",
            "kind":"UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION",
            "grade":item["grade"],"volume":item["volume"],
            "source_sha256":sha,
            "dataset_id":b["dataset_id"],"pdf_page":item["pdf_page"],
            "unit_number":item["unit_number"],
            "source_block_ids":item["existing_block_ids"],
            "before_text_parts":item["existing_block_texts"],
            "before_text_parts_sha256":[sha_text(s) for s in item["existing_block_texts"]],
            "proposed_text":item["proposed_full_unit_title"],
            "visual_observation":"Unit title is split around its number, and PDF shows full multiline heading.",
            "risk":"Single heading fragment may be incorrectly exposed as complete Unit title.",
            "pdf_path":str(src_p.relative_to(ROOT)),
            "pdf_image_path":str(img.relative_to(ROOT)),
            "pdf_image_sha256":sha_file(img),
            "dataset_snapshot_sha256":sha_file(ROOT/"data/datasets"/b["dataset_id"]/"dataset.json"),
            "status":"MACHINE_CANDIDATE_PENDING_INDEPENDENT_PDF_REVIEW",
            "approved":False,
            "applied_to_canonical_or_fuseki":False,
        })
    result={
        "schema_version":1,
        "status":"MACHINE_SOURCE_ANCHORED_REPAIRS_STAGED_NOT_APPROVED",
        "machine_candidate_count":len(out),
        "human_approved":0,
        "corpus_or_fuseki_modified":False,
        "proposals":out,
    }
    if len(out)!=3:
        raise ValueError("EXPECTED_THREE_INDEPENDENT_PROPOSALS")
    atomic_json(OUTPUT/"p0_machine_repair_proposals_v1.json",result)
    return result

def main():
    result=proposals()
    print(json.dumps({
        "status":result["status"],
        "machine_proposals":result["machine_candidate_count"],
        "proposals":[{"id":c["proposal_id"],"kind":c["kind"],
                      "grade":c["grade"],"page":c["pdf_page"],"text":c["proposed_text"]}
                     for c in result["proposals"]]
    },ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
