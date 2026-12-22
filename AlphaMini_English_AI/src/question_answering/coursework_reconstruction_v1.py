"""Attach explicitly labeled AI-derived text to source-grounded coursework.
Never treat a hypothesis as a verified quotation or answer key.
"""
import json,re,hashlib
from pathlib import Path
from functools import lru_cache
ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/'data/working/ocr_llm_correction_v1/text_reconstruction/candidates.json'
@lru_cache(maxsize=2)
def _read(stamp):
    d=json.loads(PATH.read_text(encoding='utf8'))
    if d.get('kind')!='AI_DERIVED_LEARNING_DATA_NOT_SOURCE_TRANSCRIPTION':return {}
    return d['sources']
@lru_cache(maxsize=16)
def _unified_records(path,stamp,sha):
    doc=json.loads(Path(path).read_text(encoding='utf8'))
    if doc.get('source_sha256')!=sha:return {}
    return {b['block_id']:dict(b['learning_text_provenance'],source_sha256=sha,block=b['block_id'],page=int(p['page_number'])) for p in doc['pages'] for b in p['blocks'] if b.get('learning_text_provenance')}
def unified_corrections(row):
    from src.data_source import active_root, source_dataset_path
    root=active_root()
    if not root:return None
    sha=str(row.get('graph','')).rsplit(':',1)[-1]
    out={'machine':{},'visual':{},'legacy':{}}
    if not re.fullmatch(r'[0-9a-f]{64}',sha):return out
    path=source_dataset_path(sha)
    if not path.is_file():return out
    records=_unified_records(str(path),path.stat().st_mtime_ns,sha)
    status={'MACHINE_CORROBORATED_NOT_HUMAN_GOLD':'machine','MODEL_VISUAL_TRANSCRIPTION_NOT_HUMAN_GOLD':'visual','LEGACY_WHITESPACE_SOURCE_BOUND':'legacy'}
    for b in [*row.get('instruction_blocks',[]),*row.get('content_blocks',[]),*row.get('activity_blocks',[])]:
        bid=b.get('block','');text=b.get('text','');r=records.get(bid,{})
        k=status.get(r.get('status'))
        if k and r.get('original')==text and r.get('human_gold') is False and r.get('source_verified') is False:
            out[k][text]=r['proposal']
    return out
def suggestions(row):
    sha=str(row.get('graph','')).rsplit(':',1)[-1]
    if not re.fullmatch(r'[0-9a-f]{64}',sha):return []
    from src.data_source import active_root, source_dataset_path
    root=active_root()
    if root:
        path=source_dataset_path(sha)
        if not path.is_file():return []
        records=_unified_records(str(path),path.stat().st_mtime_ns,sha)
    else:
        if not PATH.is_file():return []
        records=_read(PATH.stat().st_mtime_ns).get(sha,{})
    seen=set();out=[]
    for b in [*row.get('instruction_blocks',[]),*row.get('content_blocks',[]),*row.get('activity_blocks',[])]:
        bid=b.get('block','');a=b.get('text','');r=records.get(bid,{})
        m=re.fullmatch(r'd'+sha[:24]+r'-p(\d+)-b\d+',bid)
        if not m or bid in seen or r.get('original')!=a or r.get('page')!=int(m.group(1)) or r.get('source_sha256')!=sha or r.get('block')!=bid:continue
        if r.get('source_verified') is not False or r.get('human_gold') is not False or r.get('status')!='AI_RECONSTRUCTION_UNVERIFIED':continue
        from src.ingestion.ocr_correction.text_reconstruction import validate
        if not validate(a,r.get('proposal')):continue
        seen.add(bid);out.append(dict(block=bid,page=r['page'],original=a,proposal=r['proposal']))
    return out
def _literal(s):
    return re.sub(r'([\\`*_\[\]<>|~])',r'\\\1',s)
def render_suggestions(row):
    items=suggestions(row)
    if not items:return []
    lines=['','**Phục hồi văn bản bằng AI (chưa xác minh với sách gốc)**','']
    for r in items[:12]:
        lines.append('- '+_literal(r['original'])+' → '+_literal(r['proposal']))
    if len(items)>12:lines.append('*Còn '+str(len(items)-12)+' đề xuất trong dữ liệu bổ sung.*')
    lines.append('*Chỉ dùng như gợi ý học tập; không phải trích dẫn nguyên văn hoặc đáp án chính thức.*')
    return lines
