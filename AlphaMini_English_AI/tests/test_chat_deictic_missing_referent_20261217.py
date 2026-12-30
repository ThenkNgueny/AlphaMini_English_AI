"""No evidence for an unresolved word demonstrative on normal Chat NLP."""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from src.web import db
from src.web.app import app

@pytest.mark.parametrize('q',[
  'Nó có nghĩa gì?', 'Đọc từ ấy như thế nào?',
  'Từ vừa nói có nghĩa gì?', 'Cho biết nghĩa của từ này?',
  'Từ ấy dùng như thế nào?', 'Giải thích thêm về nó.',
])
def test_no_lexical_referent_must_clarify_without_unrelated_rag_sources(q, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    with TestClient(app) as c:
        response=c.post('/api/chat',json={
          'question':q,'session_id':'qa-deictic-'+uuid4().hex,
          'grade_scope':4,'unit_scope':11,'kb_enabled':True,
          'rag_enabled':True,'ollama_enabled':False,'use_qwen3':False,
        })
    assert response.status_code==200,response.text
    obj=response.json()
    assert obj['intent']=='CLARIFICATION_NEEDED'
    assert not obj['evidence'],obj['answer_text']
    assert 'từ nào' in obj['answer_text']
