"""Verify one published learning revision and optionally archive superseded revisions.
No source assertions or independent Gold approvals are modified.
"""
from __future__ import annotations
import argparse,json,hashlib,shutil,uuid
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from urllib.request import Request,urlopen
from rdflib import Graph
from rdflib.compare import isomorphic
from src.data_source import active_root
from src.kb.fuseki_client import FusekiClient
from src.rag.kb_adapter import KBDataReader
from src.rag.kb_service import KBBackedRagService
from .pipeline import ROOT,OUT,load,digest,atomic
from .unify_learning_data import NS,URI
from .validate_p6 import canonical_graph
def verify():
    root=active_root();m=load(root/'manifest.json');assert m['shacl_conforms']
    assert len(m['files'])==len(m['canonical_files'])==len(m['rag'])==16
    assert KBDataReader().datasets_root==root/'datasets' and KBBackedRagService().rag_root==root/'rag'
    total=0;annotated={};chunks=0;marked=set()
    cf={r['sha']:r for r in m['canonical_files']}
    for f in m['files']:
        sha=f['sha'];p=ROOT/f['path'];assert digest(p)==f['sha256']
        assert digest(ROOT/'data/datasets'/f['dataset_id']/'dataset.json')==f['original_sha256']
        d=load(p);orig=load(ROOT/'data/datasets'/f['dataset_id']/'dataset.json')
        raw={(pg['page_number'],b['block_id']):b for pg in orig['pages'] for b in pg['blocks']}
        expected={}
        for pg in d['pages']:
            for b in pg['blocks']:
                total+=1;k=(pg['page_number'],b['block_id'])
                assert {k:v for k,v in b.items() if k not in ('learning_text','learning_text_provenance')}==raw[k]
                if 'learning_text' in b:
                    expected[b['block_id']]=b['learning_text']
                    annotated[(sha,b['block_id'])]=b['learning_text']
        cp=ROOT/cf[sha]['path'];assert digest(cp)==cf[sha]['sha256']
        assert digest(ROOT/'data/canonical'/('s-'+sha[:32])/'canonical.json')==cf[sha]['source_sha256']
        canonical=load(cp)
        for bs in ([b for pg in canonical['pages'] for b in pg['blocks']],canonical['blocks']):
            assert {b['block_id']:b['learning_text'] for b in bs if 'learning_text' in b}==expected
        idx=root/'rag'/f['dataset_id']/'e5/all-units';im=load(idx/'manifest.json')
        assert im['dataset_json_digest']==digest(p)
        for name,field in [('chunks.jsonl','chunks_file_digest'),('vectors.jsonl','vectors_file_digest'),('hybrid.sqlite','hybrid_file_digest')]:
            assert digest(idx/name)==im[field]
        cs=[json.loads(l) for l in (idx/'chunks.jsonl').open(encoding='utf8')];chunks+=len(cs)
        for row in cs:
            if row['text'].startswith(('[AI reconstruction unverified]','[OCR correction corroborated, not human verified]')):
                for bid in row['source_block_ids']:marked.add((sha,bid))
    assert total==m['blocks']==89088 and len(annotated)==m['changed']
    assert marked==set(annotated), 'Missing learning annotations in RAG: '+str(len(set(annotated)-marked))
    c=FusekiClient(timeout=60)
    from urllib.parse import urlencode
    with urlopen(Request(c.data_url+'?'+urlencode({'graph':URI}),headers={'Accept':'text/turtle'}),timeout=60) as f:
        live=Graph().parse(data=f.read().decode('utf8'),format='turtle')
    ttl=root/'learning_text.ttl';assert digest(ttl)==m['graph_sha256']
    expected=Graph().parse(ttl,format='turtle')
    assert len(live)==m['triples'] and isomorphic(canonical_graph(live),canonical_graph(expected))
    # Exercise actual API; keep provenance label in the answer.
    q='lấy tất cả bài tập trang PDF 14 lớp 7 tập 1'
    body=dict(question=q,session_id='unified-verify-'+uuid.uuid4().hex,grade_scope=7,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
    try:
        with urlopen(Request('http://127.0.0.1:8000/api/chat',data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'}),timeout=40) as f:d=json.load(f)
        answer=d.get('answer_text','')
        chat=dict(status='PASS' if not d.get('error') and 'Fill in each blank with the correct form of the verb in brackets.' in answer else 'FAIL',ai_label='Phục hồi văn bản bằng AI' in answer)
    except Exception as exc:chat=dict(status='UNAVAILABLE',error=str(exc)[:200])
    report=dict(status='PASS_DATA_INTEGRITY',revision=root.name,books=16,blocks=total,corrections=len(annotated),canonical_books=16,rag_indexes=16,rag_chunks=chunks,learning_blocks_in_rag=len(marked),learning_blocks_outside_rag=len(annotated)-len(marked),fuseki_triples=len(live),chat=chat,originals_unchanged=True,independent_gold=False)
    atomic(root/'unified_query_check.json',report)
    return root,report
def archive(root):
    folder=ROOT/'data/backups/text_completion_20261201/revisions';folder.mkdir(parents=True,exist_ok=True)
    results=[]
    for p in sorted((ROOT/'data/unified/revisions').iterdir()):
        if p==root or not p.is_dir():continue
        if not (p/'manifest.json').exists():continue
        m=load(p/'manifest.json')
        if m.get('status')!='ACTIVE_UNIFIED_LEARNING_DATA' or m['revision'][:20]!=p.name:continue
        files=sorted(f for f in p.rglob('*') if f.is_file());hashes={f.relative_to(p).as_posix():digest(f) for f in files}
        size=sum(f.stat().st_size for f in files);z=folder/(p.name+'.zip')
        if z.exists():raise ValueError('Archive already exists '+str(z))
        t=z.with_suffix('.tmp')
        with ZipFile(t,'w',ZIP_DEFLATED,compresslevel=3) as out:
            for f in files:out.write(f,f.relative_to(p).as_posix())
            out.writestr('archive-checksums.json',json.dumps(hashes))
        with ZipFile(t) as inp:
            assert inp.testzip() is None
            assert all(hashlib.sha256(inp.read(n)).hexdigest()==h for n,h in hashes.items())
        assert active_root()==root and all(digest(p/n)==h for n,h in hashes.items())
        t.replace(z);shutil.rmtree(p)
        results.append(dict(revision=p.name,archive=str(z.relative_to(ROOT)),reclaimed_bytes=size-z.stat().st_size))
    return results
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--archive',action='store_true');a=ap.parse_args()
    root,r=verify()
    if a.archive and r['chat']['status']=='PASS':r['archived']=archive(root)
    atomic(OUT/'unified_verification.json',r);print(json.dumps(r,ensure_ascii=False),flush=True)
    return 0 if r['chat']['status']=='PASS' else 3
if __name__=='__main__':raise SystemExit(main())
