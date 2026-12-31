"""Conservative source-bound enrichment of empty coursework exercise bodies.

The original OCR, source graph and textbook identity stay immutable. A visual
display transcribed from a SHA-matched source PDF is explicitly model reviewed,
not a publisher answer key or independently approved Gold data. The optional
automatic path uses only exclusive, same-page original OCR body blocks.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re

ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/"data/reviewed/coursework_content_enrichment_v1.json"
VISUAL="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD"
AUTOMATIC="EXACT_SOURCEBLOCK_EXCLUSIVE_LAYOUT_NOT_HUMAN_GOLD"
_GRAPH=re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")
_SECTION=re.compile(r"^(?:reading|listening|looking\s*back|speaking|writing|"
                    r"vocabulary|pronunciation|grammar|language|communication|"
                    r"project|skills\s*[12]?|a\s*closer\s*look\s*[12]|"
                    r"getting\s*started|reading\s*and\s*speaking|"
                    r"listening\s*and\s*writing)$",re.I)
_NOISE=re.compile(r"^(?:\d{1,3}[.)]?|[A-Za-z]|track(?:\s*\d+)?|"
                  r"unit(?:\s*\d+)?|lesson(?:\s*\d+)?|"
                  r"now\s*i\s*can(?:\s*\.{3})?)$",re.I)
_NUMBERED=re.compile(r"^(\d{1,2})[.)]\s*(.+)$")

def anchor(row):
    return row.get("block") or next((b.get("block") for b in row.get("instruction_blocks",[]) if b.get("block")),None)

def is_section_heading(row):
    # Exact singular labels only, never instructional "Read and..." or
    # "Listen and..."; retain any genuine activity with a numbered prompt.
    return bool(_SECTION.fullmatch(str(row.get("label") or "").strip()))

@lru_cache(maxsize=2)
def _records(stamp,size):
    d=json.loads(PATH.read_text(encoding="utf8"))
    return d.get("records",{}) if d.get("kind")==VISUAL else {}

@lru_cache(maxsize=20)
def _digest(path,mtime,size):
    digest=hashlib.sha256()
    with Path(path).open("rb") as f:
        for buf in iter(lambda:f.read(1024*1024),b""):digest.update(buf)
    return digest.hexdigest()

def _source_pdf_ok(sha):
    # Resolve canonical path solely from already validated source SHA.
    path=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
    try:
        stat=path.stat()
        return _digest(str(path),stat.st_mtime_ns,stat.st_size)==sha
    except OSError:return False

def _physical_blocks(graph,page,blocks,readback=None):
    from .coursework_layout_v2 import _source_page
    try:pg=_source_page(graph,int(page))
    except (OSError,ValueError,KeyError,TypeError):return False
    if not pg:return False
    source={b["block_id"]:str(b.get("normalized_text") or "").strip()
            for b in pg.get("blocks",[]) if b.get("block_id")}
    prefix=graph.rsplit(":",1)[-1][:24]
    pattern=re.compile(r"d"+prefix+r"-p0*"+str(int(page))+r"-b\d+\Z")
    for b in blocks:
        bid=b.get("block");t=b.get("text")
        if not isinstance(bid,str) or not pattern.fullmatch(bid) or not isinstance(t,str) or not t or source.get(bid)!=t:return False
        if readback is not None and not readback(graph,bid,t,int(page)):return False
    return bool(blocks)

def _scope_matches(row,r):
    return all(row.get(k)==r.get(k) for k in ("graph","grade","volume","unit","page","section")) and (
        row.get("lesson") is None or row.get("lesson")==r.get("lesson")) and (
        not row.get("section_id") or row.get("section_id")==r.get("section_id")) and (
        str(row.get("label","")).strip()==r.get("raw_label") or
        row.get("instruction_blocks",[])==r.get("anchor_instruction"))

def _content_digest(blocks):
    return hashlib.sha256(json.dumps(blocks,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def _visual(row,readback,*,grid_required=False,open_prompt_required=False):
    if not PATH.is_file():return None
    stat=PATH.stat()
    r=_records(stat.st_mtime_ns,stat.st_size).get(anchor(row))
    if not r or not _scope_matches(row,r) or r.get("kind")!=VISUAL or r.get("human_gold") is not False or r.get("source_verified") is not False:return None
    grid=bool(r.get("grid_only_verified"))
    if grid_required and not grid:return None
    open_prompt=bool(r.get("open_prompt_verified"))
    if open_prompt_required and not open_prompt:return None
    if open_prompt and (row.get("content_blocks") or row.get("content_lines") or
                        row.get("instruction_blocks",[])!=r.get("anchor_instruction") or
                        not str(r.get("visual_label","")).startswith("Write a paragraph")):
        return None
    if grid and (row.get("label")!="Find the words." or not row.get("content_blocks") or
                 _content_digest(row["content_blocks"])!=r.get("raw_content_digest")):
        return None
    sha=row["graph"].rsplit(":",1)[-1]
    if r.get("source_sha256")!=sha or not _source_pdf_ok(sha):return None
    lines=r.get("visual_lines",[]);label=r.get("visual_label")
    if not isinstance(label,str) or (not lines and not open_prompt) or any(not isinstance(x,str) or not x.strip() for x in lines):return None
    ins=r["instruction_blocks"];body=r["content_blocks"]
    if (not body and not open_prompt) or not _physical_blocks(row["graph"],row["page"],[*ins,*body],readback):return None
    return dict(label=label,instruction_blocks=ins,content_blocks=body,
                content_lines=lines,content_provenance=VISUAL,
                original_label=row.get("label"),content_source_sha256=sha,
                content_source_page=row["page"],
                content_page_render_sha256=r["page_render_sha256"],
                extra_missing=r.get("extra_missing",[]),grid_only_verified=grid,open_prompt_verified=open_prompt)

def _exclusive_numbered(row,peers,readback):
    # Automatic recovery is deliberately narrow: self-contained numbered
    # text items already visible as complete one-line source blocks. Do not
    # merge tables, split lines, visual cues, audio tasks, or referenced text.
    if set(row.get("missing",[]))-{"task_content"}:return None
    from .coursework_layout_v2 import _source_page,reconstruct_page
    pg=_source_page(row["graph"],row["page"])
    if not pg:return None
    candidates=reconstruct_page(pg,graph=row["graph"],grade=row["grade"],
                                volume=row["volume"],unit=row.get("unit"),
                                section=row.get("section","unit"))
    cand=next((x for x in candidates if anchor(x)==anchor(row)),None)
    if not cand or cand.get("layout_kind")!="numbered":return None
    body=cand.get("content_blocks",[])
    if len(body)<2:return None
    # Every item must contain a complete question/sentence and a printed
    # binary choice or a visible blank. No inferred words or added blanks.
    numbered=[]
    for b in body:
        t=b.get("text","")
        m=_NUMBERED.fullmatch(t)
        if not m or len(m.group(2))<10 or not re.search(r"[.!?]$",t) or not re.search(r"/|_{2,}|\.{3,}",t) or re.search(r"(?i)\b(?:listen|picture|look at|see above|see below)\b",t):return None
        numbered.append(int(m.group(1)))
    if numbered!=list(range(1,len(numbered)+1)):return None
    if peers is None:
        from .coursework_index_v1 import book_index
        peers=book_index(row["graph"])["items"]
    owned={b.get("block") for p in peers if p.get("page")==row["page"] and
           p.get("graph")==row["graph"] and anchor(p)!=anchor(row)
           for b in [*p.get("instruction_blocks",[]),*p.get("content_blocks",[])]}
    ins=cand.get("instruction_blocks",[])
    if any(b["block"] in owned for b in [*ins,*body]):return None
    if not _physical_blocks(row["graph"],row["page"],[*ins,*body],readback):return None
    return dict(label=row.get("label"),instruction_blocks=ins,content_blocks=body,
                content_lines=[b["text"] for b in body],content_provenance=AUTOMATIC,
                original_label=row.get("label"),content_source_sha256=row["graph"].rsplit(":",1)[-1],
                content_source_page=row["page"],extra_missing=[])

def enrich_content(row,readback=None,*,peers=None):
    """Return an enriched copy, or the unchanged row when evidence is weak.

    Call before rendering. No original data mutations. A structured row
    already carrying content is left untouched. The callback, when supplied,
    is an independent exact source-graph readback(graph,block,text,page).
    Use peers=raw_items if invoked inside index construction.
    """
    out=dict(row)
    if not _GRAPH.fullmatch(str(row.get("graph",""))) or not anchor(row) or is_section_heading(row):return out
    existing=bool(row.get("content_blocks") or row.get("content_lines"))
    if existing:
        # Only a visually checked exact find-the-words row can override
        # a nonempty legacy OCR body, and only if its original digest matches.
        try:patch=_visual(row,readback,grid_required=True)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):return out
        if not patch or not patch.get("grid_only_verified"):return out
        out["original_content_blocks"]=list(row.get("content_blocks",[]))
        out["original_content_lines"]=list(row.get("content_lines",[]))
        extra=patch.pop("extra_missing",[]);out.update(patch)
        out["missing"]=list(dict.fromkeys([m for m in row.get("missing",[]) if m not in {"layout_unverified","task_content"}]+extra))
        out["status"]="partial" if out["missing"] else "visual_content_candidate"
        out["answer_key_verified"]=False
        return out
    if "task_content" not in row.get("missing",[]):
        # Explicitly reviewed open written prompts may have a blank page area
        # rather than missing exercise content. Validate exact printed words.
        try:patch=_visual(row,readback,open_prompt_required=True)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):return out
        if not patch or not patch.get("open_prompt_verified"):return out
        extra=patch.pop("extra_missing",[]);out.update(patch)
        out["missing"]=list(dict.fromkeys([m for m in row.get("missing",[]) if m not in {"ocr_spacing","ocr_instruction"}]+extra))
        out["status"]="partial" if out["missing"] else "visual_content_candidate"
        out["answer_key_verified"]=False
        return out
    try:
        patch=_visual(row,readback) or _exclusive_numbered(row,peers,readback)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError):
        return out
    if not patch:return out
    extra=patch.pop("extra_missing",[])
    out.update(patch)
    out["missing"]=list(dict.fromkeys([m for m in row.get("missing",[]) if m!="task_content"]+extra))
    out["answer_key_verified"]=False
    out["status"]="partial" if out["missing"] else "visual_content_candidate" if out["content_provenance"]==VISUAL else "text_candidate"
    # Preserve the exact OCR evidence alongside the display transcription.
    # Generic rendering must not relabel these as official quotations.
    return out

def is_learning_outcome(row,readback=None):
    """Identify the printed end-of-unit 'Now I can ...' checklist, not a task."""
    label=str(row.get("label") or "").strip()
    if not label or not label[0].islower() or not row.get("unit") or int(row.get("grade",0))<6:
        return False
    if not _GRAPH.fullmatch(str(row.get("graph",""))) or not anchor(row):return False
    from .coursework_layout_v2 import _source_page
    from .coursework_index_v1 import cells
    try:
        pg=_source_page(row["graph"],row["page"])
        cs=cells(pg) if pg else []
        if not cs:return False
        a=next((c for c in cs if c.id==anchor(row)),None)
        if a is None or not a.text or not a.text[0].islower():return False
        width=max(c.right for c in cs)-min(c.x for c in cs)
        height=max(c.bottom for c in cs)
        headers=[c for c in cs if re.fullmatch(r"now\s*i\s*can\s*[.…]*",c.text,re.I)
                 and c.y>=height*.55 and c.bottom<a.y and 0<=a.x-c.x<=width*.12]
        if not headers:return False
        h=max(headers,key=lambda c:c.y)
        if any(h.bottom<c.y<a.y and abs(c.x-a.x)<width*.13 and
               (_SECTION.fullmatch(c.text) or re.match(r"^\d{1,2}[.)]\s*[A-Z]",c.text)) for c in cs):
            return False
        return _physical_blocks(row["graph"],row["page"],
              [{"block":h.id,"text":h.text},{"block":a.id,"text":a.text}],readback)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):return False
