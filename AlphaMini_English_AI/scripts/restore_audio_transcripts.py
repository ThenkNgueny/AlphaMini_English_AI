"""Restore the pinned, locally available transcript TXT snapshot without checkout or network."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

COMMIT="21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3"
PROJECT=Path(__file__).resolve().parents[1]
DEST=PROJECT/".runtime"/"audio_transcripts"
ENV={**os.environ,"GIT_NO_LAZY_FETCH":"1"}
PATTERN=re.compile(r"gs-(\d{2})/(Unit|Review|Starter)(?:\s+(\d+))?/Track\s*(\d+)\.txt",re.I)

def git(*args,input=None):
    return subprocess.run(["git","-C",str(PROJECT),*args],input=input,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,env=ENV,check=True).stdout

def restore():
    prefix=git("rev-parse","--show-prefix").decode().strip()+"audio/"
    raw=git("ls-tree","-rz",COMMIT,"--","audio")
    objects=[]
    for item in raw.split(b"\0"):
        if not item: continue
        meta,path=item.split(b"\t",1)
        mode,kind,oid=meta.decode().split()
        repo_path=path.decode("utf8")
        if repo_path.startswith("audio/"): rel=repo_path[len("audio/"):]
        elif repo_path.startswith(prefix): rel=repo_path[len(prefix):]
        else: raise ValueError("Unexpected Git path")
        if not rel.lower().endswith(".txt"): continue
        m=PATTERN.fullmatch(rel)
        if not m or kind!="blob" or mode!="100644":
            raise ValueError("Unexpected transcript path: "+rel)
        grade,section,number,track=m.groups()
        grade,track=int(grade),int(track)
        number=int(number) if number else None
        section=section.lower()
        if not 1<=grade<=12 or track<0 or (section!="starter" and not number):
            raise ValueError("Invalid transcript scope: "+rel)
        objects.append((oid,rel,grade,section,number,track))
    if len(objects)!=1419: raise ValueError(f"Expected 1419 TXT entries, got {len(objects)}")
    payload=git("cat-file","--batch",input=("\n".join(x[0] for x in objects)+"\n").encode())
    pos=0
    rows=[]
    DEST.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix="audio-transcripts-",dir=DEST.parent))
    try:
        ids=set()
        for oid,rel,grade,section,number,track in objects:
            end=payload.index(b"\n",pos)
            fields=payload[pos:end].decode().split()
            if len(fields)!=3 or fields[0]!=oid or fields[1]!="blob":
                raise ValueError(f"Missing/invalid local Git object: {oid}")
            length=int(fields[2]); pos=end+1
            content=payload[pos:pos+length]; pos+=length+1
            if hashlib.sha1(f"blob {length}\0".encode()+content).hexdigest()!=oid:
                raise ValueError("Git object integrity failure: "+oid)
            if not content.decode("utf-8-sig").strip(): raise ValueError("Empty transcript: "+rel)
            ident=f"gs-{grade:02d}-{section}-{number or 0}-track-{track}"
            if ident in ids: raise ValueError("Duplicate scope: "+ident)
            ids.add(ident)
            target=tmp/"files"/Path(rel)
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(content)
            rows.append({"id":ident,"grade":grade,"section_kind":section,
                         "section_number":number,"track_number":track,"filename":target.name,
                         "relative_path":rel,"sha256":hashlib.sha256(content).hexdigest(),
                         "git_blob_sha1":oid,"source_commit":COMMIT,"audio_file":None})
        rows.sort(key=lambda r:(r["grade"],r["section_kind"],r["section_number"] or 0,r["track_number"]))
        (tmp/"manifest.json").write_text(json.dumps({"source_commit":COMMIT,"tracks":rows},ensure_ascii=False,indent=2),encoding="utf8")
        if DEST.exists():
            if (DEST/"manifest.json").read_bytes()!=(tmp/"manifest.json").read_bytes():
                raise FileExistsError("Existing transcript manifest differs; preserved")
            for row in rows:
                if hashlib.sha256((DEST/"files"/row["relative_path"]).read_bytes()).hexdigest()!=row["sha256"]:
                    raise ValueError("Existing transcript differs: "+row["relative_path"])
        else:
            tmp.rename(DEST)
        print(json.dumps({"count":len(rows),"bytes":sum((DEST/"files"/r["relative_path"]).stat().st_size for r in rows),"grades":sorted({r["grade"] for r in rows}),"reviews":sum(r["section_kind"]=="review" for r in rows),"destination":str(DEST)},ensure_ascii=False))
    finally:
        if tmp.exists(): shutil.rmtree(tmp)
if __name__=="__main__":
    restore()
