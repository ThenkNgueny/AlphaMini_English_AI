import json,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_visual_v1 import visual_corrections
from src.question_answering.coursework_spacing_v1 import display_row
def main():
    root=Path(__file__).resolve().parents[1]
    overlay=json.loads((root/'data/reviewed/coursework_visual_v1.json').read_text(encoding='utf8'))['sources']
    n=0
    for sha,pages in overlay.items():
        d=json.loads((root/'data/datasets'/('ds-'+sha[:16])/'dataset.json').read_text(encoding='utf8'))
        for page,record in pages.items():
            p=next(x for x in d['pages'] if x['page_number']==int(page))
            byid={x['block_id']:x['normalized_text'] for x in p['blocks']}
            for bid,item in record['blocks'].items():
                assert byid[bid]==item['original']
                row=dict(graph='urn:alphamini:kb-v3:source:'+sha,content_blocks=[dict(block=bid,text=item['original'])],content_lines=[item['original']])
                before=copy.deepcopy(row)
                assert visual_corrections(row)=={item['original']:item['replacement']}
                shown=display_row(row)
                assert row==before and shown['content_lines']==[item['replacement']]
                assert shown['visual_transcription_reviewed']
                wrong=copy.deepcopy(row);wrong['graph']='urn:alphamini:kb-v3:source:'+'0'*64
                assert not visual_corrections(wrong)
                wrong=copy.deepcopy(row);wrong['content_blocks'][0]['text']+='x'
                assert not visual_corrections(wrong)
                wrong=copy.deepcopy(row);wrong['content_blocks'][0]['block']+='9'
                assert not visual_corrections(wrong)
                n+=1
    print('SOURCE-BOUND VISUAL OVERLAY PASS',n,'records; exact SHA, block, raw text, no mutation')
if __name__=='__main__':main()
