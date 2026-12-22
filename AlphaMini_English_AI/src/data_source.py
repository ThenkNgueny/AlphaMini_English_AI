"""Single runtime data-source contract for AlphaMini.
Ingestion/audits retain immutable data/datasets as evidence.
All production readers resolve the same active learning revision.
Explicit isolated roots remain supported for fixtures and staging.
"""
from __future__ import annotations
from pathlib import Path
import json,re
from functools import lru_cache
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/unified'
STATUS='ACTIVE_UNIFIED_LEARNING_DATA'
@lru_cache(maxsize=4)
def _manifest(path,mtime,size):
    return json.loads(Path(path).read_text(encoding='utf8'))
def active_root():
    p=BASE/'active.json'
    if not p.is_file():return None
    st=p.stat();d=_manifest(str(p),st.st_mtime_ns,st.st_size)
    if d.get('status')!=STATUS:raise ValueError('Invalid active data status')
    root=(ROOT/d['root']).resolve()
    if not root.is_relative_to((BASE/'revisions').resolve()) or not (root/'manifest.json').is_file():raise ValueError('Invalid active data path')
    m=root/'manifest.json';st=m.stat();manifest=_manifest(str(m),st.st_mtime_ns,st.st_size)
    if manifest.get('revision')!=d['revision'] or manifest.get('status')!=STATUS:raise ValueError('Active manifest mismatch')
    if not (root/'datasets').is_dir() or not (root/'rag').is_dir():raise ValueError('Incomplete active data')
    return root
def datasets_root(project_root=None):
    base=Path(project_root).resolve() if project_root is not None else ROOT
    if base!=ROOT:return base/'data/datasets'
    root=active_root()
    return root/'datasets' if root else ROOT/'data/datasets'
def dataset_path(dataset_id,*,project_root=None):
    if not re.fullmatch(r'ds-[0-9a-f]{16}',str(dataset_id)):raise ValueError('Invalid Dataset ID')
    return datasets_root(project_root)/dataset_id/'dataset.json'
def source_dataset_path(sha,*,project_root=None):
    if not re.fullmatch(r'[0-9a-f]{64}',str(sha)):raise ValueError('Invalid source SHA')
    return dataset_path('ds-'+sha[:16],project_root=project_root)
def rag_root_for(dataset_root=None):
    root=active_root()
    if root and (dataset_root is None or Path(dataset_root).resolve()==(root/'datasets').resolve()):
        return root/'rag'
    return ROOT/'data/rag/kb'
