"""Small paired inference pilot; compare timing and machine agreement, not Gold."""
import ast,json,time,sqlite3
from collections import Counter
from .text_reconstruction import prepare,BASE,SCHEMA,PROMPT,decode,validate,STATE,key,VERSION
from .pipeline import ROOT,OUT,local_api,atomic
from .hybrid_context import HybridContext
from .score_ai_estimate import norm,distance

def main():
    backup=ROOT/'data/backups/text_completion_20261201/hybrid_transition/src/ingestion/ocr_correction/text_reconstruction.py'
    tree=ast.parse(backup.read_text(encoding='utf8'))
    old_prompt=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='PROMPT' for t in n.targets))
    h=HybridContext()
    with sqlite3.connect((STATE/'decisions.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
        done={r[0] for r in db.execute('select item from records')}
    sample=[];seen=set()
    for r in prepare():
        if key(r) in done or not r['second'] or not h.hints(r) or r['grade'] in seen:continue
        sample.append(r);seen.add(r['grade'])
        if len(sample)==12:break
    assert len(sample)>=8
    def execute(hybrid):
        records=[];errors=0;start=time.perf_counter()
        for k in range(0,len(sample),4):
            batch=sample[k:k+4]
            payload=[dict(id=i,kind=r['content_type'],ocr_a=r['original'],ocr_b=r['second'],nearby=r['context']) for i,r in enumerate(batch)]
            if hybrid:
                for p,r in zip(payload,batch):p['kb_examples']=h.hints(r)
            try:
                response=local_api(BASE,'/api/chat',dict(model='qwen3:1.7b',messages=[dict(role='system',content=PROMPT if hybrid else old_prompt),dict(role='user',content=json.dumps(payload,ensure_ascii=False))],stream=False,format=SCHEMA,think=False,options=dict(temperature=0,num_ctx=4096,num_predict=1200),keep_alive='2m'))
                values=decode(response['message']['content'],len(batch))
            except (ValueError,KeyError,TypeError,OSError):
                errors+=len(batch);values={}
            for i,r in enumerate(batch):
                v=values.get(i,{})
                proposal=v.get('text')
                ok=v.get('decision')=='RECONSTRUCT' and (h.assess(r,proposal) if hybrid else validate(r['original'],proposal))
                out=proposal if ok else r['original']
                records.append(dict(block=r['block'],grade=r['grade'],original=r['original'],second=r['second'],output=out,proposed=ok,decision=v.get('decision','INVALID_RESPONSE'),character_difference=distance(norm(out),norm(r['second'])),word_difference=distance(norm(out).split(),norm(r['second']).split()),kb_hints=len(h.hints(r)) if hybrid else 0))
        return dict(seconds=round(time.perf_counter()-start,3),proposed=sum(r['proposed'] for r in records),invalid_rows=errors,character_difference=sum(r['character_difference'] for r in records),word_difference=sum(r['word_difference'] for r in records),records=records)
    # This is an illustrative sample, not a statistical quality claim.
    old=execute(False);new=execute(True)
    report=dict(status='PAIRED_MODEL_PILOT_NOT_GOLD',sample=len(sample),baseline=old,hybrid=new,limitations='Small non-random sample with Unit context; second OCR is not ground truth; wall time affected by concurrent CPU work. No pilot decisions committed.')
    atomic(OUT/'hybrid_model_pilot.json',report)
    print(json.dumps(dict(status=report['status'],sample=len(sample),baseline={k:v for k,v in old.items() if k!='records'},hybrid={k:v for k,v in new.items() if k!='records'}),ensure_ascii=False),flush=True)
if __name__=='__main__':main()
