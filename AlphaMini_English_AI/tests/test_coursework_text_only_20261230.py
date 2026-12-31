import pytest
from uuid import uuid4
from test_full_book_section_reconciliation_20261230 import client
from src.question_answering.coursework_enrichment_v1 import wants_text_only

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("q,g,unit",[
 ("Lấy 3 bài tập văn bản lớp 8, không có bài nghe hoặc hình ảnh",8,None),
 ("Give me 2 text-only exercises in Grade 8 Unit 2, no listening or pictures",8,2),
])
def test_explicit_text_scope(client,mode,q,g,unit):
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=g,unit_scope=unit,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert "Chỉ lấy bài có thể làm bằng văn bản" in d["answer_text"],d
 assert "**Bản nghe bằng văn bản:**" not in d["answer_text"],d
 for r in d.get("rows",[]):
  assert r["content_lines"] and not set(r.get("missing",[])) & {"audio","image","possible_image","partner","referenced_context","task_content"},r

def test_text_request_not_implicit_listening():
 assert wants_text_only("Chỉ lấy bài có nội dung văn bản")
 assert wants_text_only("Give me text-only exercises, no listening")
 assert not wants_text_only("Lấy bài nghe lớp 3")


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_review_text_only(client,mode):
 q="Cho bài tập văn bản trong Review 1 lớp 5 tập 1, không có bài nghe"
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=5,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert "**Bản nghe bằng văn bản:**" not in d["answer_text"] and "Cần âm thanh gốc" not in d["answer_text"],d
 for r in d.get("rows",[]):
  assert r.get("action") not in ("listen","chant","sing"),r


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_word_search_text_only_answer(client,mode):
 q="Cho bài tập văn bản trang PDF 39 lớp 1 tập 1 có đáp án"
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=1,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert "pencil" in d["answer_text"].lower() and "Đáp án suy ra từ nguồn sách" in d["answer_text"],d
 assert "**Bản nghe bằng văn bản:**" not in d["answer_text"],d


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_open_written_prompt_is_not_missing_answer(client,mode):
 q="Cho các bài tập văn bản trang PDF 123 lớp 10 tập 1, có đáp án"
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=10,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert "Bài viết mở, không có một đáp án cố định." in d["answer_text"],d
 assert "negative impact of travelling" in d["answer_text"],d
