import sys,json,collections,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_index_v1 import book_index,GRAPH
from src.question_answering.coursework_presentation_v1 import body_lines,exercise_block
from src.question_answering.coursework_answer_v1 import MISSING
def main():
    # Metamorphic fixtures: different labels, columns, dimensions, and absent geometry.
    for header,items in [(['Task','Yes','No'],['1.Read','2.Write','3.Draw']),(['Statement','True','False','Unknown'],['1.A fact','2.Another fact','3.Third fact'])]:
        values=[' | '.join(header),*items,'Useful expressions:','This is a sentence','continued here.']
        blocks=[dict(text=x,bbox=[40+i*130,10,90+i*130,30]) for i,x in enumerate(header)]
        blocks.extend(dict(text=x,bbox=[35,35+i*25,115,55+i*25]) for i,x in enumerate(items))
        a=body_lines(values,'Discuss',[],blocks); assert a[0].startswith('| '),a
        assert '- This is a sentence continued here.' in a
        assert not any(x.startswith('| ---') for x in body_lines(values,'Discuss',[],[]))
        assert not any(x.startswith('| ---') for x in body_lines(values,'Discuss',['layout_unverified'],blocks))
        shifted=copy.deepcopy(blocks);shifted[-1]['bbox'][0]+=70
        assert not any(x.startswith('| ---') for x in body_lines(values,'Discuss',[],shifted))
    stats=collections.Counter();grades=set();units=set();books=0;sample=None
    for folder in sorted(Path('data/working/unit_profiles_v1').iterdir()):
        if not list(folder.glob('unit-*.json')):continue
        books+=1
        index=book_index(GRAPH+folder.name)
        for r in index['items']:
            before=copy.deepcopy(r)
            a='\n'.join(exercise_block(r,1,'Scope',None,MISSING))
            assert r==before and 'PDF trang '+str(r['page']) in a
            stats['rows']+=1;grades.add(r['grade'])
            if r['unit'] is not None:units.add((r['grade'],r['volume'],r['unit']))
            if '| --- |' in a:stats['grids']+=1
            if '#### ' in a:stats['support_sections']+=1
            if r['grade']==10 and r['page']==70 and 'expressions given' in r['label']:
                assert 'Work in pairs. Decide' in a and '| 6. Kindergarten teachers |' in a and 'than female (surgeons).' in a
                assert 'partner' in r['missing'];sample='## B\u00e0i t\u1eadp v\u00e0 th\u1ef1c h\u00e0nh\n'+a
    assert sample and len(grades)==12 and books==16
    report=dict(books=books,grades=len(grades),units=len(units),**stats,sample=sample,scope='offline source index and presentation; no browser or live API claim')
    Path('data/reports/qa/coursework_layout_v2.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('LAYOUT PASS',books,len(grades),len(units),dict(stats))
if __name__=='__main__':main()
