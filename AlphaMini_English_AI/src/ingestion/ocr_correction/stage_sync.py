"""Versioned isolated synchronization of evidence-bound OCR overlays.

Creates corrected Canonical/Dataset copies, a SHACL-checked RDF correction
graph, and isolated native KB-backed RAG indexes. Never modifies production
source graphs or source files. Not a full semantic re-key/migration.
"""
from __future__ import annotations
import argparse,copy,json,shutil,socket,subprocess,time
from collections import defaultdict,Counter
from pathlib import Path
from rdflib import Graph,Namespace,URIRef,Literal,RDF
from rdflib.namespace import XSD
from .pipeline import ROOT,OUT,REPORT,GALLERY,load,digest,key,atomic,inventory,insertion_only,sig,boundaries
NS=Namespace('https://alphamini.edu.vn/ocr-correction/v1#')
SHAPES="""@prefix c: <https://alphamini.edu.vn/ocr-correction/v1#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
c:CorrectionShape a sh:NodeShape ; sh:targetClass c:Correction ;
sh:property [ sh:path c:sourceSha ; sh:datatype xsd:string ; sh:pattern "^[0-9a-f]{64}$" ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:blockId ; sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:page ; sh:datatype xsd:integer ; sh:minInclusive 1 ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:original ; sh:datatype xsd:string ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:replacement ; sh:datatype xsd:string ; sh:minLength 1 ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:evidenceSha ; sh:datatype xsd:string ; sh:pattern "^[0-9a-f]{64}$" ; sh:minCount 1 ; sh:maxCount 1 ] ;
sh:property [ sh:path c:humanGold ; sh:hasValue false ; sh:maxCount 1 ] .
"""
def collect(rows,machine,visual):
    by={(r['source_sha256'],r['block']):r for r in rows}
    exact=defaultdict(set)
    for r in rows:
        if r['status']=='EXACT_MACHINE_AGREEMENT' and r['original']==r['second']:
            exact[r['original']].add((r['source_sha256'],r['page']))
    out={};rejected=[]
    for sha,entries in machine['sources'].items():
        for bid,e in entries.items():
            r=by.get((sha,bid),{});old=e['original'];new=e['proposal']
            att=set()
            for a in e.get('attestations',[]):
                if isinstance(a,dict):
                    b=by.get((a.get('sha'),a.get('block')))
                    if b and b['original']==new and (b['source_sha256'],b['block'])!=(sha,bid):att.add((b['source_sha256'],b['block']))
                elif isinstance(a,list) and len(a)==2 and tuple(a) in exact[new] and tuple(a)!=(sha,e['page']):
                    att.add(tuple(a))
            if not (r.get('original')==old and r.get('second')==new and r.get('page')==e['page'] and r.get('status')=='WHITESPACE_ONLY_DIFFERENCE' and r.get('single_line') and r.get('second_ocr_sha256')==e.get('second_ocr_sha256') and r.get('second_ocr_file')==e.get('second_ocr_file') and sig(old)==sig(new) and boundaries(old)<boundaries(new) and len(att)>=2):
                rejected.append(dict(block=bid,reason='machine_evidence_gate'));continue
            out[sha,bid]=dict(source_sha256=sha,block=bid,page=e['page'],original=old,replacement=new,evidence_sha=e['second_ocr_sha256'],status='MACHINE_CORROBORATED_NOT_HUMAN_GOLD',human_gold=False)
    for sha,pages in visual['sources'].items():
        for n,v in pages.items():
            p=(ROOT/v['evidence_path']).resolve()
            if not p.is_relative_to(GALLERY) or not p.is_file() or digest(p)!=v['evidence_sha256'] or v['status']!='MODEL_VISUAL_TRANSCRIPTION_NOT_HUMAN_APPROVED':raise ValueError('Stale visual evidence')
            for bid,e in v['blocks'].items():
                r=by.get((sha,bid),{})
                if r.get('original')!=e['original'] or r.get('page')!=int(n) or not e['replacement']:
                    rejected.append(dict(block=bid,reason='visual_source_gate'));continue
                out[sha,bid]=dict(source_sha256=sha,block=bid,page=int(n),original=e['original'],replacement=e['replacement'],evidence_sha=v['evidence_sha256'],status='MODEL_VISUAL_TRANSCRIPTION_NOT_HUMAN_GOLD',human_gold=False)
    return list(out.values()),rejected
def patch_document(doc,records,canonical):
    lookup={r['block']:r for r in records}
    def patch_blocks(blocks):
        seen=set()
        for b in blocks:
            bid=b['block_id']
            if bid not in lookup:continue
            r=lookup[bid]
            if bid in seen or b.get('normalized_text')!=r['original']:raise ValueError('Stale or duplicate document block '+bid)
            if b.get('page_number',b.get('source_page'))!=r['page']:raise ValueError('Wrong page '+bid)
            seen.add(bid)
            # Raw OCR remains untouched. Do not clear semantic/quality flags.
            b['normalized_text']=r['replacement']
            for k in ('text','cleaned_text'):
                if b.get(k)==r['original']:b[k]=r['replacement']
            b['ocr_correction_staging_v1']=r
        if seen!=set(lookup):raise ValueError('Missing source blocks')
    patch_blocks([b for p in doc['pages'] for b in p['blocks']])
    if canonical:patch_blocks(doc['blocks'])
    doc['ocr_correction_staging_v1']=dict(status='ISOLATED_MACHINE_CORRECTION_CANDIDATE_NOT_PRODUCTION',records=records,semantic_rekey_required=True)
    return doc
def rdf(records):
    g=Graph();g.bind('c',NS)
    for r in records:
        n=URIRef('urn:alphamini:ocr-correction:'+key(r))
        g.add((n,RDF.type,NS.Correction))
        for predicate,field in [('sourceSha','source_sha256'),('blockId','block'),('original','original'),('replacement','replacement'),('evidenceSha','evidence_sha'),('status','status')]:
            g.add((n,NS[predicate],Literal(r[field],datatype=XSD.string)))
        g.add((n,NS.page,Literal(r['page'],datatype=XSD.integer)))
        g.add((n,NS.humanGold,Literal(False)))
    return g
def fuseki_roundtrip(run,g,run_id,java,jar):
    from src.kb.fuseki_client import FusekiClient
    from src.kb.staging_guard import require_isolated_staging
    from src.kb.sync_state import KB_BUILD_VERSION
    port=3130
    with socket.socket() as s:s.bind(('127.0.0.1',port))
    name='AlphaminiTestOCR';endpoint=f'http://127.0.0.1:{port}'
    graph='urn:alphamini:test:staging:ocr:'+run_id
    # Temporary in-memory test server; RDF Turtle is retained as durable artifact.
    with (run/'fuseki_test.log').open('wb') as log:
        proc=subprocess.Popen([str(java),'-Xmx1G','-jar',str(jar),'--mem','--localhost','--update','--port',str(port),'/'+name],cwd=str(run),stdout=log,stderr=subprocess.STDOUT)
        try:
            c=FusekiClient(endpoint=endpoint,dataset=name,timeout=10,max_attempts=1)
            for _ in range(45):
                if proc.poll() is not None:raise RuntimeError('Test Fuseki exited')
                try:
                    result=c.query('SELECT DISTINCT ?g WHERE { GRAPH ?g {?s ?p ?o} }')
                    break
                except Exception:time.sleep(1)
            else:raise RuntimeError('Test Fuseki startup timeout')
            require_isolated_staging(endpoint=endpoint,dataset=name,production_endpoint='http://localhost:3030',production_dataset='AlphaminiEnglishAi',graph_uri=graph,existing_graphs=[b['g']['value'] for b in result['results']['bindings']],kb_version=KB_BUILD_VERSION+':'+run_id[:16],rollback_ready=True,shacl_conforms=True,semantic_validated=True)
            c.upload_turtle(g.serialize(format='turtle'),graph=graph)
            q='SELECT ?s ?p ?o WHERE { GRAPH <'+graph+'> { ?s ?p ?o } }'
            b=c.query(q)['results']['bindings']
            # Strict literal/IRI roundtrip for every assertion triple.
            def item(x):
                if x['type']=='uri':return URIRef(x['value'])
                if x['type'] in ('literal','typed-literal'):return Literal(x['value'],datatype=URIRef(x['datatype']) if x.get('datatype') else None,lang=x.get('xml:lang'))
                raise ValueError('Unexpected binding')
            found={(item(x['s']),item(x['p']),item(x['o'])) for x in b}
            # SPARQL JSON omits xsd:string on plain strings; normalize both.
            def canonical(t):return tuple(Literal(str(x),datatype=XSD.string) if isinstance(x,Literal) and x.datatype is None and not x.language else x for x in t)
            if {canonical(t) for t in found}!={canonical(t) for t in g}:raise ValueError('Fuseki RDF roundtrip mismatch')
            return dict(status='PASS_ISOLATED_IN_MEMORY',triples=len(found),graph=graph,production_changed=False)
        finally:
            proc.terminate()
            try:proc.wait(timeout=15)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--java',required=True,type=Path);ap.add_argument('--jar',required=True,type=Path)
    ap.add_argument('--rag',action='store_true',help='Build native E5 RAG indexes in staging')
    args=ap.parse_args()
    machine_path=ROOT/'data/reviewed/coursework_machine_spacing_v1.json';visual_path=ROOT/'data/reviewed/coursework_visual_v1.json'
    machine,visual=load(machine_path),load(visual_path)
    # Fingerprint snapshot; production artifacts remain immutable.
    rows,_=inventory();records,rejected=collect(rows,machine,visual)
    if not records:raise ValueError('No valid correction records')
    run_id=key(records);run=OUT/'sync_runs'/run_id[:20];run.mkdir(parents=True,exist_ok=True)
    by=defaultdict(list)
    for r in records:by[r['source_sha256']].append(r)
    manifest=load(GALLERY/'manifest.json');books={b['source_sha256']:b for b in manifest['books']}
    registry={s['source_sha256']:s for s in load(ROOT/'data/collections/official_sources.json')['sources']}
    files=[];source_hashes={}
    for sha,group in by.items():
        c=ROOT/'data/canonical'/('s-'+sha[:32])/'canonical.json';d=ROOT/'data/datasets'/registry[sha]['dataset_id']/'dataset.json'
        if digest(d)!=books[sha]['dataset_sha256']:raise ValueError('Stale Dataset')
        for p,canonical in ((c,True),(d,False)):
            before=digest(p);source_hashes[str(p)]=before;staged=run/p.relative_to(ROOT)
            value=patch_document(load(p),group,canonical);atomic(staged,value)
            files.append(dict(source=str(p.relative_to(ROOT)),source_sha256=before,staged=str(staged.relative_to(ROOT)),staged_sha256=digest(staged),records=len(group)))
    g=rdf(records);shapes=Graph().parse(data=SHAPES,format='turtle')
    from src.ontology.shacl_validator import validate_graph
    report=validate_graph(g,shapes_graph=shapes)
    if not report.conforms:raise ValueError('SHACL rejected correction graph '+report.violations_text[:400])
    g.serialize(destination=str(run/'ocr_correction_delta.ttl'),format='turtle')
    (run/'ocr_correction_shapes.ttl').write_text(SHAPES,encoding='utf8')
    atomic(run/'manifest.json',dict(status='STAGED_JSON_AND_RDF',records=len(records),rejected=rejected,files=files,shacl=report.to_dict(),production_changed=False))
    print('STAGED',len(records),'records',len(by),'books',len(files),'files','rejected',len(rejected),flush=True)
    fuseki=fuseki_roundtrip(run,g,run_id,args.java,args.jar)
    print('FUSEKI',fuseki,flush=True)
    indexes=[]
    if args.rag:
        from src.rag.kb_adapter import KBDataReader
        from src.rag.kb_service import KBBackedRagService
        from src.rag.e5_embedder import configured_embedder
        reader=KBDataReader(datasets_root=run/'data/datasets',profiles_root=ROOT/'data/working/unit_profiles_v1')
        service=KBBackedRagService(reader=reader,rag_root=run/'rag',embedder=configured_embedder('e5'))
        for sha in sorted(by):
            s=registry[sha];source=reader.registered_source(s['grade'],s['volume'])
            target=service._index_dir(source,None)
            seed=ROOT/'data/rag/kb'/source.dataset_id/'e5/all-units'
            if seed.is_dir() and not target.exists():shutil.copytree(seed,target)
            ix=service.sync_from_kb(s['grade'],s['volume'])
            chunks=service._read_jsonl(ix.index_dir/'chunks.jsonl')
            included={bid for chunk in chunks for bid in chunk['source_block_ids']}
            corrected=sum(r['block'] in included for r in by[sha])
            indexes.append(dict(grade=s['grade'],volume=s['volume'],chunks=ix.chunks,new_vectors=ix.embedded,reused_vectors=ix.reused,corrections_in_chunks=corrected,corrections_total=len(by[sha]),index=str(ix.index_dir.relative_to(ROOT))))
            print('RAG',indexes[-1],flush=True)
            atomic(run/'rag_progress.json',indexes)
    for p,h in source_hashes.items():
        if digest(Path(p))!=h:raise ValueError('Production source changed unexpectedly')
    result=dict(status='ISOLATED_SYNC_VALIDATED_NOT_PRODUCTION',run_id=run_id,records=len(records),books=len(by),rejected=rejected,record_types=dict(Counter(r['status'] for r in records)),files=files,shacl=report.to_dict(),fuseki=fuseki,rag=indexes,production_changed=False,production_gate=load(ROOT/'data/reports/ocr_acceptance_v1/acceptance_gate.json')['status'],limitations='Correction delta only; full ontology re-key, independent gold, and production migration not completed. RAG retains review and Unit eligibility filters.')
    atomic(run/'manifest.json',result);atomic(OUT/'latest_sync.json',dict(run=str(run.relative_to(ROOT)),**{k:v for k,v in result.items() if k not in ('files','rejected','rag','shacl')}))
    print(json.dumps({k:v for k,v in result.items() if k not in ('files','rejected','shacl','rag')},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
