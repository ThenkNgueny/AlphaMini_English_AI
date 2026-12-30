"""170 Unit source-proven grammar teaching QA and hostile-citation checks."""
from __future__ import annotations
import csv,json
from pathlib import Path
import pytest
from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_grammar_teaching_v1 import (
    _topics, grammar_teaching_notes, primary_source_patterns,
)
from src.question_answering.source_unit_core_learning_v4 import (
    _printed_grammar, _verified_pages,
)
from src.question_answering.source_unit_study_summary_v2 import extract_printed_outline

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'data/reports/qa'

@pytest.fixture(scope='module')
def reader():
    return KBDataReader()

def material(reader,grade,volume,unit):
    source=reader.registered_source(grade,volume)
    profile=json.loads((reader.profiles_root/source.source_sha256/f'unit-{unit:02}.json').read_text('utf8'))
    all_rows=[]
    for page in reader._dataset(source)['pages']:
        if not profile['pdf_pages']['start']<=page['page_number']<profile['pdf_pages']['exclusive_end']:continue
        for block in page['blocks']:
            if not block.get('normalized_text') or not block.get('block_id'):continue
            all_rows.append({
                'graph':profile['source_graph'],'grade':str(grade),'volume':str(volume),
                'unit_number':str(unit),'page':str(page['page_number']),'block':block['block_id'],
                'label':block['normalized_text'],'kind':block.get('content_type'),
                'source_type':'verified_source_block',
            })
    outline,_=extract_printed_outline(profile,all_rows,reader=reader)
    pages=_verified_pages(profile,all_rows,reader)
    return profile,outline,pages

def test_170_source_bound_grammar_units_and_primary_patterns_audited():
    report=json.loads((QA/'kb_grammar_170_integrity_20261221.json').read_text('utf8'))
    assert report['scanned_units']==170
    assert report['grades']==12
    assert report['counts']=={'PRIMARY_PATTERNS':92,'GRAMMAR_EXPLAINED':78}
    assert report['not_complete']==[]

@pytest.mark.parametrize('grade,volume,unit,expect',[
    (6,2,7,'Câu ghép (Compound sentences)'),
    (8,1,3,'Câu đơn (Simple sentences)'),
    (10,1,3,'Động từ nguyên mẫu'),
    (12,1,5,'Câu phức (Complex sentences)'),
    (9,1,10,'mệnh đề quan hệ'),
])
def test_explained_grammar_attached_to_original_exact_unit_source(reader,grade,volume,unit,expect):
    profile,outline,pages=material(reader,grade,volume,unit)
    teaching,proofs=_printed_grammar(profile,outline,pages)
    assert expect.casefold() in teaching.casefold(),teaching[:250]
    assert proofs
    assert all(r['graph']==profile['source_graph'] and r['unit_number']==str(unit)
               and r['grade']==str(grade) for r in proofs)
    if (grade,unit)!=(9,10):
        assert '**Cấu trúc:**' in teaching and '**Ví dụ tự đặt:**' in teaching
        assert '**Nguồn chủ điểm:** Theo sách; công thức minh họa, ví dụ tự đặt.' in teaching
        assert 'Giải thích để học (bổ sung từ chủ đề sách)' not in teaching

@pytest.mark.parametrize('grade,volume,unit,expect',[
    (1,1,9,'There are'),
    (1,1,12,'running round the lake'),
    (3,1,1,'How are you'),
    (5,1,1,'Mẫu câu giao tiếp trong sách'),
])
def test_primary_no_formal_grammar_heading_but_real_printed_patterns(reader,grade,volume,unit,expect):
    profile,outline,pages=material(reader,grade,volume,unit)
    assert not outline.get('grammar')
    text,proofs=_printed_grammar(profile,outline,pages)
    assert expect in text,text
    assert 'Mẫu câu giao tiếp trong sách' in text
    assert 'SourceBlock của đúng Unit' not in text
    assert '**Ví dụ tự đặt:**' not in text
    assert proofs and all(r['graph']==profile['source_graph'] for r in proofs)

def test_compound_noun_cannot_be_misidentified_as_compound_sentence():
    found={r[0] for r in _topics(['Compoundnouns'])}
    assert 'compound_nouns' in found
    assert 'compound_sentences' not in found

@pytest.mark.parametrize('input_topic',[
    'Conjunctions in compound sentences: and, but, so',
    'Simple sentences and compound sentences',
    'Simple,compound,and complexsentences(review andextension)',
])
def test_general_compound_sentence_variants_have_real_teaching_formula(input_topic):
    assert 'compound_sentences' in {r[0] for r in _topics([input_topic])}

def test_untrusted_heading_cannot_generate_cited_grammar_formula():
    fake={'fragments':['Compound sentences'],'source':[{
        'page':'8','block':'faked','graph':'urn:alphamini:kb-v3:source:'+'f'*64,
        'label':'Compound sentences'
    }]}
    assert grammar_teaching_notes(fake,pages={})==([],[])
    assert grammar_teaching_notes(fake,pages={8:[((0,0,50,50),{
        **fake['source'][0],'block':'other_source_block'
    })]})==([],[])

def test_overlay_never_declares_any_material_teacher_approved():
    source=ROOT/'data/derived/grammar_source_bound_teaching_20261221.jsonl'
    assert source.exists()
    content=[json.loads(line) for line in source.read_text('utf8').splitlines()]
    assert len(content)==170
    assert {(r['grade'],r['volume'],r['unit']) for r in content}.__len__()==170
    assert all(r['teacher_gold_approved'] is False for r in content)
    assert all(r['fuseki_published'] is False for r in content)
    assert all(r['evidence'] and r['knowledge_text'] for r in content)
    assert all(r['source_graph']=='urn:alphamini:kb-v3:source:'+r['source_sha256'] for r in content)


@pytest.mark.parametrize("grade,volume,unit,required,excluded",[
    (6,1,6,"Lời khuyên với should",""),
    (6,2,7,"Câu ghép (Compound sentences)",""),
    (7,1,1,"like / love / enjoy / hate + V-ing",""),
    (7,1,4,"So sánh với like, different from","So sánh hơn và so sánh nhất"),
    (7,1,7,"Lời khuyên với should",""),
    (7,1,8,"Từ và cụm từ nối","Động từ nối"),
    (9,1,1,"Từ để hỏi + to-infinitive","Câu hỏi với từ để hỏi"),
    (11,1,3,"Động từ nối","Từ và cụm từ nối"),
    (11,1,7,"Danh động từ hoàn thành",""),
    (12,1,3,"Which thay cho cả mệnh đề trước",""),
    (12,1,6,"have + người + V","Câu bị động"),
    (12,1,8,"Mệnh đề trạng ngữ","So sánh hơn và so sánh nhất"),
])
def test_missing_subtopics_now_explained(reader,grade,volume,unit,required,excluded):
    profile, outline, pages = material(reader,grade,volume,unit)
    content, proofs = _printed_grammar(profile,outline,pages)
    assert required in content, content
    assert not excluded or excluded not in content, content
    assert proofs and all(x["graph"] == profile["source_graph"] and
               str(x["unit_number"]) == str(unit) for x in proofs)
    assert "**Nguồn chủ điểm:** Theo sách; công thức minh họa, ví dụ tự đặt." in content
    assert "Giải thích để học (bổ sung từ chủ đề sách)" not in content

def test_real_heading_cannot_support_an_unrelated_grammar_fragment():
    real={"page":"8","block":"grammar-block","graph":"urn:verified","label":"Present simple"}
    section={"fragments":["Compound sentences"],"source":[real]}
    assert grammar_teaching_notes(section,pages={8:[(None,real)]})==([],[])
