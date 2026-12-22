"""Explicit promotion of validated whitespace-only staging into the existing display overlay.
Never changes Canonical/Dataset/Fuseki/RAG/Gold. Dry run by default.
"""
from __future__ import annotations
import argparse,json,copy,sqlite3
from .pipeline import ROOT,OUT,REPORT,PROMPT_VERSION,load,digest,key,atomic,inventory,decision
TARGET=ROOT/'data/reviewed/coursework_machine_spacing_v1.json'
def merge(old,staged,actual,scope,model_digest,input_sha,records):
    if scope!=key([PROMPT_VERSION,model_digest,input_sha]):raise ValueError('Stale scope')
    output=copy.deepcopy(old);sources=output['sources'];added=[]
    for r in staged:
        sha,bid=r['source_sha256'],r['block']
        row=actual.get((sha,bid))
        if not row:raise ValueError('Unknown source block')
        if row['route']=='EXISTING_OVERLAY':
            # Never replace an existing correction. Idempotent reruns.
            continue
        item=key([sha,bid,row['original'],row['second'],row['second_ocr_sha256'],row['route'],row['attestations']])
        if records.get(item)!=r:raise ValueError('Staged decision not in recorded inference')
        if any(key(row.get(k))!=key(r.get(k)) for k in ('page','original','second','status','route','attestations','second_ocr_file','second_ocr_sha256','single_line','word_count')):raise ValueError('Stale staging evidence')
        if r.get('model_digest')!=model_digest or r.get('prompt_version')!=PROMPT_VERSION or r.get('human_gold') is not False:raise ValueError('Invalid model provenance')
        if decision(row,r['choice'])!=('STAGED_CORROBORATED_SPACING',r['proposal']):raise ValueError('Unsafe promotion')
        entry=dict(original=row['original'],proposal=r['proposal'],page=row['page'],status='INDEPENDENT_OCR_AND_CORPUS_CORROBORATED_SPACING',second_ocr_file=row['second_ocr_file'],second_ocr_sha256=row['second_ocr_sha256'],attestations=row['attestations'],origin='LLM_ASSISTED_MACHINE_VALIDATED_NOT_HUMAN_APPROVED',model=r['model'],model_digest=model_digest,prompt_version=PROMPT_VERSION)
        if bid in sources.setdefault(sha,{}):raise ValueError('Duplicate correction')
        sources[sha][bid]=entry;added.append((sha,bid))
    return output,added
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--apply',action='store_true');args=ap.parse_args()
    stage=load(OUT/'staging.json');summary=load(OUT/'summary.json')
    if stage['status']!='STAGED_ONLY_NOT_PUBLISHED' or stage['scope']!=summary['scope']:raise ValueError('Wrong staging scope')
    scope=stage['scope'];input_sha=digest(REPORT/'block_comparison.jsonl')
    rows,_=inventory();actual={(r['source_sha256'],r['block']):r for r in rows}
    with sqlite3.connect(OUT/'decisions.sqlite3') as db:
        records={item:json.loads(record) for item,record in db.execute('SELECT item,record FROM decisions WHERE scope=?',(scope,))}
    old_sha=digest(TARGET);old=load(TARGET)
    updated,added=merge(old,stage['records'],actual,scope,summary['model_digest'],input_sha,records)
    report=dict(status='DRY_RUN',added=len(added),existing=sum(map(len,old['sources'].values())),production_kb_changed=False,scope=scope)
    if args.apply and added:
        backup=OUT/'backups'/f'coursework_machine_spacing_{old_sha}.json'
        backup.parent.mkdir(parents=True,exist_ok=True)
        if not backup.exists():backup.write_bytes(TARGET.read_bytes())
        if digest(backup)!=old_sha or digest(TARGET)!=old_sha:raise ValueError('Concurrent overlay change')
        atomic(TARGET,updated)
        report.update(status='DISPLAY_OVERLAY_PUBLISHED_NOT_GOLD',backup=str(backup.relative_to(ROOT)),overlay_sha256=digest(TARGET),total=sum(map(len,updated['sources'].values())))
    elif args.apply:report['status']='NO_NEW_CORRECTIONS'
    atomic(OUT/'display_promotion.json',report);print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
