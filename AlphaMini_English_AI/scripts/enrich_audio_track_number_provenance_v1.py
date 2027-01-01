"""Find Track number embedded into a same-page exercise SourceBlock.

Stricter than the activity matcher: requires spoken page == physical PDF
page, same scoped section, the exact numeric Track value and >=24 chars of
shared normalized exercise text. Not an audio or teacher Gold check.
"""
from collections import Counter,defaultdict
from pathlib import Path
import json,re
from src.audio_transcripts.library import ROOT,catalog,verified_transcript
from src.rag.kb_adapter import KBDataReader
from scripts.enrich_audio_activity_provenance_v1 import scope_index,normal,overlap

F=ROOT/"provenance.json"
REPORT=ROOT.parents[1]/"data/reports/audio_track_provenance_v1.json"

def main():
    doc=json.loads(F.read_text("utf8"))
    reader=KBDataReader()
    by_scope=defaultdict(list)
    for grade in range(1,13):
        for volume in (1,2):
            rows=scope_index(reader,grade,volume)
            if rows:
                for (kind,num),items in rows.items():
                    by_scope[(grade,kind,num)].extend(items)
    successes=0
    for entry in catalog():
        item=doc["rows"][entry["id"]]
        if item["status"]!="UNVERIFIED_PDF_TRACK":
            continue
        claimed=item.get("spoken_page_number")
        if claimed is None:
            continue
        signature=normal(verified_transcript(entry)[:1400])
        candidates=[]
        for r in by_scope[(entry["grade"],entry["section_kind"],entry["section_number"])]:
            if r["pdf_page"]!=claimed:
                continue
            if not re.search(r"(?<!\d)"+str(entry["track_number"])+r"(?!\d)",r["text"]):
                continue
            score=overlap_24(signature,r["text"])
            if score>=24:
                candidates.append((score,r))
        if len({(r["volume"],r["pdf_page"]) for _,r in candidates})!=1:
            continue
        if not candidates:continue
        _,ref=max(candidates,key=lambda v:v[0])
        item.clear()
        item.update({k:v for k,v in ref.items() if k!="text"})
        item.update({"track_number":entry["track_number"],
                     "status":"PDF_TRACK_NUMBER_CONTEXT_ANCHORED",
                    "source_marker_kind":"source_number_and_distinctive_activity_text",
                    "spoken_page_number":claimed,
                    "spoken_page_equals_pdf_page":True,
                    "transcript_content_verified":False,
                    "audio_binary_verified":False})
        successes+=1
    F.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n","utf8")
    counts=Counter(x["status"] for x in doc["rows"].values())
    REPORT.write_text(json.dumps({
        "total":1419,"status_counts":dict(counts),
        "anchored_or_text_aligned":sum(n for k,n in counts.items() if k.startswith("PDF_")),
        "unverified":sum(n for k,n in counts.items() if k.startswith(("UNVERIFIED","AMBIGUOUS"))),
        "source_note":"PDF block or activity overlap does not independently verify transcript sound.",
    },ensure_ascii=False,indent=2)+"\n","utf8")
    print("NUMBER_AND_ACTIVITY",successes,"COUNTS",dict(counts),flush=True)

def overlap_24(txt,src):
    for size in (32,28,24):
        if len(src)<size:continue
        step=max(1,size//7)
        for offset in range(0,len(src)-size+1,step):
            if src[offset:offset+size] in txt:
                return size
        if src[-size:] in txt:return size
    return 0

if __name__=="__main__":
    main()

