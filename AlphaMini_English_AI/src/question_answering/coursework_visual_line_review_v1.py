"""Source-specific visual corrections, isolated from raw evidence and Gold."""
import json,re,hashlib
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
from .coursework_content_enrichment_v1 import _source_pdf_ok
PATH=Path(__file__).resolve().parents[2]/"data/reviewed/coursework_visual_line_review_v1.json"

@lru_cache(maxsize=2)
def _read(stamp):
    data=json.loads(PATH.read_text("utf8"))
    return data["sources"] if data.get("schema")==1 and data.get("human_gold") is False else {}

def visual_line_corrections(row):
    if not PATH.is_file():return {}
    sha=str(row.get("graph","")).rsplit(":",1)[-1]
    if row.get("graph")!="urn:alphamini:kb-v3:source:"+sha or not re.fullmatch(r"[0-9a-f]{64}",sha):return {}
    data=_read(PATH.stat().st_mtime_ns).get(sha,{})
    if not data:return {}
    checked=None;by_text=defaultdict(set)
    for b in [*row.get("instruction_blocks",[]),*row.get("content_blocks",[]),*row.get("activity_blocks",[])]:
        bid=b.get("block","");old=b.get("text","");new=old
        item=data.get(bid,{})
        match=re.fullmatch("d"+sha[:24]+r"-p(\d+)-b\d+",bid)
        if match and item.get("page")==int(match.group(1)) and item.get("original")==old and item.get("status")=="MODEL_VISUAL_PDF_LINE_NOT_HUMAN_GOLD" and re.fullmatch(r"[a-f0-9]{64}",item.get("crop_sha256","")) and len(item.get("crop_pdf_rect",[]))==4 and item.get("replacement"):
            if checked is None:checked=_source_pdf_ok(sha)
            if checked:new=item["replacement"]
        by_text[old].add(new)
    return {k:next(iter(v)) for k,v in by_text.items() if len(v)==1 and next(iter(v))!=k}
