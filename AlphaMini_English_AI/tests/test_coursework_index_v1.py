"""Regression for the shared source exercise index; no artificial answers."""
import json,sys,uuid,collections
from pathlib import Path
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_index_v1 import GRAPH,book_index
def main():
    stats=[];allunits=set();allrows=0
    for root in sorted(Path('data/working/unit_profiles_v1').iterdir()):
        files=list(root.glob('unit-*.json'))
        if not files:continue
        p=json.loads(files[0].read_text(encoding='utf8'));g,v=p['grade'],p['volume']
        a=book_index(GRAPH+root.name);rows=a['items']
        assert rows and a['sections'],(g,v)
        assert all(r['graph']==GRAPH+root.name and r['instruction_blocks'] and (r['status']=='text_candidate' or r['missing']) and not r['answer_key_verified'] for r in rows)
        units={r['unit'] for r in rows if r['unit'] is not None}
        expected={json.loads(f.read_text(encoding='utf8'))['unit'] for f in files}
        assert units==expected,(g,v,expected-units)
        allunits|={(g,v,u) for u in units};allrows+=len(rows)
        summary=dict(grade=g,volume=v,units=len(units),items=len(rows),text_candidates=sum(r['status']=='text_candidate' for r in rows),sections=[{k:s[k] for k in ('kind','number','start','end')} for s in a['sections']])
        stats.append(summary);print('INDEX',g,v,len(units),len(rows),summary['text_candidates'],summary['sections'],flush=True)
    report={'books':stats,'unit_count':len(allunits),'candidate_count':allrows,'live':[]}
    out=Path('data/reports/qa/coursework_index_v1.json');out.parent.mkdir(parents=True,exist_ok=True)
    def save():out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    if '--live' in sys.argv:
        def ask(q,g,ollama=True):
            p=dict(question=q,session_id='coursework-v1-'+uuid.uuid4().hex,kb_enabled=True,rag_enabled=True,ollama_enabled=ollama)
            req=Request('http://127.0.0.1:8000/api/chat',data=json.dumps(p,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'})
            with urlopen(req,timeout=90) as f:r=json.load(f)
            a=r['answer_text'];rows=r.get('rows',[])
            rec=dict(question=q,intent=r.get('intent'),error=r.get('error'),rows=len(rows),answer=a)
            report['live'].append(rec);save()
            print('LIVE',g,ascii(q),r['intent'],r.get('error'),len(rows),ascii(a)[:550],flush=True)
            assert not r.get('error') and rows,(q,ascii(a))
            assert all(int(x['grade'])==g and (x['status']=='text_candidate' or x['missing']) for x in rows),(q,rows)
            assert 'Văn bản gần đó:' not in a and 'urn:alphamini' not in a
            return rows,a
        for g in range(1,13):ask(f'Lấy cho tui 1 bài tập của lớp {g}',g)
        rows,a=ask('Review 1 lớp 2 có những bài tập gì?',2)
        assert {x['page'] for x in rows}=={21,22,23}
        rows,a=ask('Fun time 1 lớp 2',2);assert {x['page'] for x in rows}=={13,14}
        rows,a=ask('Self-check lớp 2',2);assert all(x['section']=='selfcheck' for x in rows)
        rows,a=ask('Lấy 1 bài nghe lớp 2',2);assert all('audio' in x['missing'] for x in rows)
        rows,a=ask('Review 4 lớp 8',8);assert {x['page'] for x in rows}=={135,136} and "135–136" in a
        rows,a=ask('Bài tập trang 8 lớp 2',2);assert all(x['page']==8 for x in rows)
        rows,a=ask('Lấy 1 bài tập Unit 1 lớp 10',10);assert all(x['unit']==1 for x in rows)
        rows,a=ask('Bài tập trang PDF 8 lớp 2 tập 1',2);assert all(x['page']==8 for x in rows)
        rows,a=ask('Lấy ngẫu nhiên 2 bài tập lớp 10',10);assert len(rows)==2
        print('LIVE PASS',len(report['live']),flush=True)
    print('INDEX PASS',len(stats),len(allunits),allrows,flush=True)
if __name__=='__main__':main()
