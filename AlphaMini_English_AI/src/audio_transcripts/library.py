"""Exact local TXT references from the user's pinned Git commit, never original audio."""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from src.question_answering.semantic_facets_v3 import fold

COMMIT="21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3"
MANIFEST_SHA256="cf282a500db7acd7e36fb80d1e714850f33aa661033a21b31ef62d0b484c572a"
BASE=Path(__file__).resolve().parents[2]/".runtime"/"audio_transcripts"
ROOT=BASE/"files"
MANIFEST=BASE/"manifest.json"
SOURCE_TYPE="git_transcript_txt_not_pdf_verified"

@lru_cache(maxsize=1)
def _catalog():
    raw=MANIFEST.read_bytes()
    if hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()!=MANIFEST_SHA256:
        raise ValueError("Transcript manifest SHA-256 mismatch")
    value=json.loads(raw)
    rows=value["tracks"]
    if value.get("source_commit")!=COMMIT or len(rows)!=1419:
        raise ValueError("Invalid transcript manifest")
    result={row["id"]:row for row in rows}
    if len(result)!=len(rows): raise ValueError("Duplicate transcript ID")
    return result

def catalog():
    return [dict(row) for row in _catalog().values()]

def entry_by_id(ident):
    return dict(_catalog()[ident])

def verified_transcript(entry):
    authoritative=_catalog().get(entry.get("id"))
    if authoritative is None or dict(entry)!=authoritative:
        raise ValueError("Transcript metadata mismatch")
    root=ROOT.resolve()
    path=(root/authoritative["relative_path"]).resolve()
    if not path.is_relative_to(root): raise ValueError("Transcript escapes root")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=authoritative["sha256"]:
        raise ValueError("Transcript SHA-256 mismatch")
    obj=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if obj!=authoritative["git_blob_sha1"]: raise ValueError("Git blob mismatch")
    return raw.decode("utf-8-sig").strip()

@dataclass(frozen=True)
class Request:
    grade:int|None
    section_kind:str|None
    section_number:int|None
    track:int|None

@dataclass(frozen=True)
class Answer:
    intent:str
    answer:str
    error:str|None
    sources:tuple
    transcript:str=""

def parse_request(question,grade_scope=None,unit_scope=None):
    text=fold(question)
    if not re.search(r"\b(?:bai nghe|doan nghe|noi dung nghe|listening|audio|transcript|txt|track\s*\d+|cac track)\b",text):
        return None
    grades={int(x) for x in re.findall(r"\b(?:lop|grade)\s*(\d{1,2})\b",text)}
    if grade_scope is not None: grades.add(int(grade_scope))
    grade=next(iter(grades)) if len(grades)==1 and 1<=next(iter(grades))<=12 else None
    sections=set()
    for label,number in re.findall(r"\b(unit|review|on tap|bai)\s*(\d{1,2})\b",text):
        # A generic 'bai 2' can refer to activity 2, not necessarily Unit.
        if label=="bai": continue
        sections.add(("review" if label in {"review","on tap"} else "unit",int(number)))
    if re.search(r"\bstarter\b",text): sections.add(("starter",None))
    if unit_scope is not None:
        sections.add(("unit",int(unit_scope)))
    if len(sections)>1: grade=None
    kind,number=next(iter(sections)) if len(sections)==1 else (None,None)
    tracks={int(x) for x in re.findall(r"\btrack\s*(\d{1,4})\b",text)}
    if len(tracks)>1: grade=None
    track=next(iter(tracks)) if len(tracks)==1 else None
    return Request(grade,kind,number,track)

def matching(req):
    if req.grade is None:return []
    return [row for row in catalog()
            if row["grade"]==req.grade
            and (req.section_kind is None or row["section_kind"]==req.section_kind)
            and (req.section_number is None or row["section_number"]==req.section_number)
            and (req.track is None or row["track_number"]==req.track)]

def evidence(entry):
    authoritative=entry_by_id(entry["id"])
    from .verified_catalog import provenance
    proof=provenance(authoritative)
    raw={"id":authoritative["id"],"source_type":SOURCE_TYPE,"source_commit":COMMIT,
         "relative_path":authoritative["relative_path"],"sha256":authoritative["sha256"],
         "grade":authoritative["grade"],"section_kind":authoritative["section_kind"],
         "section_number":authoritative["section_number"],"track_number":authoritative["track_number"],
         "audio_file_available":False,"pdf_verification_status":proof["status"]}
    return {"subject":authoritative["id"],"predicate":"hasTranscriptReference",
            "object":authoritative["filename"],"raw":raw}

def source_from_evidence(proofs):
    if len(proofs)!=1:return None
    try:
        proof=proofs[0]; raw=proof["raw"]
        row=entry_by_id(raw["id"])
        canonical=evidence(row)
        if proof.get("object")!=canonical["object"] or any(raw.get(k)!=v for k,v in canonical["raw"].items()):
            return None
        return verified_transcript(row)
    except (KeyError,OSError,ValueError,TypeError,UnicodeError):
        return None

def scope_label(row):
    kind={"unit":"Unit","review":"Review","starter":"Starter"}[row["section_kind"]]
    return f"Lớp {row['grade']} · {kind}"+(f" {row['section_number']}" if row["section_number"] is not None else "")+f" · Track {row['track_number']}"

def answer_request(req):
    if req.grade is None:
        return Answer("AUDIO_TRANSCRIPT_CLARIFY","Hãy chọn đúng một lớp và một Unit/Review/Track.",None,())
    rows=matching(req)
    if not rows:
        return Answer("AUDIO_TRANSCRIPT_NOT_FOUND","Không có bản TXT đúng phạm vi đã chọn.","audio_transcript_not_found",())
    if len(rows)>1:
        labels="\n".join("- "+scope_label(row) for row in rows[:40])
        more=f"\nCòn {len(rows)-40} Track; hãy lọc Unit/Review." if len(rows)>40 else ""
        return Answer("AUDIO_TRANSCRIPT_SELECT_TRACK","Chọn Track cần đọc:\n"+labels+more,None,tuple(rows[:40]))
    row=rows[0]
    try:
        transcript=verified_transcript(row)
    except (OSError,ValueError,UnicodeError):
        return Answer("AUDIO_TRANSCRIPT_INTEGRITY_ERROR","Bản TXT không vượt qua kiểm tra nguồn.","audio_transcript_integrity_error",())
    return Answer("GET_AUDIO_TRANSCRIPT",transcript,None,(row,),transcript)

def verify_fuseki_reference(entry):
    # Local restore contains no published audio metadata graph. Do not
    # misrepresent a Git reference as a KB result. An explicit approved
    # graph-publication phase must precede support for this verification.
    return False
