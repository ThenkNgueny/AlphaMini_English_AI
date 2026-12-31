"""Read-only provenance sidecar and safe UI catalogue selectors.

Source authority: exact registered KB Dataset Track marker, not the transcript
header's Page number. Never assign unverified PDF page/SourceBlock.
"""
from __future__ import annotations
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json

from .library import CATALOG,catalog,COMMIT,ROOT,verified_transcript

PROVENANCE=ROOT/"provenance.json"
STATUS_VERIFIED="PDF_TRACK_AND_SECTION_ANCHORED"
SUPPORTED_ANCHORS=frozenset({
    "PDF_TRACK_AND_SECTION_ANCHORED",
    "PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED",
    "PDF_TRACK_NUMBER_CONTEXT_ANCHORED",
})


@lru_cache(maxsize=8)
def _load_provenance(ns:int,size:int,catalog_sha:str) -> dict:
    doc=json.loads(PROVENANCE.read_text(encoding="utf8"))
    if (doc.get("schema")!="alphamini-audio-source-provenance-v1"
        or doc.get("source_commit")!=COMMIT
        or doc.get("track_count")!=len(catalog())
        or doc.get("base_catalog_sha256")!=catalog_sha
        or set(doc.get("rows",{}))!={entry["id"] for entry in catalog()}):
        raise ValueError("Audio provenance index is stale or inconsistent")
    return doc["rows"]


@lru_cache(maxsize=4)
def _id_index(ns:int,size:int) -> dict:
    return {row["id"]:row for row in catalog()}


def by_id(track_id:str) -> dict|None:
    if not isinstance(track_id,str) or not 1<=len(track_id)<=120:
        return None
    stamp=CATALOG.stat()
    return _id_index(stamp.st_mtime_ns,stamp.st_size).get(track_id)


@lru_cache(maxsize=4)
def _catalog_fingerprint(ns:int,size:int) -> str:
    return sha256(CATALOG.read_bytes()).hexdigest()


def provenance(entry:dict) -> dict:
    row=by_id(entry.get("id",""))
    if row is None or row!=entry:
        raise ValueError("Unknown/mismatched audio catalog entry")
    if not PROVENANCE.is_file():
        return {"status":"UNVERIFIED_PDF_TRACK"}
    stat=PROVENANCE.stat()
    stamp=CATALOG.stat()
    rows=_load_provenance(stat.st_mtime_ns,stat.st_size,
                          _catalog_fingerprint(stamp.st_mtime_ns,stamp.st_size))
    value=dict(rows[entry["id"]])
    if value.get("status") in SUPPORTED_ANCHORS:
        if (value.get("grade")!=entry["grade"]
            or value.get("section_kind")!=entry["section_kind"]
            or value.get("section_number")!=entry["section_number"]
            or value.get("track_number")!=entry["track_number"]
            or not isinstance(value.get("pdf_page"),int)
            or not isinstance(value.get("volume"),int)
            or not str(value.get("source_block_id","")).startswith("d")):
            raise ValueError("Audio PDF Track/source identity mismatch")
    return value


def listing(*,grade:int|None=None,volume:int|None=None,
            section_kind:str|None=None,section_number:int|None=None,
            track_no:int|None=None,page:int=1,page_size:int=24) -> dict:
    if grade is not None and not 1<=grade<=12:
        raise ValueError("grade must be 1..12")
    if volume is not None and volume not in (1,2):
        raise ValueError("volume must be 1 or 2")
    if section_kind not in (None,"unit","review","starter"):
        raise ValueError("section_kind must be unit, review or starter")
    if section_number is not None and not 1<=section_number<=30:
        raise ValueError("section_number must be 1..30")
    if track_no is not None and not 1<=track_no<=299:
        raise ValueError("track_no must be 1..299")
    if not 1<=page<=200 or not 1<=page_size<=50:
        raise ValueError("invalid pagination")
    rows=[]
    all_entries=catalog()
    duplicates={}
    for item in all_entries:
        duplicates.setdefault((item["grade"],item["sha256"]),[]).append(item)
    for row in all_entries:
        if grade is not None and row["grade"]!=grade:continue
        if section_kind is not None and row["section_kind"]!=section_kind:continue
        if section_number is not None and row["section_number"]!=section_number:continue
        if track_no is not None and row["track_number"]!=track_no:continue
        proof=provenance(row)
        # A volume filter never silently interprets an unknown book as Volume 1.
        correction=proof.get("section_correction") or {}
        known_volume=proof.get("volume") if proof["status"] in SUPPORTED_ANCHORS else correction.get("volume")
        if volume is not None and known_volume!=volume:continue
        rows.append((row,proof))
    offset=(page-1)*page_size
    shown=[]
    for entry,proof in rows[offset:offset+page_size]:
        correction=proof.get("section_correction") or {}
        duplicate_refs=[{"track_number":e["track_number"],"section_kind":e["section_kind"],"section_number":e["section_number"]} for e in duplicates[(entry["grade"],entry["sha256"])] if e["id"]!=entry["id"]]
        shown.append({
            "track_id":entry["id"],"grade":entry["grade"],
            "volume":proof.get("volume") if proof["status"] in SUPPORTED_ANCHORS else correction.get("volume"),
            "section_heading_pdf_page":correction.get("review_heading_pdf_page"),
            "duplicate_content_refs":duplicate_refs,
            "section_kind":entry["section_kind"],
            "section_number":entry["section_number"],
            "track_number":entry["track_number"],
            "filename":Path(entry["relative_path"]).name,
            "source_type":"git_transcript_txt_not_audio_recording",
            "pdf_status":proof["status"],
            "pdf_page":proof.get("pdf_page") if proof["status"] in SUPPORTED_ANCHORS else None,
            "source_block_id":proof.get("source_block_id") if proof["status"] in SUPPORTED_ANCHORS else None,
            "audio_available":False,
            "transcript_sha256":entry["sha256"],
        })
    return {"total":len(rows),"page":page,"page_size":page_size,
            "pages":(len(rows)+page_size-1)//page_size,
            "tracks":shown,"audio_recordings_available":False,
            "pdf_track_anchor_count":sum(1 for _,proof in rows
                    if proof["status"]==STATUS_VERIFIED),
            "pdf_source_alignment_count":sum(1 for _,proof in rows
                    if proof["status"] in SUPPORTED_ANCHORS),
            "metadata_warning":"TXT từ Git; không có MP3 và chưa xác nhận lời thoại với audio gốc."}


def open_track(track_id:str) -> dict:
    entry=by_id(track_id)
    if entry is None:
        raise KeyError(track_id)
    content=verified_transcript(entry)
    proof=provenance(entry)
    return {
        "track_id":entry["id"],"grade":entry["grade"],
        "section_kind":entry["section_kind"],
        "section_number":entry["section_number"],
        "track_number":entry["track_number"],
        "filename":Path(entry["relative_path"]).name,
        "transcript":content,
        "transcript_sha256":entry["sha256"],
        "source_commit":COMMIT,
        "audio_available":False,
        "pdf_evidence":proof,
    }

