"""Evidence-driven end-of-run report. Does not publish or approve Gold."""
from __future__ import annotations
import json,sqlite3
from pathlib import Path
from .pipeline import ROOT,OUT,load,digest,atomic
from scripts.score_ocr_gold_review_v1 import evaluate

def main():
    p=load(OUT/'progress.json')
    with sqlite3.connect(OUT/'decisions.sqlite3') as db:
        n=db.execute('SELECT count(*) FROM decisions WHERE scope=?',(p['scope'],)).fetchone()[0]
    sync=load(OUT/'latest_sync.json')
    run=(ROOT/sync['run']).resolve()
    if not run.is_relative_to((OUT/'sync_runs').resolve()):raise ValueError('Invalid staging path')
    m=load(run/'manifest.json')
    sem=load(run/'semantic_stage.json') if (run/'semantic_stage.json').exists() else {}
    p6=load(run/'p6_complete.json') if (run/'p6_complete.json').exists() else {}
    policy=load(OUT/'processing_policy.json') if (OUT/'processing_policy.json').exists() else {'mode':'TEXT_AND_VISION','vision_enabled':True}
    vision=load(OUT/'vision_pilot/summary.json') if policy['vision_enabled'] else {}
    audit=load(OUT/'vision_pilot/model_visual_audit.json') if policy['vision_enabled'] else {}
    gate=evaluate()
    overlay=load(ROOT/'data/reviewed/coursework_machine_spacing_v1.json')
    visual=load(ROOT/'data/reviewed/coursework_visual_v1.json')
    overlay_count=sum(map(len,overlay['sources'].values()))+sum(len(v['blocks']) for pages in visual['sources'].values() for v in pages.values())
    checks={
        'text_llm_all_eligible_completed':p['status']=='COMPLETE' and p.get('eligible_remaining')==0 and p.get('eligible_completed')==p['eligible'],
        'canonical_dataset_staging_matches_current_overlay':m['records']==overlay_count and all(digest(ROOT/f['source'])==f['source_sha256'] and digest(ROOT/f['staged'])==f['staged_sha256'] for f in m['files']),
        'correction_delta_shacl_and_fuseki_roundtrip':m['shacl']['conforms'] and m['fuseki']['status']=='PASS_ISOLATED_IN_MEMORY',
        'rag_staged_indexes':p6.get('rag_indexes')==16,
        'full_fuseki_source_readback':p6.get('status')=='P6_ISOLATED_SYNC_VALIDATED' and p6.get('fuseki_graphs')==18,
        'full_v3_source_lexical_stage_validated':sem.get('status')=='FULL_V3_SOURCE_AND_LEXICAL_STAGE_VALIDATED' and sem.get('source_count')==16,
        'ocr_independent_reference_acceptance':all(gate['checks'].values()),
        'production_published':False,
    }
    if policy['vision_enabled']:
        checks['vision_installed_and_pilot_completed']=vision['tested']==vision['valid_responses'] and vision['tested']>0
        checks['vision_accuracy_sufficient_for_automatic_promotion']=False
    result=dict(status='NOT_FULLY_ACCEPTED',processing_mode=policy['mode'],vision_status='ENABLED' if policy['vision_enabled'] else 'OUT_OF_SCOPE',checks=checks,progress=p,sqlite_committed=n,staged_corrections=m['records'],current_overlay_corrections=overlay_count,staged_revision=str(run.relative_to(ROOT)),vision_pilot_exact=audit.get('exact'),vision_pilot_total=len(audit.get('cases',[])),semantic_status=sem.get('status','PENDING'),independent_gate=gate,production_changed=False)
    from src.data_source import active_root
    root=active_root()
    if root:
        u=load(root/'manifest.json')
        verified=load(root/'unified_query_check.json') if (root/'unified_query_check.json').exists() else {}
        rec=load(OUT/'text_reconstruction/progress.json')
        candidates=load(OUT/'text_reconstruction/candidates.json')
        current=set()
        for f in u['files']:
            doc=load(ROOT/f['path'])
            current.update((f['sha'],b['block_id']) for pg in doc['pages'] for b in pg['blocks'] if 'learning_text' in b)
        target={(sha,bid) for sha,rs in overlay['sources'].items() for bid in rs}
        target.update((sha,bid) for sha,pgs in visual['sources'].items() for pg in pgs.values() for bid in pg['blocks'])
        legacy=load(ROOT/'data/reviewed/coursework_spacing_v1.json')['sources']
        target.update((sha,bid) for sha,pgs in legacy.items() for pg in pgs.values() for bid in pg)
        target.update((sha,bid) for sha,rs in candidates['sources'].items() for bid in rs)
        result['active_learning']=dict(revision=root.name,records=len(current),pending_candidates=len(target-current),active_only=len(current-target),canonical_books=len(u.get('canonical_files',[])),rag_indexes=len(u['rag']),fuseki_annotation_triples=u['triples'],verification=verified)
        result['reconstruction_progress']=rec
        checks['contextual_reconstruction_complete']=rec['status']=='COMPLETE' and rec['remaining']==0
        requested=rec.get('requested_scope',{})
        result['requested_scope']=requested
        checks['requested_scope_complete']=requested.get('max_grade')==policy.get('max_reconstruction_grade',5) and requested.get('status')=='COMPLETE' and requested.get('remaining')==0 and requested.get('eligible')==requested.get('processed')

        checks['active_learning_annotations_published']=u.get('status')=='ACTIVE_UNIFIED_LEARNING_DATA' and verified.get('status')=='PASS_DATA_INTEGRITY'
        checks['active_learning_matches_current_candidates']=target==current
        checks['active_canonical_dataset_rag_verified']=verified.get('revision')==root.name and verified.get('status')=='PASS_DATA_INTEGRITY' and verified.get('chat',{}).get('status')=='PASS'
        result['production_learning_annotations_changed']=True
        result['production_source_graphs_changed']=False
    if policy.get('quality_evaluation_mode')=='AUTOMATED_AI_ESTIMATE' and root:
        from .score_ai_estimate import main as score_estimate
        score_estimate()
        est=load(OUT/'ai_ocr_quality_estimate.json')
        a=est['ocr_pair']['after'];b=est['frozen_ai_sample']['after']
        checks['ai_quality_estimate_computed']=est['revision']==root.name
        result['evaluation_mode']='AUTOMATED_AI_ESTIMATE'
        result['ai_estimate']=dict(revision=est['revision'],matched=est['ocr_pair']['matched'],CER=a['CER_estimate'],WER=a['WER_estimate'],frozen_sample_scored=est['frozen_ai_sample']['scored'],frozen_CER=b['CER_estimate'],frozen_WER=b['WER_estimate'],targets_met=a['CER_estimate']<=.01 and a['WER_estimate']<=.02,independent_gold=False)
        checks['all_learning_annotations_in_rag']=verified.get('learning_blocks_outside_rag')==0 and verified.get('revision')==root.name
        technical=all(checks.get(k,False) for k in ('text_llm_all_eligible_completed','requested_scope_complete','active_learning_annotations_published','active_learning_matches_current_candidates','active_canonical_dataset_rag_verified','ai_quality_estimate_computed','all_learning_annotations_in_rag'))
        result['automated_technical_completion']='COMPLETE' if technical else 'IN_PROGRESS'
        all_grades_scope=(requested.get('min_grade')==6 and requested.get('max_grade')==12 and rec['eligible']==48055)
        if all_grades_scope:
            result['status']='ALL_BOOKS_TECHNICAL_COMPLETE_ESTIMATES_ONLY' if technical else 'ALL_BOOKS_PROCESSING_IN_PROGRESS'
        else:
            result['status']='PRIMARY_SCOPE_TECHNICAL_COMPLETE_ESTIMATES_ONLY' if technical else 'PRIMARY_SCOPE_IN_PROGRESS'
    atomic(OUT/'completion_report.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='independent_gate'},ensure_ascii=False,indent=2),flush=True)
    return 0
if __name__=='__main__':raise SystemExit(main())
