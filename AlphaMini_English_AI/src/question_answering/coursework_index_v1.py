"""Generic source-bound exercise/section index for the existing textbook corpus.

OCR is not a verified answer key. Text candidates are ranked by visible evidence,
not certified completeness. No grade-specific page numbers or stored answers.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
import re

ROOT=Path(__file__).resolve().parents[2]
GRAPH="urn:alphamini:kb-v3:source:"
SECTION=re.compile(r"^(review|fun\s*time|self[- ]check|extension\s*activities|revision|test)(?:\s*(\d{1,2}))?(?:\s*\(\s*units?\s+\d{1,2}[\d\s,–-]*\))?$",re.I)
UNIT=re.compile(r"^unit\s*\d",re.I)
LESSON=re.compile(r"^l\s*e\s*s\s*s\s*o\s*n\s*([123])$",re.I)
STOP=re.compile(r"^(?:glossary|word\s*list|answer\s*key|index|acknowledg(?:e)?ments|references|appendix|tapescripts|audio\s*scripts)(?:\s+\d+)?$",re.I)
SUB=re.compile(r"^(?:getting\s*started|a\s*closer\s*look\s*[12]|communication|skills\s*[12]?|looking\s*back|project|language|grammar|vocabulary|pronunciation|reading|listening|speaking|writing|remember!?)$",re.I)
LEAD=re.compile(r"^(?:(\d{1,2})[.)]?\s*)?(listen|look|read|write|ask|answer|complete|choose|tick|match|fill|draw|circle|point|say|find|underline|put|work|talk|discuss|make|reorder|rewrite|use|check|decide|identify|correct|guess|let['’]?s|colour|color|trace|practice|practise|sort|give|think|number|label|compare|join|mark|select|arrange|replace|interview|present|play|sing|chant)\b",re.I)
JAM=re.compile(r"^(?:(\d{1,2})[.)]?\s*)?(listen|look|read|write|complete|choose|match|fill|put|work|underline)(and|the|in|one|again|each|these|with|at|a)(?=[a-z])",re.I)
NOISE=re.compile(r"^(?:\d+[.)]?|track(?:\s*\d+)?|[a-zA-Z]|(?:\d+\s*)?ti[eêế]ng\s*anh\s*\d*|page\s*\d+)$",re.I)
ACTIVITY=re.compile(r"^(?:listen(?:\s*,?\s*and)?\s*(?:repeat|chant|read|sing)|look,?\s*listen\s*(?:and)?\s*repeat|point\s*and\s*say|listen,?\s*point\s*and\s*say|let['’]?s\s*(?:play|sing|chant|talk)|sing|chant|play)\b",re.I)
AUDIO=re.compile(r"\b(?:listen(?:ing)?|audio|recording|track|chant|sing)\b",re.I)
VISUAL=re.compile(r"\b(?:picture[s]?|photo[s]?|image[s]?|illustration[s]?|map|diagram|look(?:\s|,)|point\s|trace|colour|color|draw)\b",re.I)
REF=re.compile(r"\b(?:again|above|below|previous|conversation|dialogue|passage|text|in\s+\d+|from\s+\d+|in\s+the\s+(?:box|table)|following)\b",re.I)
BLANK=re.compile(r"_{1,}|\.{3,}|-{3,}")
CHOICE=re.compile(r"\b[A-Da-d][.)]\s+[A-Za-z]|[A-Za-z]+\s*/\s*[A-Za-z]+")
TEXT_ACTION=re.compile(r"\b(?:write|complete|choose|match|fill|rewrite|reorder|underline|correct|find|put|answer|read|circle|use)\b",re.I)

@dataclass(frozen=True)
class Cell:
    id:str
    text:str
    kind:str
    x:float
    y:float
    right:float
    bottom:float

def cells(page):
    out=[]
    for b in page.get("blocks",[]):
        t=str(b.get("normalized_text") or "").strip()
        bb=b.get("bbox") or []
        if not t or len(bb)<8 or not b.get("block_id"):continue
        out.append(Cell(b["block_id"],t,str(b.get("content_type") or ""),
                        min(bb[::2]),min(bb[1::2]),max(bb[::2]),max(bb[1::2])))
    return out

def section_marker(c):
    t=c.text
    m=SECTION.fullmatch(t)
    if not m:return None
    k=re.sub(r"[\s-]","",m.group(1).casefold())
    num=int(m.group(2)) if m.group(2) else None
    # A printed page number merged with a footer is not a section ordinal.
    if num is not None and num>20:
        return None
    return k,num

def prompt(c):
    if len(c.text)>240 or len(c.text)<6:return None
    m=LEAD.match(c.text) or JAM.match(c.text)
    if not m:return None
    # Exclude dialogue imperatives, e.g. "Look! Ba's flying".
    if re.match(r"^(?:\d+\s*)?look[!?.]",c.text,re.I):return None
    if re.match(r"^let['’]?s\s+(?!play\b|talk\b|sing\b|chant\b|write\b|do\b|make\b|read\b|review\b)",c.text,re.I):return None
    if re.match(r"^(?:\d+[.)]\s*)?(?:write|read|look|listen|say|give|make|use|think|talk|play)\s+(?:a\s+)?(?:is|was|are|were|he|she|they)\b",c.text,re.I):return None
    # A number printed with a period can be a question item, not a heading.
    # Prefer recognized instructional verbs with an action/object pattern.
    if m.group(2).lower() in {"give","think","make","use","play","present","check","mark","number","label","select","compare","join","interview"}:
        if not re.search(r"\b(?:the|your|a|an|some|these|each|with|about|in|and|of|one|two|three|four|five)\b",c.text,re.I):return None
    return m

def _footer(c,height):
    return c.y>=height*.95

def _body_noise(c,height):
    return (_footer(c,height) or bool(NOISE.fullmatch(c.text)) or
            bool(UNIT.match(c.text)) or bool(LESSON.fullmatch(c.text)) or
            bool(SECTION.fullmatch(c.text)) or bool(SUB.fullmatch(c.text)) or
            bool(STOP.fullmatch(c.text)))

def _scope(page_cells,unit,active):
    """Recognize heading and same-page footer, including split Review + number."""
    if not page_cells:return active
    height=max(c.bottom for c in page_cells)
    top=[c for c in page_cells if c.y<height*.23 and section_marker(c)]
    if not top:
        # A repeated numbered footer establishes the section when its large
        # decorative heading was not recognized by OCR.
        top=[c for c in page_cells if c.y>=height*.91 and section_marker(c) and section_marker(c)[1] is not None]
    if not top:return active
    top.sort(key=lambda c:c.y)
    c=top[0];kind,num=section_marker(c)
    if kind=="selfcheck":
        if active and active[0] in {"review","selfcheck"}:num=active[1]
        else:
            nums={m[1] for x in page_cells if (m:=section_marker(x)) and m[0]=="review" and m[1] is not None}
            if len(nums)==1:num=nums.pop()
        return ("selfcheck",num,c)
    if kind=="review" and active and active[0]=="selfcheck" and (num is None or num==active[1]):
        return active
    if num is None:
        repeated=[(section_marker(x),x) for x in page_cells if x!=c and section_marker(x)]
        nums={m[1] for m,x in repeated if m[0]==kind and m[1] is not None}
        if len(nums)==1:num=nums.pop()
    if kind in {"funtime","extensionactivities"} and num is None and active and active[0] in {"review","selfcheck"}:
        num=active[1]
    if active and active[0]==kind and (num is None or active[1]==num):return active
    return (kind,num,c)

def _lane(c,width,mid):
    if c.x<mid and c.right>mid+width*.18:return "full"
    return "left" if c.x<mid else "right"

def _extract_page(cs,grade,volume,graph,page,unit,lesson,section,section_id):
    if not cs:return []
    width=max(c.right for c in cs);height=max(c.bottom for c in cs)
    # A two-column page has independent task headings on the right. Do not
    # attach text from the adjacent column merely because IDs are adjacent.
    mid=width*.53
    possible=[c for c in cs if not _footer(c,height) and prompt(c)]
    # Printed subheadings and vertically repeated left/right text starts
    # are additional column evidence when a task heading has bad OCR.
    left=[c for c in cs if c.x<width*.30 and c.right<=width*.55 and len(c.text)>12]
    right=[c for c in cs if width*.48<=c.x<=width*.72 and len(c.text)>12]
    right_head=[c for c in possible if c.x>=width*.48]
    two_col=grade>=6 and len(left)>=4 and len(right)>=4 and (
        bool(right_head) or len({round(c.y/30) for c in right})>=5)
    if two_col:
        mid=min(c.x for c in right)-width*.015
    def lane(c):return _lane(c,width,mid) if two_col else "full"
    def numbered_marker(c):
        return any(re.fullmatch(r"\d{1,2}",x.text) and x.right<=c.x and c.x-x.right<width*.10
                   and abs(x.y-c.y)<max(c.bottom-c.y,x.bottom-x.y)*.65 for x in cs)
    def strong_prompt(c):
        m=prompt(c)
        if not m:return False
        if re.match(r"^write\s+to\s+me\b",c.text,re.I):return False
        if c.text[:1].islower() and c.kind not in {"instruction","heading"} and not numbered_marker(c):return False
        if c.kind in {"instruction","heading","exercise"} or numbered_marker(c) or m.group(1) or JAM.match(c.text):return True
        return bool(re.search(r"\b(?:and|the|each|following|correct|your|in pairs|in groups|in each|about|with|words|sentences|questions|phrases|blanks|answers)\b",c.text,re.I))
    possible=[c for c in possible if strong_prompt(c)]
    possible.sort(key=lambda c:(0 if lane(c)=="left" else 1 if lane(c)=="right" else -1,c.y,c.x))
    support=re.compile(r"^use\s+the\s+(?:expressions|words|phrases|ideas|questions|prompts|examples|information)\s+(?:given|below|above|provided|in the box)\s+to\s+help\s+you[.!]?$",re.I)
    continuations={}
    for i,c in enumerate(possible):
        if i==0 or not support.fullmatch(c.text) or numbered_marker(c) or prompt(c).group(1):continue
        prev=possible[i-1]
        if lane(prev)!=lane(c) or abs(prev.x-c.x)>width*.035:continue
        between=sorted([x for x in cs if x!=prev and x!=c and x.y>=prev.bottom-3 and x.y<c.y-2 and abs(x.x-prev.x)<=width*.035 and not _body_noise(x,height)],key=lambda x:x.y)
        seq=[prev,*between,c]
        if len(seq)>4 or any(prompt(x) or re.match(r"^\d+[.)]",x.text) for x in between):continue
        if any(b.y-a.bottom>max(6,(a.bottom-a.y)*.55) for a,b in zip(seq,seq[1:])):continue
        if not all(re.match(r"^[a-z(]",x.text) for x in between):continue
        continuations[prev.id]=seq
    secondary={seq[-1].id for seq in continuations.values()}
    possible=[c for c in possible if c.id not in secondary]
    rows=[]
    for c in possible:
        side=lane(c);m=prompt(c)
        # Generic task number, only nearby marker with matching vertical position.
        number=int(m.group(1)) if m.group(1) else None
        if number is None:
            peers=[x for x in cs if re.fullmatch(r"\d{1,2}",x.text) and x.right<=c.x and c.x-x.right<width*.10 and abs(x.y-c.y)<max(c.bottom-c.y,x.bottom-x.y)*.65]
            if peers:number=int(min(peers,key=lambda x:abs(x.y-c.y)+c.x-x.right).text)
        # Stop at next task/section/subheading in the same lane; never cross
        # a Review/Unit boundary. For full-width headings stop conservatively.
        def same(x):
            if side=="full":return True
            return (x.x<mid and x.right<=mid+width*.035) if side=="left" else x.x>=mid
        boundaries=[x.y for x in cs if x!=c and x.y>c.y+max(4,(c.bottom-c.y)*.65) and same(x) and (x in possible or SUB.fullmatch(x.text) or SECTION.fullmatch(x.text) or UNIT.match(x.text) or LESSON.fullmatch(x.text) or re.match(r"^(?:now\s*i\s*can|game\b|quiz\s*time)",x.text,re.I))]
        end=min(boundaries,default=height*.95)
        # First gather continuation lines of the instruction, conservatively:
        # no numbered item or new imperative is folded into the prompt.
        span=[x for x in cs if x!=c and same(x) and x.y>=c.bottom-3 and x.y<end and not _body_noise(x,height)]
        span.sort(key=lambda x:(x.y,x.x))
        instructions=continuations.get(c.id,[c]); tail=instructions[-1]
        if len(instructions)>1:
            used={x.id for x in instructions}
            span=[x for x in span if x.id not in used and x.y>=tail.bottom-3]
        while span and len(instructions)<4 and not re.search(r"[.!?:]$",tail.text):
            x=span[0]
            if x.y-tail.bottom>max(5,(tail.bottom-tail.y)*.48) or abs(x.x-c.x)>width*.065 or re.match(r"^\d+[.)]",x.text) or prompt(x):break
            # continuation should start lowercase or with a syntactic connector
            if not re.match(r"^[a-z(]",x.text):break
            instructions.append(span.pop(0));tail=x
        instruction=" ".join(x.text for x in instructions)
        clean=re.sub(r"^\d{1,2}[.)]?\s*","",instruction).strip()
        # split adjacent text by approximate row, then retain original pieces;
        # do not insert guessed blank characters or correct OCR.
        body=[x for x in span if x.y>=tail.bottom-3]
        if len(body)>100:body=body[:100]
        lines=[]
        for x in body:
            if lines and abs(x.y-lines[-1][0].y)<=max(3,min(x.bottom-x.y,lines[-1][0].bottom-lines[-1][0].y)*.4):
                lines[-1].append(x)
            else:lines.append([x])
        excerpts=[" | ".join(x.text for x in sorted(line,key=lambda x:x.x)) for line in lines]
        lower=clean.casefold()
        missing=[]
        if AUDIO.search(clean) or re.match(r"listen(?:and|again|to)",lower):missing.append("audio")
        if VISUAL.search(clean) or re.match(r"look(?:,|and|at)",lower):missing.append("image")
        if REF.search(re.sub(r"\b(?:following|below)\b","",clean,flags=re.I)):missing.append("referenced_context")
        if re.match(r"^use\s+the\s+questions\s+below",clean,re.I):missing.append("referenced_context")
        if re.search(r"\b(?:in pairs|in groups|partner|classmates|class discussion)\b",clean,re.I):
            missing.append("partner")
        if re.search(r"\b(?:highlighted|underlined|bold|italic|colou?red|stressed)\b",clean,re.I):missing.append("formatting")
        if len(excerpts)>25:missing.append("long_excerpt")
        if two_col and side=="full" and any(x.x>=mid for x in body):missing.append("layout_unverified")
        if not excerpts and not re.search(r"\b(?:write|talk|discuss|ask)\b.{5,}\b(?:about|your|partner|family|friend)\b",clean,re.I):missing.append("task_content")
        if not re.search(r"[.!?]$",clean) and not re.search(r"\b(?:your|about)\b",clean,re.I):missing.append("ocr_instruction")
        # Young learners' word blanks can have picture cues even with no
        # "look" in the heading. Never certify them as image-independent.
        if grade<=2 and (BLANK.search(" ".join(excerpts)) or re.search(r"\b(?:tick|circle|match|write|trace)\b",clean,re.I)) and "image" not in missing:missing.append("possible_image")
        # Exact OCR excerpts alone do not prove complete layout.
        text_candidate=not missing and TEXT_ACTION.search(clean) and (
            bool(excerpts and len(excerpts)>=2 and (BLANK.search(" ".join(excerpts)) or CHOICE.search(" ".join(excerpts))) and not re.search(r"\b(?:look|listen|read the text|conversation|from the text)\b",clean,re.I)) or
            bool(re.search(r"\b(?:write|talk|discuss|ask)\b.{5,}\b(?:about|your|partner|family|friend)\b",clean,re.I)))
        if text_candidate and re.search(r"[A-Za-z]{22,}",instruction+" "+" ".join(excerpts)):
            missing.append("ocr_spacing");text_candidate=False
        is_activity=bool(ACTIVITY.match(clean)) or not bool(TEXT_ACTION.search(clean))
        if not text_candidate and not missing:missing.append("layout_unverified")
        rows.append(dict(graph=graph,grade=grade,volume=volume,page=page,unit=unit,lesson=lesson,
            section=section,section_id=section_id,number=number,label=instruction,
            kind="activity" if is_activity else "exercise",
            status="text_candidate" if text_candidate else "partial",
            missing=list(dict.fromkeys(missing)),block=c.id,
            instruction_blocks=[{"block":x.id,"text":x.text} for x in instructions],
            content_blocks=[{"block":x.id,"text":x.text,"bbox":[x.x,x.y,x.right,x.bottom]} for x in body],
            content_lines=excerpts,source="EXACT_SOURCEBLOCK_OCR",answer_key_verified=False))
    return rows

def build_book_index(dataset,profiles):
    if not profiles:return {"sections":[],"items":[]}
    grade=int(profiles[0]["grade"]);volume=int(profiles[0]["volume"]);graph=profiles[0]["source_graph"]
    assert graph==GRAPH+dataset["source_sha256"]
    owners={}
    for p in profiles:
        assert (p["source_graph"],int(p["grade"]),int(p["volume"]))==(graph,grade,volume)
        span=p["pdf_pages"]
        for n in range(int(span["start"]),int(span["exclusive_end"])):owners[n]=int(p["unit"])
    start=min(owners);last=max(owners);unit_starts={int(p["pdf_pages"]["start"]) for p in profiles};active=None;lesson=None;previous_unit=None
    sections=[];items=[];current=None
    for pg in sorted(dataset["pages"],key=lambda p:int(p["page_number"])):
        n=int(pg["page_number"])
        if n<start:continue
        cs=cells(pg)
        if not cs:continue
        height=max(c.bottom for c in cs)
        if n>max(unit_starts) and any(STOP.fullmatch(c.text) and (c.y<height*.35 or c.kind=="heading") for c in cs):break
        unit=owners.get(n)
        if n in unit_starts:active=None;lesson=None
        # Carry a Review across overlapping profile ownership until the next
        # actual Unit start or a new section heading.
        if n not in unit_starts:
            scoped=_scope(cs,unit,active)
            if scoped is not None:
                active=scoped;unit=None
        if unit is not None:active=None
        previous_unit=unit
        if unit is None and active is None:continue
        if n>last and any(c.y<height*.22 and re.match(r"^(?:book\s*map|contents|glossary|word\s*list|appendix)",c.text,re.I) for c in cs):break
        if unit is not None:
            les=[LESSON.fullmatch(c.text) for c in cs if c.y<height*.22]
            les=[x for x in les if x]
            if les:lesson=int(les[0].group(1))
            section="unit";section_id=f"unit-{unit}"
        else:
            kind,num,anchor=active
            # self-check is a sub-section of the active Review, carried until
            # the next section or Unit; record original heading as evidence.
            section=kind;section_id=f"{kind}-{num if num is not None else anchor.id}"
            if current is None or current["id"]!=section_id:
                current=dict(id=section_id,kind=kind,number=num,start=n,end=n,
                    graph=graph,grade=grade,volume=volume,block=anchor.id,heading=anchor.text)
                sections.append(current)
            current["end"]=n
        items.extend(_extract_page(cs,grade,volume,graph,n,unit,lesson if unit is not None else None,section,section_id))
    return {"sections":sections,"items":items}

@lru_cache(maxsize=20)
def _load(sha,stamp,profile_stamp):
    path=source_dataset_path(sha)
    d=json.loads(path.read_text(encoding="utf8"))
    if d["source_sha256"]!=sha:raise ValueError("dataset SHA mismatch")
    profiles=[json.loads(p.read_text(encoding="utf8")) for p in sorted((ROOT/"data/working/unit_profiles_v1"/sha).glob("unit-*.json"))]
    return build_book_index(d,profiles)

def book_index(graph):
    if not re.fullmatch(GRAPH+r"[0-9a-f]{64}",graph):raise ValueError("untrusted graph")
    sha=graph.rsplit(":",1)[-1]
    p=source_dataset_path(sha)
    profiles=list((ROOT/"data/working/unit_profiles_v1"/sha).glob("unit-*.json"))
    return _load(sha,p.stat().st_mtime_ns,tuple((x.name,x.stat().st_mtime_ns) for x in sorted(profiles)))
