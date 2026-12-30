"""KB-only reading of curated 12-tense knowledge, without RAG source leakage."""
from fastapi.testclient import TestClient
from src.web.app import app


def test_kb_only_curated_tense_reads_fuseki_without_rag():
    with TestClient(app) as client:
        response=client.post('/api/chat',json={
            'question':'Thì hiện tại đơn',
            'kb_enabled':True, 'rag_enabled':False,
            'ollama_enabled':False, 'use_qwen3':False,
        })
    assert response.status_code==200
    actual=response.json()
    assert actual['source_mode']=='kb_only'
    assert actual['intent']=='CURATED_TENSE_FORMULAS'
    assert actual['error'] is None
    assert actual['rag_enabled'] is False
    assert 'S + do/does + not + V' in actual['answer_text']
    assert 'Không phải công thức trích nguyên văn' in actual['answer_text']
    assert not actual['evidence'], 'Curated reference must not masquerade as PDF citations'
    assert actual['kb_telemetry']['source_coverage']['textbook_verified'] is False


def test_kb_curated_tense_does_not_intercept_explicit_grade_unit():
    from src.question_answering.tense_formula_qa_v1 import requested_tense_slugs
    assert requested_tense_slugs('Thì hiện tại đơn',grade=4) is None
    assert requested_tense_slugs('Thì hiện tại đơn trong Unit 3 lớp 4') is None
