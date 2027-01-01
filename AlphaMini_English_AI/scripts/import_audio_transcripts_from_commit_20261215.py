"""Import ONLY source TXT transcripts from the fetched audio commit.

No git reset/checkout/merge. The working tree is preserved. Source text
is copied verbatim; catalog stores references and checksums, NEVER transcripts.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path, PurePosixPath
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile

COMMIT="21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3"
ROOT=Path(__file__).resolve().parents[1]
GITROOT=ROOT.parent
DEST=ROOT/"src/audio_transcripts"
PREFIX="AlphaMini_English_AI/audio/"
PATTERN=re.compile(r"gs-(?P<grade>0[1-9]|1[0-2])/(?P<section>(?:Unit|Review) [0-9]+|Starter)/Track\s*(?P<track>[0-9]+)\.txt$",re.I)
RELEASE_INDEX=DEST/"catalog.json"
existing={}
if RELEASE_INDEX.is_file():
    previous=json.loads(RELEASE_INDEX.read_text("utf8"))
    if previous.get("source_commit")==COMMIT:
        existing={x["id"]:x for x in previous.get("entries",[]) if x.get("section_correction")}

proc=subprocess.Popen(["git","-C",str(GITROOT),"archive","--format=tar",COMMIT,
                       "AlphaMini_English_AI/audio"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
assert proc.stdout is not None
records=[]
verified=Counter()
max_bytes=1_000_000
try:
    with tarfile.open(fileobj=proc.stdout,mode="r|") as tar:
        for member in tar:
            if not member.isfile():
                continue
            name=member.name.removeprefix("./")
            if not name.startswith(PREFIX):
                raise ValueError(f"Unexpected archive entry {name!r}")
            relative=name[len(PREFIX):]
            if relative=="transcription_grades_05_12.log":
                continue
            match=PATTERN.fullmatch(relative)
            if not match:
                raise ValueError(f"Unexpected transcript path {relative!r}")
            path=PurePosixPath(relative)
            if ".." in path.parts or path.is_absolute() or member.size>max_bytes:
                raise ValueError(f"Unsafe transcript path or size {relative}")
            fp=tar.extractfile(member)
            if fp is None:
                raise ValueError(f"Cannot read {relative}")
            data=fp.read()
            if len(data)!=member.size:
                raise ValueError(f"Truncated transcript {relative}")
            try:
                decoded=data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Non UTF-8 transcript {relative}") from exc
            if not decoded.strip():
                raise ValueError(f"Empty transcript {relative}")
            if "\x00" in decoded:
                raise ValueError(f"Null bytes {relative}")
            output=DEST.joinpath(*path.parts)
            output.parent.mkdir(parents=True,exist_ok=True)
            if output.exists():
                if output.read_bytes()!=data:
                    raise RuntimeError(f"Refusing to overwrite modified transcript: {output}")
            else:
                with tempfile.NamedTemporaryFile(dir=output.parent,prefix=".audio-txt-",delete=False) as temp:
                    temp.write(data)
                    tmp=Path(temp.name)
                os.replace(tmp,output)
            grade=int(match["grade"])
            section=match["section"]
            number=int(re.search(r"\d+",section)[0]) if section!="Starter" else None
            kind="starter" if section=="Starter" else section.split()[0].lower()
            track=int(match["track"])
            canonical=relative  # Preserve exact case, padding and filename from commit.
            records.append({
                "id":f"gs{grade:02d}-{kind}{number or 0}-track{track}-{sha256(canonical.encode()).hexdigest()[:8]}",
                "grade":grade,"section_kind":kind,"section_number":number,
                "track_number":track,"track_label":"Track "+match["track"],
                "relative_path":canonical,"sha256":sha256(data).hexdigest(),
                "bytes":len(data),"source_commit":COMMIT,
                "source_type":"unverified_commit_transcript_txt",
                "audio_file":None,
            })
            old=existing.get(records[-1]["id"])
            if old:
                entry=records[-1]
                heading=re.match(r"\s*Review\s*([1-4])\b",decoded,re.I)
                if not (heading and old.get("section_kind")=="review"
                    and old.get("section_number")==int(heading[1])
                    and old.get("source_section_kind")==entry["section_kind"]
                    and old.get("source_section_number")==entry["section_number"]
                    and old.get("sha256")==entry["sha256"]
                    and old.get("relative_path")==entry["relative_path"]):
                    raise ValueError("Existing reviewed transcript section correction no longer matches source")
                for key in ("source_section_kind","source_section_number","section_kind","section_number","section_correction"):
                    entry[key]=old[key]
            verified[grade]+=1
finally:
    assert proc.stdout is not None
    proc.stdout.close()
    rc=proc.wait(timeout=30)
    if rc!=0:
        raise RuntimeError(proc.stderr.read().decode("utf8",errors="replace"))
assert len(records)==1419,(len(records),verified)
records.sort(key=lambda a:(a["grade"],a.get("source_section_kind",a["section_kind"]),a.get("source_section_number",a["section_number"]) or 0,a["track_number"]))
catalog={
    "schema":"alphamini-audio-transcript-catalog-v1",
    "source_commit":COMMIT,
    "source_branch":"origin/main",
    "integrity":"sha256_each_imported_txt",
    "content_verification":"NOT_PDF_VERIFIED_NOT_HUMAN_GOLD",
    "has_source_audio":False,
    "transcript_count":len(records),
    "grades":{str(grade):verified[grade] for grade in sorted(verified)},
    "entries":records,
}
DEST.mkdir(parents=True,exist_ok=True)
RELEASE_INDEX.write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+"\n","utf8")
print("IMPORTED",len(records),"GRADE_COUNTS",dict(sorted(verified.items())))
print("ROOT",DEST)
print("CATALOG",RELEASE_INDEX)
print("TOTAL_TEXT_BYTES",sum(x["bytes"] for x in records))
