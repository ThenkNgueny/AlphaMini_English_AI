"""Robot Chat simulator can ask grammar definition in all source modes."""
import pytest
from fastapi.testclient import TestClient
from src.robot import education_client
from src.web import routes_robot,db
from src.web.app import app

@pytest.mark.parametrize('kb,rag',[(True,False),(False,True),(True,True)])
def test_robot_direct_source_grammar_three_modes(tmp_path,monkeypatch,kb,rag):
    monkeypatch.setattr(db,'DEFAULT_DB_PATH',tmp_path/'robot.sqlite')
    monkeypatch.setattr(routes_robot.s,'start_runtime',lambda:None)
    monkeypatch.setattr(routes_robot.s,'_education_busy',lambda _id:False)
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,'_education_session',lambda _id:session)
    with TestClient(app,base_url='http://127.0.0.1:8000',
                    client=('127.0.0.1',50100)) as client:
        response=client.post('/api/robot/education/configure',json={
            'robot_id':'web','grade_scope':6,'unit_scope':7,
            'kb_enabled':kb,'rag_enabled':rag,'ollama_enabled':False})
        assert response.status_code==200,response.text
        reply=client.post('/api/robot/education/chat',json={
            'robot_id':'web','question':'Câu ghép là gì?','speak':False})
    assert reply.status_code==200,reply.text
    result=reply.json()
    assert result['route']=='source_bound_grammar_explanation',result
    assert '**Cấu trúc:**' in result['answer_text']
    assert 'but' in result['answer_text']
    assert result['evidence']
    assert result['coverage']['teacher_gold_approved'] is False
