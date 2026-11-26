"""Build a *reversible* user-authorized OCR P0 shadow dataset and title overlay.

Authorization is the explicit user's CHAT approval of the three SHA-pinned
machine proposals. It is NOT human independent reference transcription for Gold.
Source PDFs, Canonical/Dataset production paths, Fuseki, candidate Gold and OCR
review CSVs remain unchanged. Stage output can be regression tested in isolation.

Usage:
    python -m scripts.apply_user_approved_ocr_p0_v2 --accept-chat-approval

Stage outputs:
    data/working/ocr_user_approved_p0_v2/<batch-id>/
      manifest.json, titles_overlay.json, datasets/<ds>/dataset.json,
      canonical/<s>/canonical.json, ... provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import ROOT, OUTPUT, sha_file, sha_text, load
from scripts.stage_approved_ocr_p0_v1 import exact_anchors

OUT = ROOT / "data/working/ocr_user_approved_p0_v2"
PROPOSALS = OUTPUT / "p0_machine_repair_proposals_v1.json"
OFFICIAL = ROOT / "data/collections/official_sources.json"
USER_AUTH = "USER_CHAT_EXPLICIT_APPROVAL_2026_11_24"
EXPECTED = {
    (9, 1, 63, "OCR_BLOCK_TEXT_SPACING_CORRECTION", "akite", "a kite"),
    (4, 1, 70, "UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION", "", "Our summer holidays"),
    (5, 2, 65, "UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION", "", "Our summer holidays"),
}
TEXT_FIELDS = ("normalized_text", "text", "cleaned_text", "vocabulary_headword",
               "assembled_text")

def die_unless(cond, explanation):
    if not cond:
        raise ValueError(explanation)

def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")

def select_source_block(dataset, sha, page, bid):
    matching_pages = [x for x in dataset["pages"] if int(x["page_number"]) == page]
    die_unless(len(matching_pages) == 1, "DUPLICATE_OR_MISSING_PAGE")
    matches = [x for x in matching_pages[0]["blocks"] if x["block_id"] == bid]
    die_unless(len(matches)==1, "DUPLICATE_OR_MISSING_DATASET_BLOCK")
    b=matches[0]
    die_unless(b["document_id"]==sha and int(b["page_number"])==page,
               "WRONG_SOURCE_BLOCK_OR_PAGE")
    return b

def canonical_block_variants(canonical, sha, page, bid):
    # Canonical intentionally duplicates block dictionaries in root blocks and
    # pages[*].blocks. Always update both, or the next ingestion could regress.
    pages=[x for x in canonical["pages"] if int(x["page_number"])==page]
    die_unless(len(pages)==1,"MISSING_CANONICAL_PAGE")
    root=[x for x in canonical["blocks"] if x["block_id"]==bid]
    local=[x for x in pages[0]["blocks"] if x["block_id"]==bid]
    die_unless(len(root)==len(local)==1,"CANONICAL_BLOCK_DUPLICATE_OR_MISSING")
    for x in root+local:
        die_unless(x["document_id"]==sha and int(x["page_number"])==page,
                   "CANONICAL_SOURCE_ANCHOR_MISMATCH")
    return root+local

def mutate_reviewed_text(block, before, after):
    die_unless(block["normalized_text"]==before,"OCR_BEFORE_TEXT_CHANGED")
    corrected=[]
    for name in TEXT_FIELDS:
        if block.get(name)==before:
            block[name]=after
            corrected.append(name)
    die_unless("normalized_text" in corrected,"EXPECTED_NORMALIZED_TEXT_EDIT")
    # Do not change raw_text, OCR recognition confidence, source line/image
    # evidence, bbox or original provenance. All such evidence remains raw.
    return corrected

def authorized_3(p):
    die_unless(len(p)==3,"EXPECTED_EXACTLY_THREE_APPROVED_P0_PROPOSALS")
    identities=set()
    for x in p:
        identities.add((int(x["grade"]), int(x["volume"]), int(x["pdf_page"]),
                        x["kind"],x.get("before_text",""), x["proposed_text"]))
        die_unless(x.get("approved") is False and not x.get("applied_to_canonical_or_fuseki"),
                   "MACHINE_PROPOSAL_UNEXPECTEDLY_ALREADY_APPLIED")
    die_unless(identities==EXPECTED,"PROPOSAL_SCOPE_CHANGED_UNEXPECTEDLY")

def stage(*, approval: bool, out_root=OUT) -> tuple[dict,Path]:
    die_unless(approval,"EXPLICIT_USER_CHAT_APPROVAL_REQUIRED")
    registered=load(OFFICIAL)["sources"]
    die_unless(len(registered)==16 and len({r["source_sha256"] for r in registered})==16,
               "OFFICIAL_16_SOURCE_INVENTORY_CHANGED")
    lookup={s["source_sha256"]:s for s in registered}
    proposals=load(PROPOSALS)["proposals"]
    authorized_3(proposals)
    for p in proposals:
        die_unless(p["source_sha256"] in lookup,"UNREGISTERED_PROPOSAL_SOURCE")
        entry=lookup[p["source_sha256"]]
        die_unless(entry["dataset_id"]==p["dataset_id"] and
                   (entry["grade"],entry["volume"])==(p["grade"],p["volume"]),
                   "PROPOSAL_BOOK_IDENTITY_CHANGED")
        exact_anchors(p)
    batch_tag=hashlib.sha256((sha_file(PROPOSALS)+"|"+sha_file(OFFICIAL)+"|"+USER_AUTH).encode()).hexdigest()[:18]
    final=out_root/("batch-"+batch_tag)
    if final.exists():
        meta=load(final/"manifest.json")
        die_unless(meta["proposal_sha256"]==sha_file(PROPOSALS)
                   and meta["official_sha256"]==sha_file(OFFICIAL)
                   and meta["authorization_basis"]==USER_AUTH,"EXISTING_SHADOW_BATCH_UNTRUSTED")
        for row in meta["sources"]:
            die_unless(sha_file(final/row["shadow_dataset_file"])==row["shadow_dataset_sha256"],
                       "EXISTING_SHADOW_DATASET_TAMPERED")
            die_unless(sha_file(final/row["shadow_canonical_file"])==row["shadow_canonical_sha256"],
                       "EXISTING_SHADOW_CANONICAL_TAMPERED")
        return meta,final

    out_root.mkdir(parents=True,exist_ok=True)
    temp=Path(tempfile.mkdtemp(prefix=".building-",dir=out_root))
    try:
        prepared={}
        approvals=[]
        derived_titles=[]
        source_edits=[]
        for item in proposals:
            sha=item["source_sha256"]
            reg=lookup[sha]
            ds_path=ROOT/"data/datasets"/reg["dataset_id"]/"dataset.json"
            ca_path=ROOT/"data/canonical"/("s-"+sha[:32])/"canonical.json"
            original_dataset_sha=sha_file(ds_path)
            original_canonical_sha=sha_file(ca_path)
            die_unless(original_dataset_sha==item["dataset_snapshot_sha256"],
                       "STAGING_SOURCE_DATASET_SNAPSHOT_CHANGED")
            if sha not in prepared:
                d=load(ds_path)
                c=load(ca_path)
                die_unless(d["source_sha256"]==sha and c["book"]["source_sha256"]==sha,
                           "SOURCE_IDENTITY_MISMATCH")
                prepared[sha]={
                    "dataset":d, "canonical":c,
                    "entry":reg, "input_dataset":ds_path, "input_canonical":ca_path,
                    "original_dataset_sha":original_dataset_sha,
                    "original_canonical_sha":original_canonical_sha,
                    "pages_before":d["total_pages"],"blocks_before":d["total_blocks"],
                }
            source=prepared[sha]
            d,c=source["dataset"],source["canonical"]
            before_blocks=[]
            for bid in item["source_block_ids"]:
                block=select_source_block(d,sha,item["pdf_page"],bid)
                canonical_variants=canonical_block_variants(c,sha,item["pdf_page"],bid)
                die_unless(all(x["normalized_text"]==block["normalized_text"]
                               for x in canonical_variants),
                           "SOURCE_CANONICAL_DATASET_DIFFERENT")
                before_blocks.append(block["normalized_text"])
            anchor={
                "proposal_id":item["proposal_id"],
                "source_sha256":sha,"dataset_id":reg["dataset_id"],
                "grade":reg["grade"],"volume":reg["volume"],"pdf_page":item["pdf_page"],
                "source_block_ids":item["source_block_ids"],
                "source_pdf_sha256":sha, "source_pdf":item["pdf_path"],
                "crop_image_sha256":item["pdf_image_sha256"],
                "authorization_basis":USER_AUTH,
                "independent_reference_transcription_completed":False,
                "human_gold_approval_created":False,
            }
            if item["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION":
                b=select_source_block(d,sha,item["pdf_page"],item["source_block_ids"][0])
                die_unless(b["normalized_text"]==item["before_text"]=="akite",
                           "WRONG_ORIGINAL_SPACING_TEXT")
                edit_fields=mutate_reviewed_text(b,item["before_text"],item["proposed_text"])
                for cblock in canonical_block_variants(c,sha,item["pdf_page"],b["block_id"]):
                    mutate_reviewed_text(cblock,item["before_text"],item["proposed_text"])
                source_edits.append({
                    **anchor,"change_kind":"REVIEWED_OCR_TEXT",
                    "before_text":item["before_text"],"after_text":item["proposed_text"],
                    "before_sha256":sha_text(item["before_text"]),
                    "after_sha256":sha_text(item["proposed_text"]),
                    "derived_dataset_fields_changed":edit_fields,
                    "immutable_raw_ocr_text_retained":True,
                })
            elif item["kind"]=="UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION":
                die_unless(before_blocks==item["before_text_parts"],
                           "TITLE_PARTS_DIFFER_FROM_PROPOSAL")
                actual=before_blocks[0]+" "+before_blocks[-1]
                die_unless(actual.casefold()==item["proposed_text"].casefold(),
                           "TITLE_RECONSTRUCTION_DOES_NOT_MATCH_FRAGMENTS")
                number=int(before_blocks[1])
                die_unless(number==int(item["unit_number"]),"UNIT_NUMBER_DIFFERENT")
                # Existing blocks are source proof; the title is a derived
                # *semantic record*, NOT a replacement for any one block.
                derived_titles.append({
                    **anchor,"change_kind":"DERIVED_UNIT_TITLE",
                    "unit_number":number,
                    "title":item["proposed_text"],
                    "raw_fragments":before_blocks,
                    "source_block_text_sha256":[sha_text(t) for t in before_blocks],
                    "source_fragments_kept_unchanged":True,
                })
            else:
                raise ValueError("UNSUPPORTED_SOURCE_CORRECTION_KIND")
            approvals.append(item["proposal_id"])
        meta_sources=[]
        for sha,payload in sorted(prepared.items()):
            d,c=payload["dataset"],payload["canonical"]
            die_unless(d["total_pages"]==payload["pages_before"] and
                       d["total_blocks"]==payload["blocks_before"],"BOOK_INVENTORY_CHANGED")
            for pg in d["pages"]:
                die_unless(len(pg["blocks"])==len({x["block_id"] for x in pg["blocks"]}),
                           "DUPLICATE_SHADOW_DATASET_BLOCK")
            die_unless(sum(len(pg["blocks"]) for pg in d["pages"])==d["total_blocks"],
                       "SHADOW_BLOCK_COUNT_MISMATCH")
            dest_ds=Path("datasets")/payload["entry"]["dataset_id"]/"dataset.json"
            dest_ca=Path("canonical")/("s-"+sha[:32])/"canonical.json"
            save_json(temp/dest_ds,d)
            save_json(temp/dest_ca,c)
            meta_sources.append({
                "source_sha256":sha,"grade":payload["entry"]["grade"],
                "volume":payload["entry"]["volume"],
                "dataset_id":payload["entry"]["dataset_id"],
                "original_dataset_sha256":payload["original_dataset_sha"],
                "original_canonical_sha256":payload["original_canonical_sha"],
                "shadow_dataset_file":dest_ds.as_posix(),
                "shadow_canonical_file":dest_ca.as_posix(),
                "shadow_dataset_sha256":sha_file(temp/dest_ds),
                "shadow_canonical_sha256":sha_file(temp/dest_ca),
                "total_pages":d["total_pages"],"total_blocks":d["total_blocks"],
            })
        save_json(temp/"unit_titles_overlay.json",{
            "status":"USER_APPROVED_DERIVED_TITLE_OVERLAY_UNPUBLISHED",
            "titles":derived_titles,
        })
        save_json(temp/"ocr_text_corrections.json",{
            "status":"USER_APPROVED_OCR_TEXT_OVERLAY_UNPUBLISHED",
            "edits":source_edits,
        })
        meta={
            "schema_version":2,
            "status":"USER_CHAT_APPROVED_SHADOW_READY_FOR_ISOLATED_QA_NOT_PRODUCTION",
            "authorization_basis":USER_AUTH,
            "authorization_source":"CURRENT_USER_CHAT_TURN",
            "approved_proposal_ids":approvals,
            "approval_scope":len(approvals),
            "independent_P4_ground_truth_exists":False,
            "human_Gold_approved_by_this_script":False,
            "original_source_pdf_changed":False,
            "production_canonical_or_dataset_changed":False,
            "production_fuseki_changed":False,
            "num_ocr_text_corrections":len(source_edits),
            "num_derived_unit_title_overlays":len(derived_titles),
            "originals_must_remain_sha_pinned":True,
            "proposal_sha256":sha_file(PROPOSALS),
            "official_sha256":sha_file(OFFICIAL),
            "sources":meta_sources,
            "shadow_dataset_correction_behavior":"normalized_text and matching derived text fields only; raw_text/ocr quality/provenance remain original",
            "rollback_instructions":"Delete this shadow batch folder; production data and Fuseki were never changed.",
        }
        save_json(temp/"manifest.json",meta)
        temp.rename(final)
        for row in meta_sources:
            entry=lookup[row["source_sha256"]]
            die_unless(sha_file(ROOT/"data/datasets"/entry["dataset_id"]/"dataset.json") ==
                       row["original_dataset_sha256"],"PRODUCTION_DATASET_MODIFIED_UNEXPECTEDLY")
            die_unless(sha_file(ROOT/"data/canonical"/("s-"+row["source_sha256"][:32])/"canonical.json") ==
                       row["original_canonical_sha256"],"PRODUCTION_CANONICAL_MODIFIED_UNEXPECTEDLY")
        return meta,final
    finally:
        if temp.exists():
            shutil.rmtree(temp)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-chat-approval",action="store_true",
                        help="Use user's explicit chat approval for exactly the three pinned P0 proposals")
    args=parser.parse_args()
    meta,batch=stage(approval=args.accept_chat_approval)
    print(json.dumps({
        "status":meta["status"],
        "shadow_batch":str(batch.relative_to(ROOT)),
        "approved_by_user_chat":meta["approval_scope"],
        "shadow_text_changes":meta["num_ocr_text_corrections"],
        "derived_title_overlays":meta["num_derived_unit_title_overlays"],
        "production_modified":meta["production_canonical_or_dataset_changed"],
        "Gold_approved":meta["human_Gold_approved_by_this_script"],
    },ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
