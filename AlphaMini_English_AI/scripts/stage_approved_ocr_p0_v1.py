"""Fail-closed review->isolated staged overlay for P0 OCR/Unit-title proposals.

Review decisions are entered independently by a named human inspecting the
original SHA-verified source PDF. This command cannot produce a Gold approval,
change original Dataset/Canonical, or publish RDF/Fuseki. It prepares proposed
staged overlays only when all source anchors and attestations are consistent.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, atomic_json, load, sha_file, sha_text

TEMPLATE=OUTPUT/"p0_repair_human_review.csv"
STAGED=OUTPUT/"p0_human_reviewed_overlay_staging_v1.json"
GATE=OUTPUT/"p0_repair_review_gate_v1.json"
COLUMNS=(
    "proposal_id","kind","source_sha256","pdf_page","source_block_ids",
    "source_text_digest","proposed_text","decision","reviewer_name","pdf_sha_checked",
    "pdf_printed_text_checked","pdf_layout_checked","reference_text_from_pdf",
    "review_note","reviewed_on","independent_reviewer_attestation",
)
NO_AUTO_APPROVE={
    "","AUTO","AI","GPT","LLM","TEST","TEST HUMAN","AUTOMATED","MACHINE",
    "OPENAI","CHATGPT",
}
ACCEPTED={"APPROVED_CORRECTION","APPROVED_RECONSTRUCTION"}
ALL_DECISIONS=ACCEPTED|{"REJECTED","DEFERRED","PENDING"}

def exact_anchors(rec:dict)->dict:
    """Recheck SHA(PDF/Dataset/source block text/image) before accepting a review."""
    sha=rec["source_sha256"]
    original=ROOT/rec["pdf_path"]
    if sha_file(original)!=sha:
        raise ValueError("ORIGINAL_PDF_SHA_MISMATCH")
    png=ROOT/rec["pdf_image_path"]
    if sha_file(png)!=rec["pdf_image_sha256"]:
        raise ValueError("PDF_RENDER_EVIDENCE_SHA_MISMATCH")
    dataset=ROOT/"data/datasets"/rec["dataset_id"]/"dataset.json"
    if sha_file(dataset)!=rec["dataset_snapshot_sha256"]:
        raise ValueError("DATASET_CHANGED_SINCE_REVIEW_PROPOSAL")
    d=load(dataset)
    page=next((p for p in d["pages"] if int(p["page_number"])==int(rec["pdf_page"])),None)
    if not page:
        raise ValueError("MISSING_PDF_PAGE_IN_DATASET")
    lookup={b["block_id"]:b for b in page["blocks"]}
    for block_id in rec["source_block_ids"]:
        if block_id not in lookup:
            raise ValueError("STAGE_REFERENCES_MISSING_SOURCE_BLOCK")
        source=lookup[block_id]
        if source.get("document_id")!=sha or int(source.get("page_number",-1))!=rec["pdf_page"]:
            raise ValueError("SOURCE_BLOCK_WRONG_DOCUMENT_OR_PAGE")
    if rec["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION":
        if len(rec["source_block_ids"])!=1 or rec["before_text_sha256"]!=sha_text(
            lookup[rec["source_block_ids"][0]]["normalized_text"]
        ):
            raise ValueError("OCR_SOURCE_TEXT_SHA_MISMATCH")
    elif rec["kind"]=="UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION":
        if len(rec["source_block_ids"])!=3:
            raise ValueError("UNIT_TITLE_MUST_HAVE_THREE_SOURCE_BLOCKS")
        for idx,block_id in enumerate(rec["source_block_ids"]):
            if rec["before_text_parts_sha256"][idx]!=sha_text(lookup[block_id]["normalized_text"]):
                raise ValueError("TITLE_SOURCE_TEXT_SHA_MISMATCH")
    else:
        raise ValueError("UNSUPPORTED_PROPOSAL_KIND")
    return lookup

def create_template(proposals:list[dict], *, overwrite=False):
    if TEMPLATE.exists() and not overwrite:
        return
    rows=[]
    for rec in proposals:
        original_hash=(rec.get("before_text_sha256") or
                       sha_text("\u241f".join(rec.get("before_text_parts") or [])))
        rows.append({
            "proposal_id":rec["proposal_id"],"kind":rec["kind"],
            "source_sha256":rec["source_sha256"],"pdf_page":rec["pdf_page"],
            "source_block_ids":"|".join(rec["source_block_ids"]),
            "source_text_digest":original_hash,
            "proposed_text":rec["proposed_text"],
            "decision":"PENDING","reviewer_name":"","pdf_sha_checked":"",
            "pdf_printed_text_checked":"","pdf_layout_checked":"",
            "reference_text_from_pdf":"","review_note":"","reviewed_on":"",
            "independent_reviewer_attestation":"",
        })
    TEMPLATE.parent.mkdir(parents=True,exist_ok=True)
    with TEMPLATE.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=COLUMNS)
        w.writeheader();w.writerows(rows)

def csv_rows():
    with TEMPLATE.open(newline="",encoding="utf-8-sig") as f:
        r=csv.DictReader(f)
        if not set(COLUMNS).issubset(r.fieldnames or []):
            raise ValueError("REVIEW_TEMPLATE_COLUMN_REMOVED")
        return list(r)

def true_value(v)->bool:
    return str(v or "").strip().lower() in ("yes","true","1","checked")

def verified_human_review(row, proposal):
    decision=row["decision"].strip()
    if decision not in ALL_DECISIONS:
        raise ValueError("UNKNOWN_REVIEW_DECISION")
    if decision not in ACCEPTED:
        return False
    if (len((row["reviewer_name"] or "").strip())<4 or
        row["reviewer_name"].strip().upper() in NO_AUTO_APPROVE or
        len((row["review_note"] or "").strip())<22 or
        not all(true_value(row.get(f)) for f in (
            "pdf_sha_checked","pdf_printed_text_checked","pdf_layout_checked",
            "independent_reviewer_attestation"
        ))):
        raise ValueError("INDEPENDENT_SOURCE_ATTESTATION_MISSING: "+row["proposal_id"])
    if not (row.get("reviewed_on") or "").strip():
        raise ValueError("MISSING_REVIEW_DATE")
    try:
        from datetime import date
        date.fromisoformat(row["reviewed_on"].strip())
    except (ValueError,TypeError):
        raise ValueError("INVALID_REVIEW_DATE") from None
    truth=" ".join(str(row.get("reference_text_from_pdf") or "").split())
    proposed=" ".join(str(proposal["proposed_text"]).split())
    if truth!=proposed:
        raise ValueError("REVIEWER_TEXT_DOES_NOT_MATCH_PROPOSED_CORRECTION")
    if (proposal["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION"
            and decision!="APPROVED_CORRECTION"):
        raise ValueError("INVALID_APPROVAL_KIND_OCR")
    if (proposal["kind"]=="UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION"
            and decision!="APPROVED_RECONSTRUCTION"):
        raise ValueError("INVALID_APPROVAL_KIND_UNIT_TITLE")
    return True

def execute() -> dict:
    proposal_file=OUTPUT/"p0_machine_repair_proposals_v1.json"
    report=load(proposal_file)
    proposals=report["proposals"]
    if report.get("human_approved")!=0 or len(proposals)!=3:
        raise ValueError("UNEXPECTED_PROPOSAL_INVARIANTS")
    create_template(proposals)
    decisions=csv_rows()
    if len(decisions)!=len(proposals):
        raise ValueError("REVIEW_ROWS_DO_NOT_MATCH_PINNED_PROPOSALS")
    byid={p["proposal_id"]:p for p in proposals}
    if len(byid)!=len(proposals):
        raise ValueError("DUPLICATE_PROPOSAL_ID")
    staged=[];stats=Counter()
    for row in decisions:
        p=byid.get(row["proposal_id"])
        if p is None:
            raise ValueError("UNKNOWN_REVIEW_PROPOSAL_ID")
        original_hash=(p.get("before_text_sha256") or
                       sha_text("\u241f".join(p.get("before_text_parts") or [])))
        if (row["kind"]!=p["kind"] or row["source_sha256"]!=p["source_sha256"] or
                row["pdf_page"]!=str(p["pdf_page"]) or
                row["source_block_ids"]!="|".join(p["source_block_ids"]) or
                row["source_text_digest"]!=original_hash or
                row["proposed_text"]!=p["proposed_text"]):
            raise ValueError("TAMPERED_PROPOSAL_SOURCE_OR_TEXT")
        exact_anchors(p)
        outcome=row["decision"].strip()
        stats[outcome]+=1
        if not verified_human_review(row,p):
            continue
        staged.append({
            "schema_version":1,"kind":p["kind"],"source_sha256":p["source_sha256"],
            "dataset_id":p["dataset_id"],"dataset_snapshot_sha256":p["dataset_snapshot_sha256"],
            "pdf_page":p["pdf_page"],"source_block_ids":p["source_block_ids"],
            "original_pdf_path":p["pdf_path"],
            "original_pdf_sha256":p["source_sha256"],
            "original_pdf_render_sha256":p["pdf_image_sha256"],
            "proposed_text":p["proposed_text"],"source_text_before":
            p.get("before_text") or p.get("before_text_parts"),
            "reviewer":row["reviewer_name"].strip(),
            "review_date":row["reviewed_on"].strip(),
            "review_note":row["review_note"].strip(),
            "reviewer_attested_independent_pdf_comparison":True,
            "status":"STAGING_ONLY_NOT_PUBLISHED_OR_GOLD_APPROVED",
            "promotion_prohibited_until_SEMANTIC_GOLD_AND_RDF_REVALIDATION":True,
        })
    approval={
        "schema_version":1,
        "status":"STAGING_REVIEWED_NOT_PUBLISHED" if staged else "REVIEW_PENDING_NO_APPROVED_CORRECTIONS",
        "approved_p0_repairs_staged":len(staged),
        "pending_p0_repairs":len(proposals)-len(staged)-stats.get("REJECTED",0),
        "rejected_p0_repairs":stats.get("REJECTED",0),
        "review_decisions":dict(stats),
        "source_pdf_sha_verified":len({p["source_sha256"] for p in proposals}),
        "source_snapshot_unchanged":True,
        "production_dataset_or_fuseki_written":False,
        "human_gold_automatically_approved":False,
    }
    atomic_json(STAGED,{
        "status":approval["status"],"provenance":"REVIEWED_SOURCE_PDF_INDEPENDENT_ATTESTATIONS_ONLY",
        "source_proposal_document_sha256":sha_file(proposal_file),
        "edits":staged,
        "PUBLISHING": "DISABLED_OPERATOR_MUST_REEVALUATE_GOLD_KB_RAG",
    })
    atomic_json(GATE,approval)
    return approval

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reset-template",action="store_true",
                   help="Reset all pending reviewer decisions (explicit destructive operation)")
    args=p.parse_args()
    if args.reset_template:
        create_template(load(OUTPUT/"p0_machine_repair_proposals_v1.json")["proposals"],overwrite=True)
    result=execute()
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
