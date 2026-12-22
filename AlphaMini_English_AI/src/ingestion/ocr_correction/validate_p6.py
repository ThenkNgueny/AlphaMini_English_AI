"""P6 validation of the complete isolated OCR revision: 16 RAG indexes,
all 16 v3 source graphs and lexical graph. No production writes.
"""
from __future__ import annotations
import argparse,json,shutil,socket,subprocess,time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener,ProxyHandler
from rdflib import Graph,Literal
from rdflib.namespace import XSD
from rdflib.compare import isomorphic
from .pipeline import ROOT,OUT,load,digest,atomic,key
def revision(run):
    run=Path(run).resolve()
    if not run.is_relative_to((OUT/'sync_runs').resolve()):raise ValueError('Not an isolated revision')
    m=load(run/'manifest.json')
    if m['production_changed'] or m['status']!='ISOLATED_SYNC_VALIDATED_NOT_PRODUCTION':raise ValueError('Invalid revision')
    for f in m['files']:
        if digest(ROOT/f['source'])!=f['source_sha256'] or digest(ROOT/f['staged'])!=f['staged_sha256']:raise ValueError('Stale revision file')
    return run,m
def all_rag(run):
    from src.rag.kb_adapter import KBDataReader
    from src.rag.kb_service import KBBackedRagService
    from src.rag.e5_embedder import configured_embedder
    reg=load(ROOT/'data/collections/official_sources.json')['sources']
    if len(reg)!=16:raise ValueError('Unexpected corpus')
    reader=KBDataReader(datasets_root=run/'data/datasets',profiles_root=ROOT/'data/working/unit_profiles_v1')
    svc=KBBackedRagService(reader=reader,rag_root=run/'rag',embedder=configured_embedder('e5'))
    result=[]
    for s in sorted(reg,key=lambda x:(x['grade'],x['volume'])):
        source=reader.registered_source(s['grade'],s['volume'])
        if source.source_sha256!=s['source_sha256'] or not Path(source.dataset_path).resolve().is_relative_to(run):raise ValueError('RAG source outside staging')
        target=svc._index_dir(source,None)
        if not target.exists():
            seed=ROOT/'data/rag/kb'/source.dataset_id/'e5/all-units'
            if seed.exists():shutil.copytree(seed,target)
        ix=svc.sync_from_kb(s['grade'],s['volume'])
        m=load(ix.index_dir/'manifest.json')
        if m['dataset_json_digest']!=digest(source.dataset_path):raise ValueError('Stale RAG index')
        for name,field in [('chunks.jsonl','chunks_file_digest'),('vectors.jsonl','vectors_file_digest'),('hybrid.sqlite','hybrid_file_digest')]:
            if digest(ix.index_dir/name)!=m[field]:raise ValueError('RAG checksum mismatch')
        chunks=svc._read_jsonl(ix.index_dir/'chunks.jsonl');vectors=svc._read_jsonl(ix.index_dir/'vectors.jsonl')
        if len(chunks)!=len(vectors) or len(chunks)!=ix.chunks or not chunks:raise ValueError('RAG cardinality mismatch')
        by={v['id']:v for v in vectors}
        if len(by)!=len(vectors) or any(by.get(c['chunk_id'],{}).get('text')!=c['text'] for c in chunks):raise ValueError('Chunk/vector text mismatch')
        sample=next(c for c in chunks if len(c['text'])>=15)
        hits=svc.search(sample['text'][:160],grade=s['grade'],volume=s['volume'],top_k=5)
        if not hits:raise ValueError('Empty live RAG search')
        item=dict(grade=s['grade'],volume=s['volume'],chunks=ix.chunks,new_vectors=ix.embedded,reused_vectors=ix.reused,live_hits=len(hits),status='PASS',dataset_digest=m['dataset_json_digest'])
        result.append(item);print('P6 RAG',item,flush=True)
        atomic(run/'p6_rag_validation.json',dict(status='RUNNING',indexes=result,production_changed=False))
    report=dict(status='PASS_ALL_16_RAG_INDEXES',indexes=result,chunks=sum(r['chunks'] for r in result),production_changed=False)
    atomic(run/'p6_rag_validation.json',report);return report
def canonical_graph(g):
    n=Graph()
    for s,p,o in g:
        if isinstance(o,Literal) and o.datatype==XSD.string and not o.language:o=Literal(str(o))
        n.add((s,p,o))
    return n
def fuseki_all(run,m,java,jar):
    from src.kb.fuseki_client import FusekiClient
    from src.kb.staging_guard import require_isolated_staging
    from src.kb.sync_state import KB_BUILD_VERSION
    sem=load(run/'semantic_stage.json')
    if sem['status']!='FULL_V3_SOURCE_AND_LEXICAL_STAGE_VALIDATED' or sem['source_count']!=16 or sem['production_changed']:raise ValueError('P5 incomplete')
    graphs=[]
    for r in sem['sources']:
        p=run/'rdf/v3/sources'/r['sha']/'source.ttl'
        state=load(p.parent/'state.json')
        if not state['shacl_conforms'] or state['rdf_sha256']!=digest(p) or r['rdf_sha256']!=digest(p):raise ValueError('Invalid source graph evidence')
        if state['dataset_sha256']!=digest(run/'data/datasets'/r['dataset_id']/'dataset.json'):raise ValueError('Stale source graph')
        graphs.append((state['graph_uri'],p,r['triples']))
    lex=sem['lexical'];p=run/'rdf/v3/semantic/lexical_forms.ttl'
    if not lex['shacl_conforms'] or digest(p)!=lex['rdf_sha256']:raise ValueError('Invalid lexical evidence')
    graphs.append((lex['graph_uri'],p,lex['rdf_triples']))
    graphs.append(('urn:alphamini:ocr:correction-delta',run/'ocr_correction_delta.ttl',m['fuseki']['triples']))
    port=3131
    with socket.socket() as sock:sock.bind(('127.0.0.1',port))
    endpoint=f'http://127.0.0.1:{port}';dataset='AlphaminiTestOCRFull'
    prefix='urn:alphamini:test:staging:ocr-full:'+m['run_id']+':'
    http=build_opener(ProxyHandler({}))
    reports=[]
    with (run/'p6_fuseki.log').open('wb') as log:
        proc=subprocess.Popen([str(java),'-Xmx4G','-jar',str(jar),'--mem','--localhost','--update','--port',str(port),'/'+dataset],cwd=str(run),stdout=log,stderr=subprocess.STDOUT)
        try:
            c=FusekiClient(endpoint=endpoint,dataset=dataset,timeout=180,max_attempts=1)
            for _ in range(60):
                if proc.poll() is not None:raise RuntimeError('Isolated Fuseki exited')
                try:
                    inv=c.query('SELECT DISTINCT ?g WHERE { GRAPH ?g {?s ?p ?o} }')['results']['bindings'];break
                except Exception:time.sleep(1)
            else:raise RuntimeError('Fuseki startup timeout')
            require_isolated_staging(endpoint=endpoint,dataset=dataset,production_endpoint='http://localhost:3030',production_dataset='AlphaminiEnglishAi',graph_uri=prefix+'preflight',existing_graphs=[x['g']['value'] for x in inv],kb_version=KB_BUILD_VERSION+':'+m['run_id'][:16],rollback_ready=True,shacl_conforms=True,semantic_validated=True)
            for original,p,count in graphs:
                uri=prefix+key(original)[:24]
                expected=Graph().parse(p,format='turtle')
                if len(expected)!=count:raise ValueError('Source triple count mismatch')
                c.upload_turtle(p.read_text(encoding='utf8'),graph=uri)
                req=Request(c.data_url+'?'+urlencode({'graph':uri}),headers={'Accept':'text/turtle'})
                with http.open(req,timeout=180) as f:actual=Graph().parse(data=f.read().decode('utf8'),format='turtle')
                if len(actual)!=len(expected) or not isomorphic(canonical_graph(actual),canonical_graph(expected)):raise ValueError('Full RDF readback mismatch '+original)
                item=dict(source_graph=original,staged_graph=uri,triples=count,rdf_sha256=digest(p),status='PASS_EXACT_READBACK')
                reports.append(item);print('P6 FUSEKI',original,count,flush=True)
                atomic(run/'p6_fuseki_validation.json',dict(status='RUNNING',graphs=reports,production_changed=False))
            final={x['g']['value'] for x in c.query('SELECT DISTINCT ?g WHERE { GRAPH ?g {?s ?p ?o} }')['results']['bindings']}
            if final!={r['staged_graph'] for r in reports}:raise ValueError('Unexpected graph inventory')
        finally:
            proc.terminate()
            try:proc.wait(timeout=15)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
    result=dict(status='PASS_FULL_SOURCE_LEXICAL_AND_DELTA_READBACK',graphs=reports,triples=sum(r['triples'] for r in reports),production_changed=False,limitations='Disposable isolated server; graph URI aliases are mapped in this report. Other production semantic graphs are not included.')
    atomic(run/'p6_fuseki_validation.json',result);return result
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',type=Path);ap.add_argument('--rag-only',action='store_true')
    ap.add_argument('--java',type=Path,default=Path('C:/Program Files/Java/jdk-21/bin/java.exe'))
    ap.add_argument('--jar',type=Path,default=Path('D:/DuAn/apache-jena-fuseki-6.1.0/fuseki-server.jar'))
    a=ap.parse_args();run,m=revision(a.run or ROOT/load(OUT/'latest_sync.json')['run'])
    rag=all_rag(run)
    if a.rag_only:return
    fuseki=fuseki_all(run,m,a.java,a.jar)
    atomic(run/'p6_complete.json',dict(status='P6_ISOLATED_SYNC_VALIDATED',rag_indexes=len(rag['indexes']),rag_chunks=rag['chunks'],fuseki_graphs=len(fuseki['graphs']),fuseki_triples=fuseki['triples'],production_changed=False))
if __name__=='__main__':main()
