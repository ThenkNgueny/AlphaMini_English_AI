"""Independent source-identity audit of the 1,419 audio transcript references.

Checks exact registered books, PDF pages, printed Track labels/section and
distinctive activity SourceBlock overlap. Cannot verify audio waveform or
teacher Gold and never claims to.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import json
import sys

from src.audio_transcripts.library import catalog,verified_transcript
from src.audio_transcripts.verified_catalog import provenance,SUPPORTED_ANCHORS
from src.rag.kb_adapter import KBDataReader
from scripts.build_audio_source_provenance_v1 import scan_book
from scripts.enrich_audio_activity_provenance_v1 import normal,overlap
from scripts.enrich_audio_track_number_provenance_v1 import overlap_24

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/reports/audio_source_anchor_acceptance_v1.json"


def audit():
    reader=KBDataReader()
    data={}
    track_sources=set()
    for grade in range(1,13):
        for volume in (1,2):
            try:
                source=reader.registered_source(grade,volume)
            except ValueError:
                continue
            physical=reader._dataset(source)
            pages={}
            for page in physical["pages"]:
                number=int(page["page_number"])
                pages[number]={str(block["block_id"]):str(block.get("normalized_text") or "")
                               for block in page.get("blocks") or []}
            data[(grade,volume)]=(source,pages,reader._unit_pages(source))
            for ref in scan_book(reader,grade,volume) or []:
                track_sources.add((
                    grade,volume,ref["section_kind"],ref["section_number"],
                    ref["track_number"],ref["pdf_page"],ref["source_block_id"],
                    ref["source_number_block_id"]))
    counts=Counter()
    problems=[]
    for entry in catalog():
        proof=provenance(entry)
        status=proof["status"]
        counts[status]+=1
        try:
            raw=verified_transcript(entry)
            if status not in SUPPORTED_ANCHORS:
                assert "pdf_page" not in proof and "source_block_id" not in proof
                continue
            source,pages,unit_spans=data[(entry["grade"],proof["volume"])]
            assert source.source_sha256==proof["source_sha256"]
            assert proof["pdf_page"] in pages
            label=pages[proof["pdf_page"]][proof["source_block_id"]]
            assert proof["section_kind"]==entry["section_kind"]
            assert proof["section_number"]==entry["section_number"]
            assert proof["track_number"]==entry["track_number"]
            if entry["section_kind"]=="unit":
                assert unit_spans.get(proof["pdf_page"])==entry["section_number"]
            if status=="PDF_TRACK_AND_SECTION_ANCHORED":
                identity=(
                    entry["grade"],proof["volume"],entry["section_kind"],
                    entry["section_number"],entry["track_number"],
                    proof["pdf_page"],proof["source_block_id"],
                    proof["source_number_block_id"],
                )
                assert identity in track_sources
            elif status=="PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED":
                assert overlap(normal(raw[:1800]),normal(label))>=32
            elif status=="PDF_TRACK_NUMBER_CONTEXT_ANCHORED":
                assert overlap_24(normal(raw[:1400]),normal(label))>=24
            assert proof["transcript_content_verified"] is False
            assert proof["audio_binary_verified"] is False
        except (AssertionError, KeyError, ValueError,OSError) as exc:
            problems.append({
                "track_id":entry["id"],"status":status,
                "problem":str(exc)[:180] or type(exc).__name__,
            })
    report={
        "status":"PASS_SOURCE_METADATA_ONLY" if not problems else "FAILED_SOURCE_METADATA",
        "counts":dict(counts),"catalog_count":len(catalog()),
        "anchored":sum(c for s,c in counts.items() if s in SUPPORTED_ANCHORS),
        "unverified":sum(c for s,c in counts.items() if s not in SUPPORTED_ANCHORS),
        "issues":problems,
        "limitations":[
            "PDF Dataset SourceBlock overlap is not human review of printed PDF image.",
            "SourceBlock identity does not verify exact spoken transcript or MP3 audio.",
        ],
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    print(json.dumps(report,ensure_ascii=False)[:9500])
    return not problems

if __name__=="__main__":
    sys.exit(0 if audit() else 1)

