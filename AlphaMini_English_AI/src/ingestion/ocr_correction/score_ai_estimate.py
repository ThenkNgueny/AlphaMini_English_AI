"""Automated OCR agreement estimate, not human-reference CER/WER.
Compare existing independent OCR and frozen model-read crop candidates.
No changes to the textbook, human review sheets or independent release gate.
"""
from collections import Counter,defaultdict
import json,unicodedata,csv
from pathlib import Path
from src.data_source import active_root
from .pipeline import ROOT,OUT,load,digest,atomic
def norm(s):
    return ' '.join(unicodedata.normalize('NFC',str(s)).split())
def distance(a,b):
    if a==b:return 0
    if len(a)<len(b):a,b=b,a
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        curr=[i]
        for j,y in enumerate(b,1):curr.append(min(curr[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
        prev=curr
    return prev[-1]
def add(c,a,b):
    a,b=norm(a),norm(b)
    c.update(samples=1,character_errors=distance(a,b),reference_characters=len(b),word_errors=distance(a.split(),b.split()),reference_words=len(b.split()),exact=int(a==b))
def metrics(c):
    return dict(c,CER_estimate=c['character_errors']/c['reference_characters'] if c['reference_characters'] else None,WER_estimate=c['word_errors']/c['reference_words'] if c['reference_words'] else None)
def main():
    root=active_root();m=load(root/'manifest.json')
    active={}
    for f in m['files']:
        p=ROOT/f['path'];assert digest(p)==f['sha256']
        for pg in load(p)['pages']:
            for b in pg['blocks']:
                k=f['sha'],b['block_id']
                assert k not in active
                active[k]=(b['normalized_text'],b.get('learning_text',b['normalized_text']))
    comp=ROOT/'data/reports/ocr_independent_v1/block_comparison.jsonl'
    before=Counter();after=Counter();excluded=Counter();seen=set();books=defaultdict(lambda:[Counter(),Counter()])
    for line in comp.open(encoding='utf8'):
        r=json.loads(line);k=r['source_sha256'],r['block']
        assert k not in seen and active[k][0]==r['original'];seen.add(k)
        if r['status'] not in ('EXACT_MACHINE_AGREEMENT','WHITESPACE_ONLY_DIFFERENCE','TEXT_DIFFERENCE') or not norm(r['second']):
            excluded[r['status']]+=1;continue
        a,b=active[k];ref=r['second'];group=books[(r['grade'],r['volume'])]
        add(before,a,ref);add(after,b,ref);add(group[0],a,ref);add(group[1],b,ref)
    assert seen==set(active) and len(seen)==89088
    folder=OUT/'p4_blind_reference';frozen=ROOT/'data/reports/ocr_acceptance_v1/p4_stratified_ground_truth.csv'
    review=load(folder/'comparison.json');manifest=load(folder/'manifest.json')
    assert digest(frozen)==review['source_csv_sha256']==manifest['source_csv_sha256']
    with frozen.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    a0=Counter();a1=Counter();uncertain=0
    assert len(rows)==len(review['results'])==len(manifest['samples'])==192
    for i,(row,r,sm) in enumerate(zip(rows,review['results'],manifest['samples']),1):
        k=row['source_sha256'],row['block_id']
        assert r['sample']==sm['sample']==i and k==(r['source_sha256'],r['block_id'])==(sm['source_sha256'],sm['block_id'])
        assert digest(folder/sm['crop'])==r['crop_sha256']==sm['crop_sha256']
        a,b=active[k];assert a==row['dataset_text']==r['original']
        ref=r['visual_reference_candidate']
        if not isinstance(ref,str) or not norm(ref):uncertain+=1;continue
        add(a0,a,ref);add(a1,b,ref)
    report=dict(status='AI_ESTIMATE_COMPUTED_NOT_INDEPENDENT_GOLD',revision=root.name,source_blocks=len(seen),independent_human_gold=False,ocr_pair=dict(reference='Windows OCR en-US, approximate geometry',source_sha256=digest(comp),matched=before['samples'],excluded=dict(excluded),before=metrics(before),after=metrics(after),by_book=[dict(grade=k[0],volume=k[1],before=metrics(v[0]),after=metrics(v[1])) for k,v in sorted(books.items())]),frozen_ai_sample=dict(reference='Previously captured blind AI crop readings; no new vision inference',total=192,scored=a0['samples'],uncertain=uncertain,before=metrics(a0),after=metrics(a1)),limitations=['OCR disagreement is not true error; shared errors and geometry/language bias remain.','AI crop references may be wrong, and 52 uncertain samples are excluded.','Corrections used second OCR during development: agreement is not held-out accuracy.','No claim of verified textbook transcription or passing the independent release gate.'])
    atomic(OUT/'ai_ocr_quality_estimate.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='ocr_pair'}|{'ocr_pair':{k:v for k,v in report['ocr_pair'].items() if k!='by_book'}},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
