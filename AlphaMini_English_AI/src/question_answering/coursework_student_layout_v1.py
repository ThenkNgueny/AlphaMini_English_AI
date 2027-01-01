"""Visual-source exercise layout overlay, independent of answer keys."""
from pathlib import Path
from functools import lru_cache
import json,hashlib
from .coursework_content_enrichment_v1 import _source_pdf_ok,_physical_blocks

PATH=Path(__file__).resolve().parents[2]/"data/reviewed/coursework_student_layout_v1.json"

@lru_cache(maxsize=2)
def _records(stamp):
    data=json.loads(PATH.read_text("utf8"))
    return data.get("records",{}) if data.get("schema")==1 else {}

def apply_student_layout(row,readback):
    if not PATH.is_file():return row
    try:
        r=_records(PATH.stat().st_mtime_ns).get(row.get("block"))
        if not r or r.get("review_status")!="MODEL_VISUAL_PDF_NOT_HUMAN_GOLD":return row
        if any(r.get(k)!=row.get(k) for k in ("graph","grade","volume","unit","page")):return row
        def identity(blocks):
            return [(b.get("block"),b.get("text")) for b in blocks or []]
        original=(r.get("raw_label")==row.get("label") and identity(r.get("anchor_instruction"))==identity(row.get("instruction_blocks")))
        # A geometry row may omit the bbox field retained by the visual
        # ledger. Match exact block IDs and source text, not optional shape.
        full=(identity(row.get("instruction_blocks"))==identity(r.get("instruction_blocks")) and
              row.get("label") in {r.get("visual_label")," ".join(b["text"] for b in r["instruction_blocks"])})
        if not (original or full):return row
        sha=str(row["graph"]).rsplit(":",1)[-1]
        if sha!=r["source_sha256"] or not _source_pdf_ok(sha):return row
        blocks=[*r["instruction_blocks"],*r["content_blocks"]]
        if not _physical_blocks(row["graph"],row["page"],blocks,readback):return row
        if not r.get("visual_label") or not all(isinstance(x,str) and x.strip() for x in r["visual_lines"]):return row
    except (OSError,KeyError,ValueError,TypeError):return row
    out=dict(row,original_content_blocks=row.get("content_blocks",[]),
             label=r["visual_label"],instruction_blocks=r["instruction_blocks"],
             content_blocks=r["content_blocks"],content_lines=r["visual_lines"],
             student_layout_reviewed=True)
    out["missing"]=[m for m in row.get("missing",[]) if m not in {"layout_unverified","ocr_instruction","ocr_spacing"}]
    if not out["missing"]:out["status"]="text_candidate"
    visible={b["block"] for b in blocks}
    for key in ("exercise_continuation_blocks","exercise_reference_blocks"):
        if key in out:out[key]=[b for b in out[key] if b["block"] not in visible]
    return out


def student_layout_digest(row):
    """Digest only a current source-checked visual rendering."""
    review=_records(PATH.stat().st_mtime_ns).get(row.get("block")) if PATH.is_file() else None
    if not review:return None
    rendered=apply_student_layout(row,None)
    if not rendered.get("student_layout_reviewed"):return None
    payload=json.dumps([rendered["label"],rendered["content_lines"]],ensure_ascii=False,separators=(",",":"))
    return {"source_sha256":review["source_sha256"],"page":review["page"],
            "layout_digest":hashlib.sha256(payload.encode()).hexdigest(),
            "page_render_sha256":review["page_render_sha256"],"human_gold":False}
