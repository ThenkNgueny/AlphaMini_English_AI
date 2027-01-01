"""Curated AI source-derived exercise solutions, not official publisher answer keys.

Identity is a source PDF SHA graph and printed instruction block. Before use, all
proof anchors are matched against the current registered source dataset.
No lookups on question strings; no model-invented solutions on retrieval.
"""
from __future__ import annotations
import json,re
from functools import lru_cache
from pathlib import Path
from src.data_source import source_dataset_path
from .coursework_index_v1 import cells

ROOT=Path(__file__).resolve().parents[2]
KEY_PATH=ROOT/"data/working/coursework_answer_keys_v1/derived_keys.json"
CLASSIFICATION_PATH=ROOT/"data/reviewed/coursework_text_answer_classification_v1.json"
_GRAPH=re.compile(r"^urn:alphamini:kb-v3:source:([0-9a-f]{64})$")
_OPEN=re.compile(r"^(?:\d+[.)]?\s*)?(?:write|talk|discuss|ask and answer|interview|complete the sentences).{0,130}\b(?:yourself|your (?:friends?|family|favourite|favorite|own|holiday|hobbies|personal|trip|birthday|opinion|free time|school|partner)|for yourself)\b",re.I)

@lru_cache(maxsize=4)
def _load(path,stamp):
    data=json.loads(Path(path).read_text(encoding="utf8"))
    if data.get("schema_version")!=1:raise ValueError("Unsupported answer-key schema")
    out={}
    for k in data["keys"]:
        identity=(k["graph"],int(k["page"]),k["block"])
        if identity in out or k.get("official") is not False or k.get("status") not in {"source_derived","source_derived_partial"}:
            raise ValueError("Invalid derived key")
        out[identity]=k
    return out

@lru_cache(maxsize=20)
def _proof_pages(path,stamp,sha):
    data=json.loads(Path(path).read_text(encoding="utf8"))
    if data["source_sha256"]!=sha:raise ValueError("Source SHA mismatch")
    return {int(p["page_number"]):{x.id:x.text for x in cells(p)} for p in data["pages"]}

def _source(row):
    m=_GRAPH.fullmatch(str(row.get("graph","")))
    if not m:return None
    p=source_dataset_path(m.group(1))
    return _proof_pages(str(p),p.stat().st_mtime_ns,m.group(1)).get(int(row["page"]),{})


def _grid_matches(grid,word):
    """All contiguous word paths in the eight straight-line directions."""
    if not isinstance(grid,list) or not grid or any(not isinstance(x,str) or len(x)!=len(grid[0]) or not re.fullmatch("[a-z]+",x) for x in grid):return set()
    if not isinstance(word,str) or len(word)<2 or not re.fullmatch("[a-z]+",word):return set()
    h,w=len(grid),len(grid[0]);out=set()
    for y in range(h):
        for x in range(w):
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    if dy==dx==0:continue
                    ey=y+(len(word)-1)*dy;ex=x+(len(word)-1)*dx
                    if 0<=ey<h and 0<=ex<w and "".join(grid[y+j*dy][x+j*dx] for j in range(len(word)))==word:
                        out.add((y+1,x+1,ey+1,ex+1))
    return out

def _wordsearch_valid(row,rec):
    from .coursework_content_enrichment_v1 import enrich_content,VISUAL
    from .coursework_index_v1 import book_index
    visual=rec.get("visual_source") or {}
    sha=row["graph"].rsplit(":",1)[-1]
    if visual.get("source_sha256")!=sha or visual.get("page")!=row["page"]:return False
    if not re.fullmatch("[0-9a-f]{64}",str(visual.get("page_render_sha256",""))):return False
    canonical=next((r for r in book_index(row["graph"])["items"] if r["page"]==row["page"] and r["block"]==rec["block"]),None)
    if canonical is None:return False
    enriched=enrich_content(canonical)
    if enriched.get("content_provenance")!=VISUAL or enriched.get("content_page_render_sha256")!=visual["page_render_sha256"] or enriched.get("content_lines")!=visual.get("visual_lines"):return False
    # Transcribed letters and word bank must be exactly the same as the
    # SHA-validated visual display overlay, and every path is recomputed.
    grid=visual.get("grid");solutions=visual.get("solutions")
    if not isinstance(grid,list) or not isinstance(solutions,dict) or len(solutions)!=8:return False
    lines=visual["visual_lines"]
    if len(lines)!=2+len(grid) or lines[0]!="Word bank: "+", ".join(solutions):return False
    if lines[2:]!=[f"{i}. "+" ".join(r) for i,r in enumerate(grid,1)]:return False
    proof_words={b["text"].lower() for b in rec["evidence"]}
    if not set(solutions)<=proof_words:return False
    if any(_grid_matches(grid,word)!={tuple(p) for p in paths} or not paths for word,paths in solutions.items()):return False
    answers=rec.get("answers") or []
    if len(answers)!=len(solutions):return False
    for i,(word,paths) in enumerate(solutions.items(),1):
        a=answers[i-1]
        if a.get("number")!=i or a.get("word")!=word or a.get("positions")!=paths:return False
    return True



def _visual_layout_valid(row,rec):
    """Recheck recovered text from the active source PDF overlay."""
    from .coursework_content_enrichment_v1 import enrich_content,VISUAL
    from .coursework_index_v1 import book_index
    v=rec["visual_layout"]
    canonical=next((r for r in book_index(row["graph"])["items"] if r["page"]==row["page"] and r["block"]==rec["block"]),None)
    if canonical is None:return False
    e=enrich_content(canonical)
    if e.get("content_provenance")!=VISUAL:return False
    if v.get("content_source_sha256")!=row["graph"].rsplit(":",1)[-1] or v.get("content_source_page")!=row["page"]:return False
    if any(e.get(k)!=v.get(k) for k in ("content_source_sha256","content_source_page","content_page_render_sha256","content_lines")):return False
    if "name_grid" in v:
        grid=v["name_grid"];solutions=v.get("solutions") or {}
        if len(solutions)!=6 or grid!=["".join(line.split()).lower() for line in e["content_lines"]]:return False
        if any(not paths or _grid_matches(grid,w)!={tuple(p) for p in paths} for w,paths in solutions.items()):return False
        if any(a.get("positions")!=solutions.get(str(a.get("word","")).lower()) for a in rec["answers"]):return False
    return True

@lru_cache(maxsize=4)
def _classifications(path,stamp):
    d=json.loads(Path(path).read_text(encoding="utf8"))
    if d.get("schema_version")!=1 or d.get("human_gold") is not False:raise ValueError("bad classification")
    records={}
    for r in d.get("records",[]):
        key=(r["graph"],int(r["page"]),r["block"])
        if key in records:raise ValueError("duplicate classification")
        records[key]=r
    return records

def classify_text_answer(row):
    """Return reviewed classification with exact current instruction proof."""
    try:
        anchor=row.get("block") or next((b.get("block") for b in row.get("instruction_blocks",[]) if b.get("block")),None)
        p=CLASSIFICATION_PATH
        if not anchor or not p.is_file():return None
        rec=_classifications(str(p),p.stat().st_mtime_ns).get((row["graph"],int(row["page"]),anchor))
        if not rec or any(str(rec.get(k))!=str(row.get(k)) for k in ("grade","volume","unit","section")):return None
        proof=_source(row)
        ins=rec.get("instruction_evidence") or []
        if not proof or not ins or anchor not in {x["block"] for x in ins} or any(proof.get(x["block"])!=x["text"] for x in ins):return None
        prefix={k:rec[k] for k in ("graph","grade","volume","page")}
        return {"status":rec["status"],"reason":rec["reason"],"instruction_evidence":[prefix|dict(x) for x in ins]}
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError):return None


def answer_key(row):
    """Return scoped source-derived solutions or None; never certify Gold."""
    try:
        blocks=row.get("instruction_blocks") or []
        anchor=row.get("block") or (blocks[0]["block"] if blocks else None)
        if not anchor:return None
        p=KEY_PATH
        if not p.is_file():return None
        rec=_load(str(p),p.stat().st_mtime_ns).get((row["graph"],int(row["page"]),anchor))
        if rec is None:return None
        if any(str(rec.get(k))!=str(row.get(k)) for k in ("grade","volume","unit","section")):return None
        proof=_source(row)
        if not proof or not rec["evidence"] or any(proof.get(x["block"])!=x["text"] for x in rec["evidence"]):return None
        if anchor not in {x["block"] for x in rec["evidence"]}:return None
        prefix={k:rec[k] for k in ("graph","grade","volume","page")}
        result={"status":rec["status"],"official":False,"review_level":rec["review_level"],
                "answers":[dict(a) for a in rec["answers"]],"explanation":rec["explanation"],
                "evidence":[prefix|dict(x) for x in rec["evidence"]]}
        if rec.get("reference_resolved") is True:
            refs=rec.get("reference_blocks") or []
            evidence={x["block"]:x["text"] for x in rec["evidence"]}
            if not refs or any(evidence.get(x["block"])!=x["text"] for x in refs):return None
            result.update(reference_resolved=True,reference_blocks=[prefix|dict(x) for x in refs])
        if rec.get("continuation_blocks"):
            blocks=rec["continuation_blocks"]
            evidence={x["block"]:x["text"] for x in rec["evidence"]}
            if not blocks or any(evidence.get(x["block"])!=x["text"] for x in blocks):return None
            result["continuation_blocks"]=[prefix|dict(x) for x in blocks]
        if rec.get("student_layout_review"):
            from .coursework_student_layout_v1 import student_layout_digest
            from .coursework_index_v1 import book_index
            canonical=next((r for r in book_index(row["graph"])["items"] if r["block"]==anchor),None)
            if canonical is None or student_layout_digest(canonical)!=rec["student_layout_review"]:return None
            result["student_layout_review"]=dict(rec["student_layout_review"])
        if rec.get("visual_layout"):
            if not _visual_layout_valid(row,rec):return None
            result["visual_layout"]=dict(rec["visual_layout"])
        if rec.get("source_alias_of"):
            result["source_alias_of"]=rec["source_alias_of"]
        if rec.get("visual_source"):
            if not _wordsearch_valid(row,rec):return None
            result["visual_source"]=dict(rec["visual_source"])
        return result
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError):
        return None

