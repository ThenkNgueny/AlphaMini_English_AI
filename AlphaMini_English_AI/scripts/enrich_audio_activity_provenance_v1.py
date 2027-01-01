"""Second, conservative audio-to-SourceBlock match by genuine shared text.

Used only when exact printed Track marker was not found. Link a physical PDF
SourceBlock when an independently registered book AND section scope AND
a distinctive >=32-character exact passage overlap coincide.
Page numbers spoken in audio are *not* physical page proof.
"""
from __future__ import annotations

from collections import Counter,defaultdict
from difflib import SequenceMatcher
from pathlib import Path
import json,re

from src.audio_transcripts.library import ROOT,catalog,verified_transcript
from src.rag.kb_adapter import KBDataReader

PROVENANCE=ROOT/"provenance.json"
REPORT=ROOT.parents[1]/"data/reports/audio_track_provenance_v1.json"
REV=re.compile(r"(?i)\breview\s*([1-9]\d?)\b")
INTRO_NORM=re.compile(r"[^a-z0-9]+")

def normal(text:str)->str:
    return INTRO_NORM.sub("",str(text).casefold())

def scope_index(reader,grade,volume):
    try:
        book=reader.registered_source(grade,volume)
    except (ValueError,LookupError,OSError,KeyError):
        return None
    profile=reader._unit_pages(book)
    pages=reader._dataset(book)["pages"]
    groups=defaultdict(list)
    last_review=None
    last_page=-99
    last_starter=-99
    for page in pages:
        number=int(page["page_number"])
        blocks=page.get("blocks") or []
        labels=[str(b.get("normalized_text") or "").strip() for b in blocks]
        lead=" ".join(labels[:7])
        match=REV.search(lead)
        if match and number not in profile:
            last_review=int(match.group(1))
            last_page=number
        if "starter" in lead.casefold() and number not in profile:
            last_starter=number
        if number in profile:
            kind,n="unit",profile[number]
        elif last_review and 0<=number-last_page<=2:
            kind,n="review",last_review
        elif 0<=number-last_starter<=2:
            kind,n="starter",None
        else:
            continue
        for block in blocks:
            raw=str(block.get("normalized_text") or "")
            normalized=normal(raw)
            if len(normalized)<32:
                continue
            groups[(kind,n)].append({
                "grade":grade,"volume":volume,
                "section_kind":kind,"section_number":n,
                "pdf_page":number,
                "source_sha256":book.source_sha256,
                "source_graph":"urn:alphamini:kb-v3:source:"+book.source_sha256,
                "source_block_id":block["block_id"],
                "text":normalized,
            })
    return groups

def overlap(txt,source):
    if len(txt)<32 or len(source)<32:
        return 0
    # exact collapsed-whitespace substring in OCR; window scan avoids
    # a quadratic full SequenceMatcher for all 1,419*SourceBlock pairs.
    best=0
    for length in (64,48,40,32):
        if len(source)<length:
            continue
        for offset in range(0,len(source)-length+1,max(1,length//6)):
            if source[offset:offset+length] in txt:
                return length
        if source[-length:] in txt:
            return length
    return best

def main():
    doc=json.loads(PROVENANCE.read_text("utf8"))
    entries=catalog()
    assert doc.get("track_count")==len(entries)==1419
    reader=KBDataReader()
    scope=defaultdict(list)
    for grade in range(1,13):
        for volume in (1,2):
            result=scope_index(reader,grade,volume)
            if result is None:continue
            for (kind,n),page_blocks in result.items():
                scope[(grade,kind,n)].extend(page_blocks)
        print("SCOPE",grade,flush=True)
    changed=0
    per_grade=Counter()
    for entry in entries:
        record=doc["rows"][entry["id"]]
        if record["status"]=="PDF_TRACK_AND_SECTION_ANCHORED":
            continue
        if record["status"]=="AMBIGUOUS_PDF_TRACK":
            # Never override an ambiguous Track number with mere text overlap.
            continue
        text=normal(verified_transcript(entry)[:1800])
        page_claim=record.get("spoken_page_number")
        results=[]
        for block in scope[(entry["grade"],entry["section_kind"],entry["section_number"])]:
            pdf_page=block["pdf_page"]
            if page_claim is not None and abs(pdf_page-page_claim)>4:
                continue
            score=overlap(text,block["text"])
            if score>=32:
                results.append((score,block))
        if not results:
            continue
        results.sort(key=lambda x:(-x[0],x[1]["pdf_page"],x[1]["source_block_id"]))
        winners=[(score,row) for score,row in results if score==results[0][0]]
        # A phrase may appear multiple times on the same physical PDF page,
        # but cannot identify a unique source block across different pages.
        identities={(r["volume"],r["pdf_page"]) for _,r in winners}
        if len(identities)!=1:
            continue
        score,anchor=results[0]
        record.clear()
        record.update({k:v for k,v in anchor.items() if k!="text"})
        record.update({
            "track_number":entry["track_number"],
            "status":"PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED",
            "source_marker_kind":"ocr_distinctive_shared_activity_text",
            "minimum_normalized_overlap_chars":score,
            "spoken_page_number":page_claim,
            "spoken_page_equals_pdf_page":page_claim==anchor["pdf_page"] if page_claim is not None else None,
            "transcript_content_verified":False,
            "audio_binary_verified":False,
        })
        changed+=1
        per_grade[entry["grade"]]+=1
    PROVENANCE.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n","utf8")
    counts=Counter(v["status"] for v in doc["rows"].values())
    report={
        "total":1419,"status_counts":dict(counts),
        "additional_text_aligned":changed,
        "text_aligned_by_grade":dict(per_grade),
        "unverified":sum(n for k,n in counts.items() if k.startswith(("UNVERIFIED","AMBIGUOUS"))),
        "scope_note":"Physical PDF Dataset text vs transcript intro. Audio waveform NOT verified.",
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    print("ENRICHED",json.dumps(report,ensure_ascii=False),flush=True)
    for entry in entries:
        if entry["grade"]==12 and entry["section_kind"]=="unit" and entry["section_number"]==7 and entry["track_number"]==52:
            print("GRADE12_UNIT7_TRACK52",doc["rows"][entry["id"]])
        if entry["grade"]==7 and entry["section_kind"]=="unit" and entry["section_number"]==1 and entry["track_number"]==2:
            print("GRADE7_UNIT1_TRACK2",doc["rows"][entry["id"]])

if __name__=="__main__":
    main()

