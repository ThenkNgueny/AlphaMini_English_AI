"""Full v3 source RDF and lexical rebuild in an isolated OCR revision.

No production publication, no independent reviewer impersonation.
Uses the existing v3 mapper, key validator, SHACL and source readback.
"""
from __future__ import annotations
import argparse,json,shutil
from pathlib import Path
from .pipeline import ROOT,OUT,GALLERY,load,digest,atomic
from src.kb.incremental_v3 import build_source_rdf
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.mapping.refresh_lexical_v3 import refresh_lexical_graph
from scripts.audit_source_readback_v3 import audit_one_source

def stage(run):
    run=Path(run).resolve()
    if not run.is_relative_to((OUT/'sync_runs').resolve()):raise ValueError('Not an isolated correction revision')
    m=load(run/'manifest.json')
    if m['status']!='ISOLATED_SYNC_VALIDATED_NOT_PRODUCTION' or m['production_changed']:raise ValueError('Invalid staging input')
    for f in m['files']:
        if digest(ROOT/f['source'])!=f['source_sha256'] or digest(ROOT/f['staged'])!=f['staged_sha256']:raise ValueError('Revision changed: '+f['source'])
    reg=load(ROOT/'data/collections/official_sources.json')['sources']
    hashes={b['source_sha256']:b['dataset_sha256'] for b in load(GALLERY/'manifest.json')['books']}
    if len(reg)!=len(hashes) or {s['source_sha256'] for s in reg}!=set(hashes):raise ValueError('Source catalogue mismatch')
    dr=run/'data/datasets';rr=run/'rdf/v3/sources';sr=run/'rdf/v3/semantic'
    source_manifest=[];reports=[]
    for s in reg:
        sha=s['source_sha256'];did=s['dataset_id'];orig=ROOT/'data/datasets'/did;dest=dr/did
        if digest(orig/'dataset.json')!=hashes[sha]:raise ValueError('Original dataset changed')
        dest.mkdir(parents=True,exist_ok=True)
        for filename in ('metadata.json','dataset.json'):
            if not (dest/filename).is_file():shutil.copy2(orig/filename,dest/filename)
        before=validate_disk_dataset(orig);after=validate_disk_dataset(dest)
        if before!=after or not after.complete:raise ValueError('Source identity changed')
        source_manifest.append(dict(sha=sha,dataset_id=did,original=digest(orig/'dataset.json'),staged=digest(dest/'dataset.json')))
    # Only official datasets may enter this corpus.
    if {p.name for p in dr.glob('ds-*') if (p/'dataset.json').is_file()}!={s['dataset_id'] for s in reg}:raise ValueError('Unexpected datasets')
    for s in source_manifest:
        dest=dr/s['dataset_id'];sha=s['sha']
        seed=ROOT/'data/rdf/v3/sources'/sha;target=rr/sha
        if s['original']==s['staged'] and seed.is_dir() and not target.exists():shutil.copytree(seed,target)
        result=build_source_rdf(dest,output_root=rr,shapes_path=ROOT/'ontology/education_shapes.ttl')
        if not result['shacl_conforms'] or not result['complete_source']:raise ValueError('Source graph failed')
        audit=audit_one_source(dest,rdf_root=rr)
        if audit['status']!='PASS':raise ValueError('Source readback failed '+str(audit.get('issues',[]))[:700])
        item=dict(sha=sha,dataset_id=s['dataset_id'],triples=result['rdf_triples'],blocks=result['block_count'],cache_hit=result.get('cache_hit',False),shacl=True,readback='PASS',mapping_loss=result.get('mapping_loss',{}),rdf_sha256=result['rdf_sha256'])
        reports.append(item);print('SOURCE',s['dataset_id'],item['triples'],item['cache_hit'],flush=True)
        atomic(run/'semantic_progress.json',dict(status='SOURCE_REBUILD_RUNNING',sources=reports,total=len(reg),production_changed=False))
    lex=refresh_lexical_graph(datasets_root=dr,rdf_root=rr,semantic_root=sr,shapes=ROOT/'ontology/education_shapes.ttl')
    if not lex['shacl_conforms'] or set(lex['source_sha_inventory'])!=set(hashes):raise ValueError('Lexical graph source scope mismatch')
    for s in source_manifest:
        if digest(ROOT/'data/datasets'/s['dataset_id']/'dataset.json')!=s['original']:raise ValueError('Original dataset changed during build')
    result=dict(status='FULL_V3_SOURCE_AND_LEXICAL_STAGE_VALIDATED',production_changed=False,sources=reports,source_count=len(reports),source_blocks=sum(r['blocks'] for r in reports),source_triples=sum(r['triples'] for r in reports),lexical=lex,independent_gold=False,limitations='Full mapping rebuilt offline; production graph migration and review-dependent semantic assertions are not approved.')
    atomic(run/'semantic_stage.json',result)
    print('SEMANTIC_STAGE',json.dumps({k:v for k,v in result.items() if k not in ('sources','lexical')}), 'LEXICAL_TRIPLES',lex['rdf_triples'],flush=True)
    return result
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',type=Path)
    args=ap.parse_args()
    run=args.run or ROOT/load(OUT/'latest_sync.json')['run']
    stage(run)
    from .validate_p6 import revision,all_rag,fuseki_all
    run,m=revision(run)
    rag=all_rag(run)
    fuseki=fuseki_all(run,m,Path('C:/Program Files/Java/jdk-21/bin/java.exe'),Path('D:/DuAn/apache-jena-fuseki-6.1.0/fuseki-server.jar'))
    atomic(run/'p6_complete.json',dict(status='P6_ISOLATED_SYNC_VALIDATED',rag_indexes=len(rag['indexes']),rag_chunks=rag['chunks'],fuseki_graphs=len(fuseki['graphs']),fuseki_triples=fuseki['triples'],production_changed=False))
if __name__=='__main__':main()
