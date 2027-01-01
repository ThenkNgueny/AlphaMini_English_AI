"""Read-only curriculum hierarchy inferred from real OCR headings and geometry.

Section boundaries are candidates, not manually certified PDF layouts. Every
excerpt is subsequently checked against the same SHA-addressed RDF source.
No grade-specific page maps or stored answers.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root
import re,json
from functools import lru_cache
from .coursework_index_v1 import ROOT,GRAPH,book_index,cells,LESSON,NOISE,UNIT,STOP
from .semantic_facets_v3 import fold

# Canonical names for printed headings; normalization tolerates OCR spacing.
HEADS={
 "gettingstarted":"getting_started","language":"language","skills":"skills",
 "skills1":"skills1","skills2":"skills2","lookingback":"looking_back",
 "project":"project","acloserlook1":"closer1","acloserlook2":"closer2",
 "communication":"communication","culture":"culture","clil":"clil",
 "communicationandculture":"communication","communicationandcultureclil":"communication",
 "vocabulary":"vocabulary","grammar":"grammar","pronunciation":"pronunciation",
 "reading":"reading","listening":"listening","speaking":"speaking","writing":"writing",
}
FACETS={"vocabulary","grammar","pronunciation","reading","listening","speaking","writing"}
MAJORS=set(HEADS.values())-FACETS
TITLES={"getting_started":"Getting started","language":"Language","skills":"Skills",
 "skills1":"Skills 1","skills2":"Skills 2","looking_back":"Looking back","project":"Project",
 "closer1":"A closer look 1","closer2":"A closer look 2","communication":"Communication",
 "culture":"Culture","clil":"CLIL","vocabulary":"Vocabulary","grammar":"Grammar",
 "pronunciation":"Pronunciation","reading":"Reading","listening":"Listening",
 "speaking":"Speaking","writing":"Writing","lesson":"Lesson","review":"Review",
 "selfcheck":"Self-check","funtime":"Fun time","extensionactivities":"Extension activities"}
ALIASES={
 "lesson":r"\blesson\s*([123])\b|\bbai hoc\s*([123])\b",
 "funtime":r"\bfun\s*time\b|\btro choi\b|\bhoat dong bo tro\b",
 "review":r"\breview\b|\bon tap kien thuc\b|\bbai tap tong hop\b|\bphan on tap\b",
 "selfcheck":r"\bself\s*check\b|\bselfcheck\b|\btu kiem tra\b|\btu danh gia\b",
 "extensionactivities":r"\bextension\s*activities\b|\bhoat dong mo rong\b|\bbai tap bo sung\b",
 "looking_back":r"\blooking\s*back\b|\bon tap cuoi unit\b|\bcung co kien thuc\b",
 "project":r"\bproject\b|\bdu an\b|\bbai tap van dung\b",
 "language":r"\blanguage\b|\bbai tap ngon ngu\b|\bphan ngon ngu\b",
 "skills1":r"\bskills\s*1\b","skills2":r"\bskills\s*2\b",
 "skills":r"\bskills\b|\bbai tap ky nang\b|\bphan ky nang\b",
 "closer1":r"\ba closer look\s*1\b","closer2":r"\ba closer look\s*2\b",
 "getting_started":r"\bgetting started\b","communication":r"\bcommunication\b",
}
FACET_QUERY={
 "vocabulary":r"\bvocabulary\b|\btu vung\b|\btu moi\b",
 "grammar":r"\bgrammar\b|\bngu phap\b",
 "pronunciation":r"\bpronunciation\b|\bphat am\b|\bphien am\b",
 "reading":r"\breading\b|\bdoc hieu\b|\bbai doc\b|\bky nang doc\b",
 "listening":r"\blistening\b|\bbai nghe\b|\bky nang nghe\b",
 "speaking":r"\bspeaking\b|\bluyen noi\b|\bky nang noi\b",
 "writing":r"\bwriting\b|\bluyen viet\b|\bky nang viet\b",
}

def parse_section(question):
    q=fold(question)
    # Excluded Review sections are filters on a question, not its subject.
    q=re.sub(
        r"\b(?:excluding|without counting|not counting|do not count|khong tinh|khong dem|loai tru|bo qua)"
        r"\s+(?:(?:the|cac|nhung)\s+)?(?:reviews?(?:\s+sections?)?|(?:phan|bai)\s+on tap)\b",
        " ", q,
    )
    found=[(k,re.search(p,q)) for k,p in ALIASES.items() if re.search(p,q)]
    # A Unit-scoped revision request is different from a numbered Review
    # spanning multiple Units. Resolve the relationship, not the Unit number.
    unit_scope=bool(re.search(r"\bunit\s*\d{1,2}\b",q))
    numbered_review=bool(re.search(r"\b(?:review|on tap)(?:\s+so)?\s+\d{1,2}\b",q))
    unit_revision=unit_scope and not numbered_review and bool(re.search(
        r"\b(?:on tap|revision|review|cung co)\b",q)) and not any(
        k not in {"review","looking_back"} for k,m in found)
    if unit_revision:
        found=[("looking_back",re.search(r"\b(?:on tap|revision|review|cung co)\b",q))]
    if not found:return None
    # Self-check is nested within Review; explicit child wins. Skills 1/2
    # likewise override its generic parent. Multiple unrelated sections remain
    # a list rather than silently discarding any of them.
    kinds=[k for k,m in found]
    if "selfcheck" in kinds and "review" in kinds:kinds.remove("review")
    if "skills" in kinds and ("skills1" in kinds or "skills2" in kinds):kinds.remove("skills")
    lesson=None
    if "lesson" in kinds:
        m=next(m for k,m in found if k=="lesson")
        lesson=int(next(x for x in m.groups() if x))
    facets=[k for k,p in FACET_QUERY.items() if re.search(p,q)]
    from .coursework_enrichment_v1 import wants_text_only
    if wants_text_only(question):
        facets=[f for f in facets if f not in {"listening","speaking"}]
    # Generic "lesson" already has a source route; only scoped educational
    # section requests are intercepted, not questions about translating words.
    if re.search(r"\b(?:nghia cua tu|tu nay nghia|dich tu|cach doc tu|phien am cua tu|what does .* mean)\b",q):return None
    if not re.search(r"\b(?:lop|khoi|grade|class|unit|global success|tap|trang|page|phan)\b",q) and not re.search(r"\b(?:bai tap|noi dung|hoc gi|co gi|day gi|on tap|liet ke|bao nhieu|exercise|content)\b",q):return None
    exercise=bool(re.search(r"\b(?:bai tap|bai luyen|thuc hanh|hoat dong|tro choi|exercise[s]?|practice|tasks?|bai nghe|bai doc)\b",q))
    if unit_revision and re.search(r"\b(?:bai on tap|bai cung co|bai revision|review exercises?|revision exercises?|lay|liet ke|cho|tat ca|toan bo|all|list|give)\b",q):
        exercise=True
    if not exercise and not facets and set(kinds)<={"review","selfcheck","funtime","extensionactivities"} and not re.search(r"\b(?:noi dung|hoc gi|hoc ve|co gi|day gi|la gi|content|what|chu de|kien thuc|tom tat|bao nhieu|how many|count|so luong)\b",q):
        return None
    count=bool(re.search(r"\b(?:bao nhieu|how many|so luong|dem|count)\b",q))
    number=None
    m=re.search(r"\b(?:review|fun\s*time|self\s*check|extension\s*activities|on tap)(?:\s+so)?\s*(\d{1,2})\b",q)
    if m:number=int(m.group(1))
    return dict(kinds=kinds,lesson=lesson,facets=facets,exercise=exercise,count=count,number=number)

def heading(c):
    m=re.fullmatch(r"l\s*[eca]\s*s\s*s\s*[oa]\s*n\s*([123])",c.text,re.I)
    if m:return "lesson",int(m.group(1))
    # The senior-secondary books print a slash in "Communication and
    # Culture/CLIL". Normalize only this complete heading, not arbitrary
    # punctuation in dialogue or ordinary uses of the word communication.
    key=re.sub(r"[^a-z0-9]","",c.text.casefold())
    if key=="communicationandcultureclil" and re.fullmatch(r"[A-Za-z &/\s]+",c.text):
        return "communication",None
    if not re.fullmatch(r"[A-Za-z0-9 &\s]+",c.text):return None
    if key in HEADS:return HEADS[key],None
    return None

def _order(cs,grade):
    """Column-aware reading order; the header/geometry remains evidence only."""
    width=max(c.right for c in cs);height=max(c.bottom for c in cs)
    body=[c for c in cs if c.y<height*.95]
    left=[c for c in body if c.x<width*.30 and c.right<=width*.55 and len(c.text)>12]
    right=[c for c in body if width*.48<=c.x<=width*.73 and len(c.text)>12]
    two=grade>=6 and len(left)>=4 and len(right)>=4 and len({round(c.y/30) for c in right})>=4
    mid=min((c.x for c in right),default=width*.53)-width*.015
    if not two:return sorted(body,key=lambda c:(c.y,c.x))
    # A broad span (article or table) spanning both columns is not a separate
    # column. Keep it with its left start; never create new text.
    return sorted(body,key=lambda c:(c.x>=mid,c.y,c.x))

def build_sections(dataset,profiles,coursework):
    if not profiles:return {"regions":[],"block_scopes":{}}
    g=profiles[0]["grade"];v=profiles[0]["volume"];graph=profiles[0]["source_graph"]
    owners={};starts={};spans={}
    for p in profiles:
        span=p["pdf_pages"];u=int(p["unit"]);starts[int(span["start"])]=u;spans[u]=(int(span["start"]),int(span["exclusive_end"]))
        for n in range(int(span["start"]),int(span["exclusive_end"])):owners[n]=u
    review_pages={}
    for s in coursework["sections"]:
        for n in range(s["start"],s["end"]+1):review_pages[n]=s
    # A missing Skills 1 heading can still be identified by a real
    # Reading/Speaking heading immediately before the printed Skills 2
    # on the next physical page of the same lower-secondary Unit.
    skills2_pages={(owners.get(pg["page_number"]),pg["page_number"])
        for pg in dataset["pages"] if pg["page_number"] in owners
        and any(heading(c)==("skills2",None) for c in cells(pg))}
    regions={};scopes={};major=None;facet=None;unit=None;number=None;anchor=None;facet_anchor=None;lesson_number=None;inferred=False
    def append(c,n,outer,outer_number,outer_anchor,facet_name,fa,unit_number):
        if not outer or not outer_anchor:return
        # Group by physical heading ID (not a guessed title or repeated ordinal).
        key=(outer_anchor.id,outer,unit_number,outer_number,fa.id if fa else None)
        r=regions.setdefault(key,dict(graph=graph,grade=g,volume=v,unit=unit_number,
          kind=outer,number=outer_number,heading=outer_anchor.text,block=outer_anchor.id,
          facet=facet_name,facet_block=fa.id if fa else None,facet_heading=fa.text if fa else None,lesson=lesson_number,heading_inferred=inferred,
          start=n,end=n,blocks=[]))
        r["end"]=n;r["blocks"].append(dict(block=c.id,text=c.text,page=n,content_type=c.kind))
        scopes[c.id]=key
    for pg in sorted(dataset["pages"],key=lambda p:p["page_number"]):
        n=pg["page_number"]
        if n not in owners and n not in review_pages:continue
        cs=cells(pg)
        if not cs:continue
        rev=review_pages.get(n)
        if rev:
            # Reuse existing source-evidenced section bounds.
            if major!=rev["kind"] or not anchor or anchor.id!=rev["block"]:
                from .coursework_index_v1 import Cell
                anchor=Cell(rev["block"],rev["heading"],"heading",0,0,0,0)
                major=rev["kind"];number=rev["number"];facet=None;facet_anchor=None
            unit=None;lesson_number=None;inferred=False
        elif unit!=owners[n] or n in starts:
            unit=owners[n];major=facet=anchor=facet_anchor=number=lesson_number=None;inferred=False
        height=max(c.bottom for c in cs)
        ordered=_order(cs,g)
        if not rev and g<=2 and unit in spans and spans[unit][1]-spans[unit][0]==3:
            # These physical Unit spans contain exactly three pages. Use
            # ordinal position only when the printed Lesson heading is absent;
            # mark the association as inferred and cite an actual page block.
            expected=n-spans[unit][0]+1
            hs=[c for c in ordered if heading(c) and heading(c)[0]=="lesson" and c.y<height*.30]
            if not hs:
                a=next((c for c in ordered if c.kind in {"instruction","heading"} and not NOISE.fullmatch(c.text)),None)
                if a:
                    major="lesson";number=lesson_number=expected;anchor=a;facet=facet_anchor=None;inferred=True
        if n in starts and g>=6 and not rev:
            # Unit opening page often prints a curriculum map on the left
            # beside the actual Getting started material. Skip map entries.
            gs=[c for c in cs if heading(c)==("getting_started",None)]
            if gs:
                a=gs[0]
                ordered=[c for c in ordered if c.id==a.id or (c.y>=a.bottom-3 and (a.x<max(x.right for x in cs)*.45 or c.x>=a.x-max(x.right for x in cs)*.12))]
                ordered=[a]+[c for c in ordered if c.id!=a.id]
            else:
                # No authentic lesson start on this page: don't treat a map
                # as section content.
                continue
        for c in ordered:
            h=heading(c)
            if h:
                k,num=h
                if k=="lesson" and c.y>=height*.32:continue
                if k=="project" and c.text!=c.text.upper() and c.kind!="heading" and g>=6:h=None
                if h is None:
                    append(c,n,major,number,anchor,facet,facet_anchor,unit);continue
                if rev and k in MAJORS:
                    if k in {"language","skills","skills1","skills2"}:
                        facet=k;facet_anchor=c
                    continue
                if k in MAJORS or k=="lesson":
                    major=k;number=num;anchor=c;facet=None;facet_anchor=None;inferred=False
                    if k=="lesson":lesson_number=num
                elif k in FACETS:
                    # In upper secondary books Skills is printed as four
                    # independent section headings rather than a banner.
                    if k in {"reading","listening","speaking","writing"} and major not in {"review","selfcheck","funtime","extensionactivities","skills","skills1","skills2"}:
                        inferred_skills1=(6<=g<=9 and k in {"reading","speaking"}
                                             and (unit,n+1) in skills2_pages)
                        major="skills1" if inferred_skills1 else "skills"
                        number=None;anchor=c;facet=None;facet_anchor=None;inferred=inferred_skills1
                    facet=k;facet_anchor=c
                append(c,n,major,number,anchor,facet,facet_anchor,unit)
                continue
            if NOISE.fullmatch(c.text) or UNIT.match(c.text) or STOP.fullmatch(c.text):continue
            append(c,n,major,number,anchor,facet,facet_anchor,unit)
        # When OCR missed a primary Lesson heading, don't label remaining
        # page as the next lesson by guessing its number. Exact footer can
        # establish scope only if it is a valid standalone heading.
    return {"regions":list(regions.values()),"block_scopes":scopes}

@lru_cache(maxsize=20)
def _load(sha,stamp,profile_stamp):
    d=json.loads((source_dataset_path(sha)).read_text(encoding="utf8"))
    if d["source_sha256"]!=sha:raise ValueError("source SHA mismatch")
    profiles=[json.loads(p.read_text(encoding="utf8")) for p in sorted((ROOT/"data/working/unit_profiles_v1"/sha).glob("unit-*.json"))]
    return build_sections(d,profiles,book_index(GRAPH+sha))

def section_index(graph):
    if not re.fullmatch(GRAPH+r"[0-9a-f]{64}",graph):raise ValueError("untrusted graph")
    sha=graph.rsplit(":",1)[-1]
    p=source_dataset_path(sha)
    fs=sorted((ROOT/"data/working/unit_profiles_v1"/sha).glob("unit-*.json"))
    return _load(sha,p.stat().st_mtime_ns,tuple((f.name,f.stat().st_mtime_ns) for f in fs))

def matches(r,req,e):
    if e.units and r["unit"] not in e.units:return False
    if e.pages and not any(r["start"]<=n<=r["end"] for n in e.pages):return False
    for k in req["kinds"]:
        kind=r["kind"]
        ok=kind==k or (k=="review" and kind=="selfcheck") or (k=="language" and kind in {"closer1","closer2"}) or (k=="skills" and kind in {"skills1","skills2"}) or (r["facet"]==k) or (k=="lesson" and kind=="project" and r.get("lesson")==req["lesson"])
        if not ok:continue
        if k=="lesson" and req["lesson"]!=r.get("lesson"):continue
        if k in {"review","selfcheck","funtime","extensionactivities"} and req["number"] is not None and r["number"]!=req["number"]:continue
        if req["facets"] and r["facet"] not in req["facets"]:continue
        return True
    return False
