"""Only SHA-checked visual Wordlist appendices can extend a Unit's RDF anchors."""
from copy import deepcopy
import pytest
from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_scoped_learning_v1 import LearningRequest,answer_rag
from src.web.chat_unit_scope import guard_rag_result


def _citation():
    r=KBDataReader()
    v=answer_rag('Từ belong to nghĩa là gì?',
        LearningRequest('vocab',7,1,1,meaning=True,ipa=True,term='belong to'),
        r,primary_wordlist_only=True)
    assert v.status=='answered' and len(v.sources)==1
    return v


def test_sha_pinned_pdf_image_wordlist_addition_allowed_but_not_published():
    v=_citation()
    checked=guard_rag_result(v,grade=7,unit=1)
    assert checked.status=='answered' and len(checked.sources)==1
    assert 'thuộc về' in checked.answer


@pytest.mark.parametrize('change',["wrong_word","wrong_block","wrong_grade","wrong_unit","wrong_excerpt","wrong_graph"])
def test_forged_image_wordlist_claim_fails_closed(change):
    v=_citation()
    item=deepcopy(v.sources[0])
    if change=='wrong_word':item['unit_vocab_row']['word']='unrelated'
    if change=='wrong_block':item['unit_vocab_row']['block']='untrusted-block'
    if change=='wrong_grade':item['grade']=8
    if change=='wrong_unit':item['unit_number']=2
    if change=='wrong_excerpt':item['excerpt']='unrelated text'
    if change=='wrong_graph':item['source_graph']='urn:alphamini:kb-v3:source:'+'f'*64
    from dataclasses import replace
    changed=replace(v,sources=[item])
    assert guard_rag_result(changed,grade=7,unit=1).status=='insufficient_evidence'

@pytest.mark.parametrize('kb,rag',[(False,True),(True,False),(True,True)])
def test_source_checked_extra_word_retrievable_in_all_chat_modes(kb,rag,tmp_path,monkeypatch):
    from src.web import db
    from src.web.app import app
    from fastapi.testclient import TestClient
    monkeypatch.setattr(db,'DEFAULT_DB_PATH',tmp_path/'chat.sqlite')
    with TestClient(app) as client:
        reply=client.post('/api/chat',json={
            'question':'Từ belong to trong Unit 1 lớp 7 nghĩa là gì?',
            'session_id':f'qa-checked-{kb}-{rag}',
            'grade_scope':7,'unit_scope':1,'kb_enabled':kb,
            'rag_enabled':rag,'ollama_enabled':False,'use_qwen3':False,
        })
    assert reply.status_code==200,reply.text
    result=reply.json()
    assert not result['error'],result
    assert 'thuộc về' in result['answer_text']
    assert result['evidence']
    assert all(str((e.get('raw') or {}).get('grade'))=='7' for e in result['evidence'])
