"""Local spoken audio attachment catalog, verified through exact source and ASR checks."""
from __future__ import annotations
from pathlib import Path
from hashlib import sha256
import json
from .library import entry_by_id

ROOT=Path(__file__).resolve().parents[2]/".runtime"/"audio_candidates"
MANIFEST=ROOT/"verified_recordings.json"

def _load():
    if not MANIFEST.is_file(): return {}
    value=json.loads(MANIFEST.read_text("utf8"))
    if value.get("schema_version")!=1:raise ValueError("Audio manifest schema mismatch")
    return {row["track_id"]:row for row in value["records"]}

def info(entry,records=None):
    records=_load() if records is None else records
    row=records.get(entry["id"])
    if not row or row.get("transcript_sha256")!=entry["sha256"]:return None
    if row.get("verification")!="asr_header_match":return None
    path=(ROOT/row["relative_path"]).resolve()
    if not path.is_relative_to(ROOT.resolve()) or path.suffix.lower()!=".mp3" or not path.is_file():return None
    return {**row,"path":path}

def summary(entry,records=None):
    row=info(entry,records)
    if not row:return {"audio_available":False}
    return {"audio_available":True,"audio_verification":"asr_header_match","audio_source_url":row["source_url"],
            "audio_sha256":row["sha256"],"audio_preview_url":"/api/robot/listening/preview/"+entry["id"]}

def open_recording(track_id):
    entry=entry_by_id(track_id)
    row=info(entry)
    if not row:raise KeyError(track_id)
    path=row["path"]
    if sha256(path.read_bytes()).hexdigest()!=row["sha256"]:
        raise ValueError("Audio SHA-256 mismatch")
    return path
