"""Build a source-hash-pinned visual review pack for every risky Gold SourceBlock.

Content `needs_review` and OCR `quality.needs_review` are independent flags.
The pack is *machine-assisted* and does not certify human review, change PDF
or replace Canonical/Dataset/KB answers. All output is ephemeral QA evidence.
"""
from __future__ import annotations
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageOps

from scripts.execute_ocr_gold_audit_v3 import ROOT, OUTPUT, load, sha_file, atomic_json

def csv_rows(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def candidate_crops(p2_rows, *, render=True):
    registry = load(ROOT / "data/collections/official_sources.json")["sources"]
    sources = {x["source_sha256"]: x for x in registry}
    out = []
    cache = {}
    source_pdf_verified = {}
    for row in p2_rows:
        sha = row["source_sha256"]
        source = sources.get(sha)
        if not source:
            raise ValueError("UNREGISTERED_GOLD_EVIDENCE")
        if sha not in cache:
            dataset = load(ROOT / "data/datasets" / source["dataset_id"] / "dataset.json")
            canonical = load(ROOT / "data/canonical" / ("s-" + sha[:32]) / "canonical.json")
            cache[sha] = (
                {int(pg["page_number"]): pg for pg in dataset["pages"]},
                {int(pg["page_number"]): pg for pg in canonical["pages"]},
            )
        pages, canonical_pages = cache[sha]
        pnum = int(row["page"])
        b = next((b for b in pages[pnum]["blocks"] if b["block_id"] == row["block_id"]), None)
        if not b:
            raise ValueError("GOLD_BLOCK_NOT_FOUND: " + row["block_id"])
        if b.get("normalized_text") != row["source_text"]:
            raise ValueError("GOLD_BLOCK_TEXT_CHANGED: " + row["block_id"])
        pdf_path = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
        if sha not in source_pdf_verified:
            source_pdf_verified[sha] = sha_file(pdf_path) == sha
            if not source_pdf_verified[sha]:
                raise ValueError("PDF_SHA_MISMATCH " + str(pdf_path))
        is_content_flag = bool(b.get("needs_review"))
        is_quality_flag = bool((b.get("quality") or {}).get("needs_review"))
        if not (is_content_flag or is_quality_flag):
            continue
        image_path = OUTPUT / "p0_gold_crops" / f"g{source['grade']:02d}v{source['volume']}_p{pnum:04d}_{b['block_id'][-5:]}.png"
        bbox = b.get("bbox") or (b.get("layout") or {}).get("bbox")
        bbox = bbox if isinstance(bbox, list) and len(bbox) in (4, 8) else None
        image_spatial_status = "UNAVAILABLE"
        crop_box = None
        if bbox:
            xs = bbox[0::2] if len(bbox) == 8 else [bbox[0], bbox[2]]
            ys = bbox[1::2] if len(bbox) == 8 else [bbox[1], bbox[3]]
            if min(xs) < 0 or min(ys) < 0 or max(xs) <= min(xs) or max(ys) <= min(ys):
                bbox = None
        if bbox and render:
            # Canonical render_scale defines OCR image-pixel coordinates.
            page_metadata = canonical_pages[pnum]
            render_scale = float(page_metadata.get("render_scale") or 1)
            with pymupdf.open(pdf_path) as pdf:
                page = pdf[pnum-1]
                pix = page.get_pixmap(matrix=pymupdf.Matrix(2.25, 2.25),alpha=False)
                image = Image.frombytes("RGB", [pix.width,pix.height], pix.samples)
            expected_width = float(page_metadata["width"]) * render_scale
            expected_height = float(page_metadata["height"]) * render_scale
            xs = bbox[0::2] if len(bbox) == 8 else [bbox[0], bbox[2]]
            ys = bbox[1::2] if len(bbox) == 8 else [bbox[1], bbox[3]]
            x0,x1 = min(xs) / expected_width * image.width, max(xs) / expected_width * image.width
            y0,y1 = min(ys) / expected_height * image.height, max(ys) / expected_height * image.height
            # Include adjacent words and line context, not only isolated glyphs.
            pad_x = max(65, (x1-x0)*1.5)
            pad_y = max(45, (y1-y0)*2.2)
            left=max(0,int(x0-pad_x)); right=min(image.width,math.ceil(x1+pad_x))
            top=max(0,int(y0-pad_y));bottom=min(image.height,math.ceil(y1+pad_y))
            if right-left>6 and bottom-top>6:
                crop_box = [left,top,right,bottom]
                crop=image.crop(tuple(crop_box))
                crop.thumbnail((820,460))
                crop.save(image_path if image_path.parent.exists() else make_parent(image_path))
                image_spatial_status = "APPROXIMATE_OCR_BBOX_TO_ORIGINAL_PDF"
        out.append({
            "grade":source["grade"],"volume":source["volume"],
            "source_filename":source["source_filename"], "source_sha256":sha,
            "dataset_id":source["dataset_id"],"pdf_page":pnum,
            "block_id":row["block_id"],"original_ocr_text":row["source_text"],
            "content_classification_flag":is_content_flag,
            "ocr_quality_flag":is_quality_flag,
            "ocr_quality_reasons":(b.get("quality") or {}).get("review_reasons") or [],
            "ocr_confidence":(b.get("quality") or {}).get("confidence"),
            "unit_title_candidates":row.get("unit_title_candidates") or "",
            "priority":"P0_BOTH" if (is_content_flag and is_quality_flag) else
                       "P0_OCR_QUALITY" if is_quality_flag else "P0_CONTENT",
            "pdf_sha_verified":True,
            "pdf_source":str(pdf_path.relative_to(ROOT)),
            "pdf_page_preview":row["original_pdf_render"],
            "crop_image":str(image_path.relative_to(ROOT)) if image_spatial_status!="UNAVAILABLE" else None,
            "image_spatial_status":image_spatial_status,
            "source_bbox":bbox, "rendered_crop_box":crop_box,
            "machine_assisted_observation": "",
            "proposed_replacement_text": "",
            "human_source_review_status":"PENDING_INDEPENDENT_PDF_REVIEW",
            "human_approval":False,
        })
    out.sort(key=lambda row:(0 if row["priority"]=="P0_BOTH" else
                             1 if row["priority"]=="P0_OCR_QUALITY" else 2,
                             row["grade"],row["volume"],row["pdf_page"],row["block_id"]))
    return out

def make_parent(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    return path

def contacts(records, per_sheet=12):
    sheets=[]
    cols=3
    cell_w,cell_h=570,390
    for start in range(0,len(records),per_sheet):
        subset=records[start:start+per_sheet]
        rows=math.ceil(len(subset)/cols)
        canvas=Image.new("RGB",(cols*cell_w+16,rows*cell_h+16),"white")
        pen=ImageDraw.Draw(canvas)
        for idx,case in enumerate(subset):
            x=16+(idx%cols)*cell_w;y=12+(idx//cols)*cell_h
            descriptor=f"G{case['grade']}V{case['volume']} PDF p{case['pdf_page']} OCR: {case['original_ocr_text'][:34]}"
            pen.text((x+8,y+8),descriptor,fill="black")
            pen.text((x+8,y+29),f"{case['priority']}  {case['block_id'][-23:]}",fill="#444444")
            if case.get("crop_image"):
                crop=Image.open(ROOT/case["crop_image"]).convert("RGB")
                crop.thumbnail((cell_w-20,cell_h-70))
                canvas.paste(crop,(x+10+(cell_w-20-crop.width)//2,y+63))
        path=OUTPUT/f"p0_gold_crop_contact_{start//per_sheet+1:02d}.jpg"
        canvas.save(path,quality=90,optimize=True)
        sheets.append(str(path.relative_to(ROOT)))
    return sheets

def main():
    p2=csv_rows(OUTPUT/"p2_gold_95_review.csv")
    pack=candidate_crops(p2,render=True)
    if len(pack)!=35:
        raise ValueError(f"EXPECTED_UNION_35_NOT_{len(pack)}")
    counts=Counter(row["priority"] for row in pack)
    sheets=contacts(pack)
    report={
        "schema_version":1,
        "status":"P0_MACHINE_VISUAL_REVIEW_PACK_PENDING_HUMAN_GOLD_APPROVAL",
        "all_gold_blocks":len(p2),
        "p0_distinct_gold_blocks":len(pack),
        "p0_breakdown":dict(counts),
        "proposals_unpublished":True,
        "human_approved":0,
        "contact_sheets":sheets,
        "items":pack,
    }
    atomic_json(OUTPUT/"p0_gold_35_visual_review_pack.json",report)
    print(json.dumps({k:v for k,v in report.items() if k!="items"},ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
