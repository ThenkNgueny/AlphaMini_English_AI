"""Read-only display transcription from reviewed source-image evidence.

Never write OCR, RDF, Canonical or Gold. Unlike spacing-only review, this
overlay can restore visually confirmed missing letters, punctuation and blanks.
Every replacement requires the same source SHA, page, block and raw text.
"""
import json,re,hashlib
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/'data/reviewed/coursework_visual_v1.json'
@lru_cache(maxsize=2)
def _load(stamp):
    return json.loads(PATH.read_text(encoding='utf8'))['sources']
@lru_cache(maxsize=64)
def _evidence(path,stamp,size,digest):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest
def visual_corrections(row):
    if not PATH.is_file():return {}
    sha=str(row.get('graph','')).rsplit(':',1)[-1]
    if not re.fullmatch(r'[0-9a-f]{64}',sha):return {}
    pages=_load(PATH.stat().st_mtime_ns).get(sha,{})
    by_text=defaultdict(set)
    for b in [*row.get('instruction_blocks',[]),*row.get('content_blocks',[]),*row.get('activity_blocks',[])]:
        bid=b.get('block',''); old=b.get('text','')
        replacement=old
        m=re.fullmatch(r'd'+sha[:24]+r'-p(\d+)-b\d+',bid)
        if m:
            page=pages.get(str(int(m.group(1))),{})
            entry=page.get('blocks',{}).get(bid,{})
            if entry.get('original')==old and isinstance(entry.get('replacement'),str) and entry.get('replacement') and page.get('status')=='MODEL_VISUAL_TRANSCRIPTION_NOT_HUMAN_APPROVED':
                path=(ROOT/page.get('evidence_path','')).resolve()
                try:
                    if path.is_relative_to(ROOT/'data/reports/ocr_full_visual_v1') and path.is_file():
                        stat=path.stat()
                        if _evidence(str(path),stat.st_mtime_ns,stat.st_size,page.get('evidence_sha256')):
                            replacement=entry['replacement']
                except OSError:pass
        by_text[old].add(replacement)
    return {old:next(iter(values)) for old,values in by_text.items() if len(values)==1 and next(iter(values))!=old}
