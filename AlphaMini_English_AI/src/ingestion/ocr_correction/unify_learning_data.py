"""Unify text corrections and hypotheses into each existing source-block identity.
One active learning dataset per PDF. Immutable input files remain for OCR audit.
Publish only provenance-qualified learning annotations, not source assertions.
"""
from __future__ import annotations
import argparse,json,os,shutil
from collections import defaultdict,Counter
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,Request
from urllib.parse import urlencode
from rdflib import Graph,Namespace,Literal,URIRef,RDF
from rdflib.compare import isomorphic
from rdflib.namespace import XSD
from .pipeline import ROOT,OUT,REPORT,GALLERY,load,digest,atomic,key,inventory
from .stage_sync import collect
from .text_reconstruction import TARGET,validate
NS=Namespace('https://alphamini.edu.vn/ocr-correction/v1#')
URI='urn:alphamini:kb-v3:learning-text'
ACTIVE=ROOT/'data/unified'
POINTER=ACTIVE/'active.json'
def previously_published_exact(sha,bid,record):
    """Preserve exactly published AI annotation if historical hint ranking changed.
    New or modified proposals are never exempt from source validation.
    """
    from src.data_source import active_root
    active=active_root()
    if active is None:return False
    manifest=load(active/'manifest.json')
    match=next((f for f in manifest['files'] if f['sha']==sha),None)
    if match is None:return False
    dataset=load(ROOT/match['path'])
    blocks=[b for pg in dataset['pages'] for b in pg['blocks'] if b['block_id']==bid]
    if len(blocks)!=1:return False
    b=blocks[0];pro=b.get('learning_text_provenance',{})
    if b.get('learning_text')!=record['proposal'] or b.get('normalized_text')!=record['original']:
        return False
    for name in ('status','original','proposal','source_verified','human_gold',
                 'inference_protocol','kb_context','model','model_digest','prompt_version'):
        if pro.get(name)!=record.get(name):return False
    return pro['source_verified'] is False and pro['human_gold'] is False

def prepare():
    rows,_=inventory()
    by={(r['source_sha256'],r['block']):r for r in rows}
    machine=load(ROOT/'data/reviewed/coursework_machine_spacing_v1.json')
    visual=load(ROOT/'data/reviewed/coursework_visual_v1.json')
    confirmed,rejected=collect(rows,machine,visual)
    if rejected:raise ValueError('Correction evidence rejected: '+str(rejected[:3]))
    selected={(r['source_sha256'],r['block']):dict(r,proposal=r['replacement'],source_verified=False) for r in confirmed}
    # Import historical exact block-bound whitespace corrections as well.
    from .pipeline import sig
    legacy_path=ROOT/'data/reviewed/coursework_spacing_v1.json'
    legacy=load(legacy_path)['sources'] if legacy_path.is_file() else {}
    for sha,pages in legacy.items():
        for page,entries in pages.items():
            for bid,pair in entries.items():
                r=by.get((sha,bid),{})
                if len(pair)!=2 or r.get('page')!=int(page) or r.get('original')!=pair[0] or sig(pair[0])!=sig(pair[1]) or not pair[1].strip():raise ValueError('Invalid legacy spacing '+bid)
                selected.setdefault((sha,bid),dict(source_sha256=sha,block=bid,page=int(page),original=pair[0],proposal=pair[1],status='LEGACY_WHITESPACE_SOURCE_BOUND',source_verified=False,human_gold=False,evidence_sha=digest(legacy_path)))
    derived=load(TARGET) if TARGET.exists() else {'sources':{}}
    hybrid=None
    for sha,entries in derived['sources'].items():
        for bid,r in entries.items():
            old=by.get((sha,bid),{})
            if old.get('original')!=r['original'] or old.get('page')!=r['page'] or r['source_sha256']!=sha or r['block']!=bid or r['status']!='AI_RECONSTRUCTION_UNVERIFIED' or r['source_verified'] is not False or r['human_gold'] is not False or not validate(r['original'],r['proposal']):raise ValueError('Invalid reconstruction '+bid)
            if r.get('inference_protocol')=='hybrid_rules_v1':
                from .hybrid_context import HybridContext
                if hybrid is None:hybrid=HybridContext()
                # Rebind every stored rule result to the frozen OCR evidence.
                actual=hybrid.comp.get((sha,bid))
                if not actual or actual['original']!=r['original'] or actual['second'][:240]!=r['second'] or actual['status']!=r['comparison_status'] or actual['content_type']!=r['content_type']:raise ValueError('Hybrid source mismatch '+bid)
                result=hybrid.route(r)
                if not result or any(result[k]!=r.get(k) for k in ('proposal','method','evidence','evidence_sha')):raise ValueError('Hybrid evidence mismatch '+bid)
            if r.get('inference_protocol')=='hybrid_llm_kb_v1':
                from .hybrid_context import HybridContext
                if hybrid is None:hybrid=HybridContext()
                actual=hybrid.comp.get((sha,bid))
                if not actual or actual['original']!=r['original'] or actual['second'][:240]!=r['second'] or actual['status']!=r['comparison_status'] or actual['content_type']!=r['content_type']:raise ValueError('Hybrid LLM source mismatch '+bid)
                if not hybrid.assess(r,r['proposal']):raise ValueError('Hybrid LLM content validation failed '+bid)
                if hybrid.hints(r)!=r.get('kb_context') and not previously_published_exact(sha,bid,r):
                    raise ValueError('Hybrid LLM KB-hint mismatch for NEW proposal '+bid)
            selected.setdefault((sha,bid),r)
    reg=load(ROOT/'data/collections/official_sources.json')['sources']
    manifest=load(GALLERY/'manifest.json')
    hashes={b['source_sha256']:b['dataset_sha256'] for b in manifest['books']}
    revision=key(['unified-learning-v4-primary-tagged-rag', hashes, digest(ROOT/'src/rag/kb_adapter.py'), [selected[k] for k in sorted(selected)]])
    base=ACTIVE/'revisions'/revision[:20]
    from src.data_source import active_root
    if active_root()==base.resolve():
        m=load(base/'manifest.json');ttl=base/'learning_text.ttl'
        if m['revision']!=revision or digest(ttl)!=m['graph_sha256']:raise ValueError('Active revision mismatch')
        return base,m,Graph().parse(ttl,format='turtle')
    base.mkdir(parents=True,exist_ok=True)
    files=[];canonical_files=[];total=0;changed=0;graph=Graph();graph.bind('c',NS);counts=Counter()
    for s in reg:
        sha=s['source_sha256'];did=s['dataset_id'];orig=ROOT/'data/datasets'/did/'dataset.json'
        if digest(orig)!=hashes[sha]:raise ValueError('Source changed')
        d=load(orig)
        for page in d['pages']:
            for b in page['blocks']:
                total+=1;bid=b['block_id'];r=selected.get((sha,bid))
                if r is None:continue
                if b['normalized_text']!=r['original'] or page['page_number']!=r['page']:raise ValueError('Block mismatch')
                # Single record, original source text preserved as evidence.
                b['learning_text']=r['proposal']
                b['learning_text_provenance']={k:r[k] for k in ('status','original','proposal','source_verified','human_gold')}
                for k in ('model','model_digest','prompt_version','evidence_sha','method','evidence','kb_context','inference_protocol'):
                    if k in r:b['learning_text_provenance'][k]=r[k]
                changed+=1;counts[r['status']]+=1
                node=URIRef('urn:alphamini:source:'+sha[:16]+':block:'+bid)
                for p,v in [('learningText',r['proposal']),('learningTextOriginal',r['original']),('learningTextStatus',r['status']),('learningTextSourceSha',sha),('learningTextBlockId',bid)]:
                    graph.add((node,NS[p],Literal(v)))
                graph.add((node,NS.learningTextPage,Literal(r['page'],datatype=XSD.integer)))
                graph.add((node,NS.learningTextVerified,Literal(False)))
                if r.get('model_digest'):graph.add((node,NS.learningTextModelDigest,Literal(r['model_digest'])))
        p=base/'datasets'/did/'dataset.json';atomic(p,d)
        meta=orig.parent/'metadata.json'
        if meta.is_file():shutil.copy2(meta,p.parent/meta.name)
        files.append(dict(dataset_id=did,sha=sha,original_sha256=hashes[sha],sha256=digest(p),path=str(p.relative_to(ROOT))))
        # Canonical projection: same learning annotations, source/raw text unchanged.
        source_c=ROOT/'data/canonical'/('s-'+sha[:32])/'canonical.json'
        c=load(source_c)
        annotated={b['block_id']:b for pg in d['pages'] for b in pg['blocks'] if 'learning_text' in b}
        for blocks in ([b for pg in c['pages'] for b in pg['blocks']],c['blocks']):
            seen=set()
            for b in blocks:
                if b['block_id'] not in annotated:continue
                a=annotated[b['block_id']]
                if b['normalized_text']!=a['normalized_text']:raise ValueError('Canonical anchor mismatch '+b['block_id'])
                b['learning_text']=a['learning_text'];b['learning_text_provenance']=a['learning_text_provenance']
                seen.add(b['block_id'])
            if seen!=set(annotated):raise ValueError('Incomplete Canonical projection')
        cp=base/'canonical'/('s-'+sha[:32])/'canonical.json';atomic(cp,c)
        canonical_files.append(dict(sha=sha,path=str(cp.relative_to(ROOT)),sha256=digest(cp),source_sha256=digest(source_c),annotated=len(annotated)))
    if total!=manifest['blocks'] or changed!=len(selected):raise ValueError('Incomplete merge')
    # Closed predicates: no rdf:type/label/identity assertions from guesses.
    allowed={NS[x] for x in ('learningText','learningTextOriginal','learningTextStatus','learningTextSourceSha','learningTextBlockId','learningTextPage','learningTextVerified','learningTextModelDigest')}
    if not graph or any(p not in allowed or not isinstance(o,Literal) for _,p,o in graph):raise ValueError('Invalid annotation graph')
    # Check required fields and one record per existing SourceBlock.
    from pyshacl import validate as shacl_validate
    shape=Graph().parse(data='''@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix c: <https://alphamini.edu.vn/ocr-correction/v1#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
c:LearningAnnotationShape a sh:NodeShape ; sh:targetSubjectsOf c:learningText ;
 sh:property [ sh:path c:learningText ; sh:minCount 1 ; sh:maxCount 1 ; sh:minLength 1 ] ;
 sh:property [ sh:path c:learningTextOriginal ; sh:minCount 1 ; sh:maxCount 1 ] ;
 sh:property [ sh:path c:learningTextStatus ; sh:minCount 1 ; sh:maxCount 1 ] ;
 sh:property [ sh:path c:learningTextSourceSha ; sh:minCount 1 ; sh:maxCount 1 ; sh:pattern "^[0-9a-f]{64}$" ] ;
 sh:property [ sh:path c:learningTextBlockId ; sh:minCount 1 ; sh:maxCount 1 ] ;
 sh:property [ sh:path c:learningTextPage ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 1 ] ;
 sh:property [ sh:path c:learningTextVerified ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue false ] .
''',format='turtle')
    ok,_,detail=shacl_validate(graph,shacl_graph=shape)
    if not ok:raise ValueError('Learning annotation SHACL failure '+str(detail)[:500])
    shape.serialize(destination=str(base/'learning_text_shapes.ttl'),format='turtle')
    ttl=base/'learning_text.ttl';graph.serialize(destination=str(ttl),format='turtle')
    result=dict(status='PREPARED',revision=revision,root=str(base.relative_to(ROOT)),books=len(files),blocks=total,changed=changed,counts=dict(counts),files=files,canonical_files=canonical_files,triples=len(graph),graph=URI,graph_sha256=digest(ttl),source_graphs_changed=False,shacl_conforms=True)
    atomic(base/'manifest.json',result);print('UNIFIED',total,changed,dict(counts),flush=True)
    return base,result,graph
def sync_rag(base,m):
    from src.rag.kb_adapter import KBDataReader
    from src.rag.kb_service import KBBackedRagService
    from src.rag.e5_embedder import configured_embedder
    svc=KBBackedRagService(reader=KBDataReader(datasets_root=base/'datasets'),rag_root=base/'rag',embedder=configured_embedder('e5'))
    reg=load(ROOT/'data/collections/official_sources.json')['sources'];out=[]
    for s in reg:
        source=svc.reader.registered_source(s['grade'],s['volume'])
        target=svc._index_dir(source,None)
        from .active_learning import active_root
        previous=active_root()
        seed=(previous/'rag' if previous else ROOT/'data/rag/kb')/source.dataset_id/'e5/all-units'
        if seed.is_dir() and not target.exists():shutil.copytree(seed,target)
        im=load(target/'manifest.json') if (target/'manifest.json').is_file() else {}
        unchanged=(previous is not None and (previous/'manifest.json').is_file() and im.get('index_version')==svc.INDEX_VERSION
                   and im.get('dataset_json_digest')==digest(source.dataset_path)
                   and im.get('unit_profiles_digest')==svc._profile_digest(source)
                   and im.get('model_signature')==getattr(svc.embedder,'model_signature',None)
                   and im.get('embedder')==type(svc.embedder).__name__
                   and im.get('source_sha256')==source.source_sha256
                   and all((target/n).is_file() and digest(target/n)==im.get(k) for n,k in [('chunks.jsonl','chunks_file_digest'),('vectors.jsonl','vectors_file_digest'),('hybrid.sqlite','hybrid_file_digest')]))
        if unchanged:
            chunks=svc._read_jsonl(target/'chunks.jsonl')
            # Compare actual regenerated content, not only the dataset checksum.
            _,expected=svc.reader.chunks(s['grade'],s['volume'])
            unchanged=[x for x in chunks]==[json.loads(json.dumps(x.to_dict())) for x in expected]
        if unchanged:
            out.append(dict(grade=s['grade'],volume=s['volume'],chunks=len(chunks),new_vectors=0,reused=len(chunks),marked_ai_chunks=sum('AI reconstruction unverified' in c['text'] for c in chunks),index_reused=True))
        else:
            ix=svc.sync_from_kb(s['grade'],s['volume']);chunks=svc._read_jsonl(ix.index_dir/'chunks.jsonl')
            mark=sum('AI reconstruction unverified' in c['text'] for c in chunks)
            out.append(dict(grade=s['grade'],volume=s['volume'],chunks=ix.chunks,new_vectors=ix.embedded,reused=ix.reused,marked_ai_chunks=mark,index_reused=False))
        print('UNIFIED RAG',out[-1],flush=True)
    return out
def publish(base,m,g):
    from src.kb.fuseki_client import FusekiClient
    from src.kb.publication_guard import require_production_publish_approval
    from .validate_p6 import canonical_graph
    c=FusekiClient(timeout=120);require_production_publish_approval(c)
    before={r['g']['value'] for r in c.query('SELECT DISTINCT ?g WHERE { GRAPH ?g {?s ?p ?o} }')['results']['bindings']}
    # Ensure the original blocks actually exist in the primary source graphs.
    groups=defaultdict(list)
    for s,_,sha in g.triples((None,NS.learningTextSourceSha,None)):groups[str(sha)].append(s)
    for sha,nodes in groups.items():
        for i in range(0,len(nodes),100):
            batch=nodes[i:i+100];values=' '.join(n.n3() for n in batch)
            q='SELECT DISTINCT ?s WHERE { VALUES ?s { '+values+' } GRAPH <urn:alphamini:kb-v3:source:'+sha+'> { ?s a <https://alphamini.edu.vn/ontology#SourceBlock> } }'
            if {r['s']['value'] for r in c.query(q)['results']['bindings']}!={str(n) for n in batch}:raise ValueError('Missing source identity in Fuseki')
    def read():
        with build_opener(ProxyHandler({})).open(Request(c.data_url+'?'+urlencode({'graph':URI}),headers={'Accept':'text/turtle'}),timeout=120) as f:return Graph().parse(data=f.read().decode('utf8'),format='turtle')
    old=read() if URI in before else None
    if old is not None:old.serialize(destination=str(base/'previous_learning_text.ttl'),format='turtle')
    from .rdf_delta import plan
    from rdflib.compare import to_canonical_graph
    # Canonicalize literal serialization before taking the exact set difference.
    old_graph=canonical_graph(old) if old is not None else Graph()
    new_graph=canonical_graph(g)
    delta,delta_stats=plan(old_graph,new_graph)
    atomic(base/'rdf_delta_plan.json',delta_stats)
    try:
        if delta:c.update(delta)
        actual=read()
        if not isomorphic(canonical_graph(actual),canonical_graph(g)):raise ValueError('Annotation readback mismatch')
        after={r['g']['value'] for r in c.query('SELECT DISTINCT ?g WHERE { GRAPH ?g {?s ?p ?o} }')['results']['bindings']}
        if after!=before|{URI}:raise ValueError('Graph inventory changed')
    except Exception:
        if old is not None:c.upload_turtle(old.serialize(format='turtle'),graph=URI)
        else:c.update('DROP SILENT GRAPH <'+URI+'>')
        raise
    return dict(status='PASS_PRIMARY_LEARNING_ANNOTATIONS',triples=len(g),graphs_before=len(before),graphs_after=len(after),source_graphs_changed=False,update_mode='EXACT_SPARQL_DELTA',delta=delta_stats)
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--publish',action='store_true');a=ap.parse_args()
    from src.data_source import active_root as runtime_active_root
    current=runtime_active_root()
    if current is not None and load(current/'manifest.json').get('approved_learning_text_count',0):
        # Do not let legacy machine-only reconstruction downgrade an approved release.
        raise RuntimeError('USER_APPROVED_RELEASE_ACTIVE: old unification may not overwrite approved learning text; rollback or run a new explicit promotion')
    base,m,g=prepare()
    if m.get('status')=='ACTIVE_UNIFIED_LEARNING_DATA':
        print('UNCHANGED_ACTIVE_REVISION',m['revision'],flush=True);return
    m['rag']=sync_rag(base,m)
    if len(m['rag'])!=m['books']:raise ValueError('Incomplete RAG rebuild')
    indexed=set()
    for f in m['files']:
        idx=base/'rag'/f['dataset_id']/'e5/all-units'/'chunks.jsonl'
        for line in idx.read_text(encoding='utf8').splitlines():
            row=json.loads(line)
            if row['text'].startswith(('[AI reconstruction unverified]','[OCR correction corroborated, not human verified]')):
                indexed.update((f['sha'],b) for b in row['source_block_ids'])
    expected={(str(sha),str(bid)) for node,_,sha in g.triples((None,NS.learningTextSourceSha,None)) for bid in g.objects(node,NS.learningTextBlockId)}
    if indexed!=expected:raise ValueError('Learning annotation RAG coverage mismatch: '+str(len(expected-indexed)))
    m['learning_rag_coverage']=dict(covered=len(indexed),total=len(expected),unassigned_unit_policy='whole-book only, sentinel 0')

    if a.publish:
        m['fuseki']=publish(base,m,g)
        m['status']='ACTIVE_UNIFIED_LEARNING_DATA'
        atomic(base/'manifest.json',m)
        atomic(POINTER,dict(status=m['status'],revision=m['revision'],root=m['root'],manifest=str((base/'manifest.json').relative_to(ROOT))))
    else:atomic(base/'manifest.json',m)
    print('UNIFIED RESULT',json.dumps({k:v for k,v in m.items() if k not in ('files','rag')},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
