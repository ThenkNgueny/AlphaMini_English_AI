"""Display-only exercise grouping. Preserve source words, speaker/option boundaries."""
import re
from .coursework_layout_v2 import _source_page,_matching
from .coursework_index_v1 import Cell

SPEAKER=re.compile(r"^(?P<name>[A-Za-z][A-Za-z .'-]{0,28}):\s*(?P<text>.*)$")
EXCLUDED={"word bank","example","examples","note","notes","remember","answer","answers","hint","hints","useful expressions","vocabulary","grammar","speaker","task","statement","question","option"}
def dialog_turns(values,label):
    # Explicit printed colon labels, not A./B./C. choices.
    entries=[]
    for raw in values:
        v=str(raw).strip()
        # A row such as "Mai: | Ms Hoa, ..." is a printed speaker label
        # followed by its utterance, not unrelated columns.
        if " | " in v:
            first,rest=v.split(" | ",1)
            m=SPEAKER.fullmatch(first)
            if m and not m["text"]:v=first+" "+rest.replace(" | "," ")
        m=SPEAKER.fullmatch(v)
        if m and m["name"].strip().casefold() not in EXCLUDED:
            name=re.sub(r"^(Mr|Mrs|Ms|Miss|Dr)(?=[A-Z])",r"\1 ",m["name"])
            entries.append((name,m["text"],v))
        else:entries.append((None,v,v))
    names={name.casefold() for name,_,_ in entries if name}
    if len(names)<2:return None
    # Require a dialogue task or multiple actual turns, not a generic list
    # of stand-alone labels. Never infer an omitted speaker.
    dialog=bool(re.search(r"conversation|dialogue|dialog|role.play",str(label),re.I))
    if not dialog and len([x for x in entries if x[0]])<3:return None
    output=[];turn=None;parts=[]
    def flush():
        nonlocal turn,parts
        if turn is not None:
            output.extend(["",f"**{turn}:** "+" ".join(parts).strip()])
        turn=None;parts=[]
    for name,content,raw in entries:
        if name:
            flush();turn=name
            if content:parts.append(content)
        elif turn is not None:
            # If a new numbered question/option starts, it is no longer
            # a continuation of the previous speaker.
            if re.match(r"^(?:\d{1,3}[.)]\s*|[A-D][.)]\s+)",content) or (parts and parts[-1].endswith("?") and re.match(r"^\(\d+\)",content)):
                flush();output.append("- "+content)
            else:parts.append(content)
        elif content:output.append(content)
    flush()
    return output

def complete_instruction(row,values):
    label=str(row.get("label") or "").strip()
    if row.get("student_layout_reviewed") or not values or not row.get("instruction_blocks"):return label,list(values),False
    # Only a syntactically unfinished instruction can absorb physical
    # adjacent, lower-case continuation cells, and only in the same lane.
    if not re.search(r"\b(?:to|the|in|on|of|with|and|using|from|following|correct|given|suitable|appropriate|about|below|above|these|those)\s*$",label,re.I):return label,list(values),False
    try:
        pg=_source_page(row["graph"],int(row["page"]))
        source={b["block_id"]:b for b in pg["blocks"]}
        def geometry(id):
            b=source[id]["bbox"];return (min(b[::2]),min(b[1::2]),max(b[::2]),max(b[1::2]))
        previous=geometry(row["instruction_blocks"][-1]["block"])
        blocks=row.get("content_blocks") or []
        remaining=list(values);added=[]
        for value in list(values)[:3]:
            text=str(value).strip()
            if not text or " | " in text or not re.match(r"^[a-z]",text):break
            matches=[b for b in blocks if str(b.get("text") or "").strip()==text]
            if len(matches)!=1:break
            current=geometry(matches[0]["block"]);h=max(1,previous[3]-previous[1])
            if not (-.25*h<=current[1]-previous[3]<=.85*h and abs(current[0]-previous[0])<=1.9*h):break
            added.append(text);remaining.pop(0);previous=current
            if re.search(r"[.!?]$",text):return " ".join([label,*added]),remaining,True
    except (KeyError,TypeError,ValueError,OSError):pass
    return label,list(values),False

def geometry_matching(blocks,label):
    if "match" not in str(label).casefold() and "join" not in str(label).casefold():return None
    items=[]
    for b in blocks or []:
        box=b.get("bbox")
        if not isinstance(box,list) or len(box)!=4:continue
        items.append(Cell(str(b.get("block")),str(b.get("text") or ""),"",*box))
    # Require all cells mapped; partial geometry must not discard options.
    if len(items)!=len(blocks or []):return None
    return _matching(items,"match")
