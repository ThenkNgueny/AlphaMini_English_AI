"""Source-bound, display-only spacing fixes, never modify KB evidence.

Only exact block-ID / SHA / page and original text matches are accepted.
The reviewed map permits changes to whitespace alone.
"""
import json,re
from pathlib import Path
from functools import lru_cache
ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/"data/reviewed/coursework_spacing_v1.json"
def signature(t):
    return re.sub(r"\s+","",t)
@lru_cache(maxsize=2)
def _read(stamp):
    return json.loads(PATH.read_text(encoding="utf8"))["sources"]
def corrections(row):
    if not PATH.exists():return {}
    sha=str(row.get("graph","")).rsplit(":",1)[-1]
    data=_read(PATH.stat().st_mtime_ns).get(sha,{})
    output={}
    for b in [*row.get("instruction_blocks",[]),*row.get("content_blocks",[]),*row.get("activity_blocks",[])]:
        bid=b.get("block","");old=b.get("text","")
        m=re.search(r"-p(\d+)-b\d+$",bid)
        if not m or not bid.startswith("d"+sha[:24]+"-"):continue
        pair=data.get(str(int(m.group(1))),{}).get(bid)
        if pair and len(pair)==2 and pair[0]==old and signature(old)==signature(pair[1]):
            output[old]=pair[1]
    return output
def display_row(row):
    from .coursework_visual_v1 import visual_corrections
    from .coursework_reconstruction_v1 import unified_corrections
    from .coursework_machine_spacing_v1 import machine_spacing
    unified=unified_corrections(row)
    if unified is None:
        visual=visual_corrections(row)
        machine=machine_spacing(row)
        legacy=corrections(row)
    else:
        visual,machine,legacy=unified['visual'],{**machine_spacing(row),**unified['machine']},{**unified['legacy'],**corrections(row)}
    from .coursework_visual_line_review_v1 import visual_line_corrections
    visual={**visual,**visual_line_corrections(row)}
    fixes={**machine,**legacy,**visual}
    if not fixes:return row
    out=dict(row)
    # Reconstruct instruction from exact source blocks, not substring guesses.
    inst=row.get("instruction_blocks",[])
    if inst and " ".join(x["text"] for x in inst)==row.get("label"):
        out["label"]=" ".join(fixes.get(x["text"],x["text"]) for x in inst)
    if "content_lines" in row:
        out["content_lines"]=[" | ".join(fixes.get(x,x) for x in s.split(" | ")) for s in row["content_lines"]]
    if "content_blocks" in row:
        out["content_blocks"]=[dict(b,text=fixes.get(b["text"],b["text"])) for b in row["content_blocks"]]
    if "structured_lines" in row:
        # Reuse exact per-block corrections in geometry-rendered Review
        # lines; longest exact source strings first, never regenerate text.
        def substitute(line):
            for old,new in sorted(fixes.items(),key=lambda x:-len(x[0])):
                if old:
                    line=re.sub(r"(?<![A-Za-z0-9])"+re.escape(old)+r"(?![A-Za-z0-9])",lambda _:new,line)
            return line
        out["structured_lines"]=[substitute(x) for x in row["structured_lines"]]
    if "activities" in row:
        # A multi-block activity may be reconstructed only when the full
        # original string is a single verified block; otherwise keep verbatim.
        activity_blocks=row.get("activity_blocks",[])
        activities=[]
        for text in row["activities"]:
            replacement=fixes.get(text,text)
            # Match exactly one contiguous run of verified instruction blocks.
            matches=set()
            for i in range(len(activity_blocks)):
                for n in range(1,min(5,len(activity_blocks)-i)+1):
                    run=activity_blocks[i:i+n]
                    if " ".join(x["text"] for x in run)==text:
                        matches.add(" ".join(fixes.get(x["text"],x["text"]) for x in run))
            if len(matches)==1:replacement=matches.pop()
            activities.append(replacement)
        out["activities"]=activities
        out["activity_blocks"]=[dict(b,text=fixes.get(b["text"],b["text"])) for b in activity_blocks]
    out["spacing_reviewed"]=True
    if machine:out["machine_spacing_corroborated"]=True
    if visual:out["visual_transcription_reviewed"]=True
    return out
