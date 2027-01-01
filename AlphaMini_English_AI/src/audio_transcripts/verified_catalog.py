"""Paginated immutable TXT index. No fabricated audio/PDF positions."""
from __future__ import annotations
import math
from .library import catalog,entry_by_id,verified_transcript,COMMIT
from .recording_catalog import summary, _load, open_recording
SUPPORTED_ANCHORS=frozenset()

def by_id(track_id):
    return entry_by_id(track_id)

def provenance(entry):
    # Canonical PDF data and original recording are not present on this host.
    return {"status":"UNVERIFIED_PDF_TRACK","audio_binary_verified":False,
            "transcript_content_verified":False,"source_commit":COMMIT}

def _public(entry, records=None):
    return {"track_id":entry["id"],"grade":entry["grade"],"section_kind":entry["section_kind"],
            "section_number":entry["section_number"],"track_number":entry["track_number"],
            "filename":entry["filename"],"source_commit":COMMIT,**summary(entry, records),
            "pdf_status":"UNVERIFIED_PDF_TRACK","pdf_page":None,"source_block_id":None,"volume":None}

def listing(grade=None,volume=None,section_kind=None,section_number=None,track_no=None,page=1,page_size=24):
    if grade is not None and not 1<=grade<=12: raise ValueError("Invalid grade")
    if volume is not None and volume not in (1,2): raise ValueError("Invalid volume")
    if section_kind is not None and section_kind not in ("unit","review","starter"): raise ValueError("Invalid section kind")
    if section_number is not None and section_number<1: raise ValueError("Invalid section number")
    if track_no is not None and track_no<0: raise ValueError("Invalid track")
    if page<1 or not 1<=page_size<=100: raise ValueError("Invalid pagination")
    rows=[r for r in catalog() if (grade is None or r["grade"]==grade)
          and (section_kind is None or r["section_kind"]==section_kind)
          and (section_number is None or r["section_number"]==section_number)
          and (track_no is None or r["track_number"]==track_no)]
    # Never apply a guessed PDF volume to a labelled transcript.
    if volume is not None: rows=[]
    total=len(rows)
    records=_load()
    audio_count=sum(bool(summary(r, records)["audio_available"]) for r in rows)
    return {"total":total,"pages":math.ceil(total/page_size),"page":page,
            "page_size":page_size,"tracks":[_public(r, records) for r in rows[(page-1)*page_size:page*page_size]],
            "pdf_track_anchor_count":0,"pdf_source_alignment_count":0,
            "audio_binary_count":audio_count,"source_commit":COMMIT,"coverage":"git_txt_only"}

def open_track(track_id):
    row=by_id(track_id)
    text=verified_transcript(row)
    result=_public(row)
    integrity=False
    if result.get("audio_available"):
        try:
            open_recording(track_id)
            integrity=True
        except (KeyError, ValueError, OSError):
            result["audio_available"]=False
    return {**result,"transcript":text,
            "transcript_integrity_verified":True,"audio_integrity_verified":integrity,
            "transcript_sha256":row["sha256"],"pdf_evidence":provenance(row)}
