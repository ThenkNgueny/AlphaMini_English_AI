"""Visually reviewed, reusable printed communication patterns.

A slash in an ordinary English sentence remains disallowed. A textbook
pronoun-choice pattern is a different written teaching artifact: accept it
only from a typed, registered, exact PDF SourceBlock with visual proof. No
benchmark IDs, expected answers or query strings enter this contract.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re

from .source_sentence_quality_v3 import sentence_quality_score

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data/reviewed/source_representative_patterns_v1.json"
CHOICES = {("he","she"), ("she","he"), ("him","her"), ("her","him"),
           ("his","her"), ("her","his"), ("his","hers"), ("hers","his")}
PAIR = re.compile(r"\b([A-Za-z]+)\s*/\s*([A-Za-z]+)\b")

def is_pronoun_choice_pattern(text):
    """Every alternative must independently pass the ordinary quality gate."""
    if not isinstance(text,str) or text.count("/") != 1:
        return False
    matches=list(PAIR.finditer(text))
    if len(matches)!=1:return False
    m=matches[0]
    if (m[1].lower(),m[2].lower()) not in CHOICES:return False
    return all(sentence_quality_score(text[:m.start()]+part+text[m.end():]) is not None
               for part in (m[1],m[2]))

def digest(data):
    return hashlib.sha256(data).hexdigest()

@lru_cache(maxsize=4)
def _read_records(mtime,size):
    data=json.loads(LEDGER.read_text("utf8"))
    if data.get("schema_version")!=1 or data.get("human_gold_approved") is not False:return ()
    return tuple(x for x in (data.get("records") or ()) if isinstance(x,dict))

def records():
    try:
        s=LEDGER.stat()
        return _read_records(s.st_mtime_ns,s.st_size)
    except (ValueError,OSError,TypeError):return ()

@lru_cache(maxsize=32)
def _physical_proof(path,mtime,size,sha,page,rect,scale,width,height,crop_sha):
    import pymupdf
    p=Path(path)
    if digest(p.read_bytes())!=sha:return False
    with pymupdf.open(p) as d:
        pix=d[page-1].get_pixmap(matrix=pymupdf.Matrix(scale,scale),
            clip=pymupdf.Rect(*rect),colorspace=pymupdf.csRGB,alpha=False)
        return (pix.width,pix.height,digest(pix.samples))==(width,height,crop_sha)

def verified_pattern(reader,book,unit,page,block_id,text):
    """Return a reviewed record only for the exact registered PDF and scope."""
    if not is_pronoun_choice_pattern(text):return None
    try:
        sha=book.source_sha256
        page=int(page);unit=int(unit)
        rec=next((r for r in records() if
          (r.get("source_sha256"),r.get("grade"),r.get("volume"),r.get("unit"),r.get("page"),r.get("block_id"),r.get("source_text"))==
          (sha,book.grade,book.volume,unit,page,block_id,text)
          and r.get("visual_checked") is True
          and r.get("form")=="printed_pronoun_choice_pattern"
          and r.get("provenance")=="AI_VISUAL_PDF_SOURCE_REVIEW_NOT_GOLD"
          and r.get("source_text_sha256")==digest(text.encode("utf8"))),None)
        if not rec:return None
        if reader.registered_source(book.grade,book.volume).source_sha256!=sha:return None
        if reader._unit_pages(book).get(page)!=unit:return None
        pdata=next((p for p in reader._dataset(book)["pages"] if int(p["page_number"])==page),None)
        if not pdata:return None
        block=next((b for b in pdata["blocks"] if b.get("block_id")==block_id),None)
        if not block or block.get("content_type")!="sentence_pattern" or block.get("normalized_text")!=text or block.get("provenance",{}).get("source_sha256")!=sha:return None
        pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        stat=pdf.stat()
        if not _physical_proof(str(pdf),stat.st_mtime_ns,stat.st_size,sha,page,tuple(rec["crop_rect"]),rec["render_scale"],rec["crop_width"],rec["crop_height"],rec["crop_rgb_sha256"]):return None
        return dict(rec)
    except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError,AttributeError):return None

def verified_row(reader,book,unit,row):
    """Verify actual display and unchanged raw source before using the pattern."""
    if (row.get("sentence_form")!="printed_pronoun_choice_pattern"
        or row.get("sentence_origin")!="source_pdf" or row.get("source_type")!="verified_source_block"
        or row.get("kind")!="usage_example" or row.get("graph")!="urn:alphamini:kb-v3:source:"+book.source_sha256
        or str(row.get("grade"))!=str(book.grade) or str(row.get("volume"))!=str(book.volume)
        or str(row.get("unit_number"))!=str(unit) or row.get("display_label")!=row.get("label")):return None
    return verified_pattern(reader,book,unit,row.get("page"),row.get("block"),row.get("label"))
