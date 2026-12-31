"""Conservative source-anchored Track metadata, zero invented PDF citations.

Match the exact Track marker and number in registered physical KB SourceBlocks
under the authoritative Unit profile or a printed Review/Starter heading.
Never infer a source page from an audio narration's "Page N" alone.
Transcript TXT authenticity != soundtrack authenticity.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from src.audio_transcripts.library import COMMIT, catalog, verified_transcript
from src.rag.kb_adapter import KBDataReader

ROOT=Path(__file__).resolve().parents[1]
TARGET=ROOT/"src/audio_transcripts/provenance.json"
REPORT=ROOT/"data/reports/audio_track_provenance_v1.json"
TRACK_PAT=re.compile(r"(?i)\btrack\s*0*(\d{1,3})\b")
TRACK_ONLY=re.compile(r"(?i)^\s*track\s*$")
INTEGER=re.compile(r"^\s*0*(\d{1,3})\s*$")
REVIEW=re.compile(r"(?i)\breview\s*([1-9]\d?)\b")
STARTER=re.compile(r"(?i)\bstarter\b")
PAGE=re.compile(r"(?i)\bpage\s*(\d{1,3})\b")


def scan_book(reader,grade,volume):
    try:
        book=reader.registered_source(grade,volume)
    except (ValueError,KeyError,LookupError,OSError):
        return None
    units=reader._unit_pages(book)
    dataset=reader._dataset(book)
    sections=[]
    review_number=None
    review_head_page=-1
    starter_page=-1
    for page in dataset["pages"]:
        number=int(page["page_number"])
        blocks=page.get("blocks") or []
        labels=[str(b.get("normalized_text") or "").strip() for b in blocks]
        lead=" ".join(labels[:7])
        review=REVIEW.search(lead)
        if review and number not in units:
            review_number=int(review.group(1))
            review_head_page=number
        if STARTER.search(lead) and number not in units:
            starter_page=number
        # Never extrapolate a Review beyond three physical PDF pages.
        if number in units:
            kind,num="unit",units[number]
        elif review_number is not None and 0<=number-review_head_page<=2:
            kind,num="review",review_number
        elif starter_page>=0 and 0<=number-starter_page<=2:
            kind,num="starter",None
        else:
            kind,num=None,None
        if kind is None:
            continue
        matches=[]
        for i,label in enumerate(labels):
            found=TRACK_PAT.search(label)
            if found:
                matches.append((int(found.group(1)),blocks[i]["block_id"],blocks[i]["block_id"]))
            elif TRACK_ONLY.fullmatch(label):
                for jump in (1,2):
                    j=i+jump
                    if j>=len(labels):break
                    num_match=INTEGER.fullmatch(labels[j])
                    if num_match:
                        matches.append((int(num_match.group(1)),blocks[i]["block_id"],blocks[j]["block_id"]))
                        break
        for number_track,marker_id,number_id in matches:
            if not 1<=number_track<=299:
                continue
            sections.append({
                "grade":grade,"volume":volume,
                "section_kind":kind,"section_number":num,
                "track_number":number_track,
                "pdf_page":number,
                "source_sha256":book.source_sha256,
                "source_graph":"urn:alphamini:kb-v3:source:"+book.source_sha256,
                "source_block_id":marker_id,
                "source_number_block_id":number_id,
                "source_marker_kind":"printed_track_label",
            })
    return sections


def main():
    entries=catalog()
    reader=KBDataReader()
    grouped=defaultdict(list)
    by_grade=defaultdict(set)
    for x in entries:
        by_grade[x["grade"]].add((x["section_kind"],x["section_number"]))
    for grade in sorted(by_grade):
        for volume in (1,2):
            source=scan_book(reader,grade,volume)
            if source is None:continue
            for row in source:
                grouped[(grade,row["section_kind"],row["section_number"],row["track_number"])].append(row)
        print("SCANNED_GRADE",grade,flush=True)
    rows={}
    stats=Counter()
    per_grade=Counter()
    for entry in entries:
        key=(entry["grade"],entry["section_kind"],entry["section_number"],entry["track_number"])
        matches=grouped.get(key,[])
        text=verified_transcript(entry)
        claimed_match=PAGE.search(text[:380])
        claimed=int(claimed_match.group(1)) if claimed_match else None
        if len(matches)>1 and claimed is not None:
            exact=[m for m in matches if m["pdf_page"]==claimed]
            if len(exact)==1:
                matches=exact
        if len(matches)==1:
            record=dict(matches[0])
            record.update({
                "status":"PDF_TRACK_AND_SECTION_ANCHORED",
                "spoken_page_number":claimed,
                "spoken_page_equals_pdf_page":claimed==matches[0]["pdf_page"] if claimed is not None else None,
                "transcript_content_verified":False,
                "audio_binary_verified":False,
            })
            per_grade[entry["grade"]]+=1
        else:
            record={
                "status":"AMBIGUOUS_PDF_TRACK" if len(matches)>1 else "UNVERIFIED_PDF_TRACK",
                "spoken_page_number":claimed,
                "transcript_content_verified":False,
                "audio_binary_verified":False,
                "candidate_count":len(matches),
            }
        rows[entry["id"]]=record
        stats[record["status"]]+=1
    assert len(rows)==1419
    serialized={
        "schema":"alphamini-audio-source-provenance-v1",
        "source_commit":COMMIT,
        "base_catalog_sha256":sha256((ROOT/"src/audio_transcripts/catalog.json").read_bytes()).hexdigest(),
        "track_count":1419,
        "anchoring_policy":"registered_PDF_Dataset_exact_Track_marker_and_section",
        "scope_claims":"PDF track marker only; NOT transcript or recorded audio Gold",
        "rows":rows,
    }
    TARGET.write_text(json.dumps(serialized,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    report={"status_counts":dict(stats),"anchored_by_grade":dict(per_grade),
            "total":len(rows),"unverified":1419-stats["PDF_TRACK_AND_SECTION_ANCHORED"]}
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("PROVENANCE_RESULT",json.dumps(report,ensure_ascii=False),flush=True)
    for x in entries:
        if x["grade"]==3 and x["section_kind"]=="review" and x["section_number"]==1 and x["track_number"]==55:
            print("SAMPLE_3_R1_T55",json.dumps(rows[x["id"]],ensure_ascii=False))


if __name__=="__main__":
    main()

