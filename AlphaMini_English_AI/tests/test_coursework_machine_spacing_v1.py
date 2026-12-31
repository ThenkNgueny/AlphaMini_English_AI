import sys,json,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_machine_spacing_v1 import machine_spacing,signature,boundary
from src.question_answering.coursework_spacing_v1 import display_row
def main():
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'data/reviewed/coursework_machine_spacing_v1.json').read_text(encoding='utf8'))['sources']
    n=0
    for sha,items in data.items():
        ds=json.loads((root/'data/datasets'/('ds-'+sha[:16])/'dataset.json').read_text(encoding='utf8'))
        byid={b['block_id']:b['normalized_text'] for p in ds['pages'] for b in p['blocks']}
        for bid,r in items.items():
            old,new=r['original'],r['proposal'];assert byid[bid]==old
            assert signature(old)==signature(new) and boundary(old)<boundary(new)
            row=dict(graph='urn:alphamini:kb-v3:source:'+sha,content_blocks=[dict(block=bid,text=old)],content_lines=[old])
            before=copy.deepcopy(row);assert machine_spacing(row)=={old:new}
            rendered=display_row(row);assert row==before and rendered['machine_spacing_corroborated']
            wrong=copy.deepcopy(row);wrong['graph']='urn:alphamini:kb-v3:source:'+'0'*64;assert not machine_spacing(wrong)
            wrong=copy.deepcopy(row);wrong['content_blocks'][0]['text']+='x';assert not machine_spacing(wrong)
            wrong=copy.deepcopy(row);wrong['content_blocks'][0]['block']+='0';assert not machine_spacing(wrong)
            n+=1
    print('MACHINE SPACING PASS',n)
if __name__=='__main__':main()
