import pytest
from uuid import uuid4
from test_full_book_section_reconciliation_20261230 import client
from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.source_unit_full_dossier_v1 import is_full_dossier
QUESTION="ãy trình bày toàn bộ nội dung Unit 2, sách Tiếng Anh Global Success lớp 8, bao gồm:\n1. Tên bài, chủ đề và mục tiêu học tập.\n2. Toàn bộ từ vựng, từ loại, nghĩa tiếng Việt và phiên âm IPA.\n3. Tất cả cấu trúc ngữ pháp, công thức, cách dùng và ví dụ Anh–Việt.\n4. Các mẫu câu giao tiếp tiêu biểu và ý nghĩa.\n5. Kiến thức phát âm và ví dụ minh họa.\n6. Nội dung từng phần: Getting Started, A Closer Look 1, A Closer Look 2, Communication, Skills 1, Skills 2, Looking Back và Project.\n7. Tất cả bài tập có thể làm bằng văn bản, kèm đáp án có căn cứ và giải thích. Không lấy bài nghe hoặc bài phụ thuộc hình ảnh. Phân biệt bài viết mở với bài có đáp án cố định.\nHãy dẫn chứng trang sách cho từng phần, không bỏ sót nội dung và không lấy dữ liệu từ Unit hay lớp khác. Nếu mục nào chưa đủ dữ liệu, hãy nêu rõ mục đó."
def test_full_question_is_not_word_lookup():
 assert is_full_dossier(QUESTION) and parse_lexical_question(QUESTION) is None
 assert parse_lexical_question("Từ book có nghĩa là gì?").term=="book"
@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("locked",[False,True])
def test_screenshot_full_unit(client,mode,locked):
 d=client.post("/api/chat",json=dict(question=QUESTION,session_id=uuid4().hex,grade_scope=8,unit_scope=2 if locked else None,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 a=d["answer_text"]
 assert "unit hay" not in a.lower() and "LIFE IN THE COUNTRYSIDE" in a.upper(),d
 assert "/ə/" in a and "/ɪ/" in a and "/1/pue" not in a and "**herd** (động từ)" in a,a
 assert "**combine harvester** (cụm danh từ)" in a and "**hospitable** (tính từ)" in a,a
 assert "từ loại chưa đọc rõ từ nguồn" not in a,a
 assert "Con diều của bạn đẹp quá" in a and "Mai lái xe cẩn thận hơn tôi." in a,a
 for heading in ("Chủ đề và mục tiêu","Toàn bộ từ vựng","Ngữ pháp, công thức","Mẫu câu giao tiếp","Phát âm","Nội dung từng phần","Bài tập chỉ làm bằng văn bản", "Getting Started","A Closer Look 1","A Closer Look 2","Communication","Skills 1","Skills 2","Looking Back","Project"):
  assert heading in a,(mode,locked,heading,a)
 assert sum(line.startswith("### Bài ") for line in a.splitlines()) in (7,8),(mode,locked,a)
 assert "**Phạm vi bài tập:**" not in a and "**Dẫn chứng cuối phần:**" not in a
 assert any("Đáp án suy ra từ nguồn sách" in s for s in a.splitlines()),a
 section6=a.split("### 6. Nội dung từng phần trong Unit",1)[1].split("### 7.",1)[0]
 assert "Nghe và đọc đoạn hội thoại về cuộc sống ở nông thôn" in section6 and "Điền dạng so sánh hơn của trạng từ" in section6,section6
 assert "fromthebox" not in section6 and "Listen and read." not in section6,section6
 section7=a.split("### 7.",1)[1]
 assert "### Đáp án đối chiếu sau khi làm bài" in section7
 tasks,answers=section7.split("### Đáp án đối chiếu sau khi làm bài",1)
 assert "**Yêu cầu:**" in tasks and "**Câu hỏi / nội dung cần làm**" in tasks
 assert "Đáp án suy ra từ nguồn sách" not in tasks and "Đáp án suy ra từ nguồn sách" in answers
 assert "Lời giải biên soạn từ câu hỏi" not in answers
 assert "*Căn cứ: trang PDF" not in answers
 assert "**Bài 1 · PDF trang 21**" in answers and "### Bài 1 – Chọn đáp án (PDF trang 21)" in tasks
 assert "Phục hồi văn bản bằng AI" not in section7
 assert "herd cattle / poultry." in tasks and "People here live by catching / holding fish" in tasks,tasks
 assert "There is a huge cloud _____ as far as the eye can see." in tasks
 assert "A. surrounded" in tasks and "B. stretching" in tasks and "C. vast" in tasks
 assert "The area around the village is famous for its _____ landscape." in tasks
 assert "Read the situations and complete the sentences using the comparative forms of the adverbs in brackets." in tasks
 assert "Thiết kế áp phích" in section6 and "Trình bày áp phích trước lớp" in section6

 assert all(str(e["raw"].get("grade"))=="8" and str(e["raw"].get("unit_number"))=="2" for e in d["evidence"]),d
 print(mode,locked,len(a),len(d["evidence"]),flush=True)


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("g,u,v",[(1,1,1),(5,11,2),(10,3,1)])
def test_full_dossier_cross_grades(client,mode,g,u,v):
 q=f"Trình bày toàn bộ nội dung Unit {u} lớp {g} tập {v}: tên chủ đề, từ vựng, ngữ pháp, mẫu câu, phát âm, nội dung từng phần, bài tập văn bản và đáp án. Không lấy bài nghe."
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=g,unit_scope=u,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert "### 7. Bài tập chỉ làm bằng văn bản" in d["answer_text"],d
 assert all(str(e["raw"].get("grade"))==str(g) and str(e["raw"].get("unit_number"))==str(u) for e in d["evidence"]),d


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_english_full_unit(client,mode):
 q="Show the full content of Unit 2 Grade 8: topic, vocabulary, grammar, sentence patterns, pronunciation, all sections and text-only exercises with answer keys. No listening or pictures."
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=8,unit_scope=2,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and "### 7. Bài tập chỉ làm bằng văn bản" in d["answer_text"],d

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_robot_full_unit(client,monkeypatch,mode):
 from src.web import routes_robot
 from src.robot import education_client
 session=education_client.Session(require_lesson_scope=True)
 monkeypatch.setattr(routes_robot.s,"_education_session",lambda _:session)
 monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _:False)
 def core(path,body=None,timeout=90):
  r=client.post(path,json=body) if body is not None else client.get(path);r.raise_for_status();return r.json()
 monkeypatch.setattr(education_client,"request",core)
 core("/api/robot/education/configure",{"robot_id":"web","grade_scope":8,"unit_scope":2,"kb_enabled":mode!="rag","rag_enabled":mode!="kb","ollama_enabled":False})
 d=core("/api/robot/education/chat",dict(robot_id="web",question=QUESTION,speak=False))
 assert not d.get("error") and "### 7." in d["answer_text"] and d.get("evidence"),d
 assert d["spoken_text"] and all(x not in d["spoken_text"] for x in ("SourceBlock","Fuseki","Gold","unit hay")),d
