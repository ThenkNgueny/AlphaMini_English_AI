"""Conservative, independently corroborated display whitespace only.

These records are machine suggestions, NOT direct model/human visual approval.
No changes to source facts, non-whitespace characters, or RDF.
"""
import hashlib,json,re
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/'data/reviewed/coursework_machine_spacing_v1.json'
EVIDENCE=ROOT/'data/reports/ocr_independent_v1'
def boundary(s):
    pos=0;out=set()
    for c in s:
        if c.isspace():out.add(pos)
        else:pos+=1
    return out
def signature(s):return re.sub(r'\s+','',s)
@lru_cache(maxsize=2)
def read(stamp):return json.loads(PATH.read_text(encoding='utf8'))['sources']
@lru_cache(maxsize=256)
def verify(path,stamp,size,sha):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()==sha
def machine_spacing(row):
    if not PATH.is_file():return {}
    sha=str(row.get('graph','')).rsplit(':',1)[-1]
    if not re.fullmatch(r'[0-9a-f]{64}',sha):return {}
    data=read(PATH.stat().st_mtime_ns).get(sha,{})
    by_text=defaultdict(set)
    for b in [*row.get('instruction_blocks',[]),*row.get('content_blocks',[]),*row.get('activity_blocks',[])]:
        old=b.get('text','');bid=b.get('block','');new=old
        item=data.get(bid,{})
        match=re.fullmatch(r'd'+sha[:24]+r'-p(\d+)-b\d+',bid)
        if match and item.get('original')==old and item.get('page')==int(match.group(1)) and item.get('status') in {'INDEPENDENT_OCR_AND_CORPUS_CORROBORATED_SPACING','INDEPENDENT_OCR_EXACT_WHITESPACE_ONLY'}:
            proposed=item.get('proposal','')
            fname=item.get('second_ocr_file','')
            if proposed and signature(old)==signature(proposed) and boundary(old)<boundary(proposed) and re.fullmatch(r'g\d{2}v\d-p\d{4}\.json',fname):
                path=EVIDENCE/fname
                try:
                    stat=path.stat()
                    if verify(str(path),stat.st_mtime_ns,stat.st_size,item['second_ocr_sha256']):new=proposed
                except (OSError,KeyError):pass
        by_text[old].add(new)
    return {old:next(iter(v)) for old,v in by_text.items() if len(v)==1 and next(iter(v))!=old}
