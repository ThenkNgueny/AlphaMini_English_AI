# AlphaMini English AI — Hướng dẫn hiểu và phát triển dự án

**Dành cho:** thành viên mới tiếp nhận mã nguồn, người kiểm thử, người phát triển và người nghiệm thu. **Cập nhật: 31/12/2026.** Cách khởi chạy thực tế: [SETUP_WINDOWS.md](SETUP_WINDOWS.md); bắt đầu nhanh: [README](../README.md).

## 1. Mục tiêu và ranh giới hệ thống

AlphaMini English AI là trợ lý học tiếng Anh dựa trên bộ sách **Global Success 1–12**. Dự án cung cấp giao diện hỏi đáp, tra cứu nội dung Unit/từ vựng/ngữ pháp/phát âm, dẫn chứng trang nguồn PDF, nhập tài liệu, xem Mapping, cùng Robot Chat mô phỏng hoặc kết nối Alpha Mini vật lý.

**Hệ thống không chỉ là công cụ tìm kiếm PDF**: cần hiểu câu hỏi tự nhiên tiếng Việt, tiếng Anh và câu trộn hai ngôn ngữ; hiểu câu hỏi tiếp nối; xử lý nhiều ý trong một câu; tôn trọng lớp/tập/Unit đang chọn. Nguồn xác thực là Dataset/RDF đã đối chiếu, **không phải nội dung LLM tự sinh**.

- Đường chạy mặc định: Windows, FastAPI localhost **8000**.
- Kho RDF chính: Apache Jena Fuseki **3030**, Dataset **AlphaminiEnglishAi**.
- RAG: chung một KB nguồn, một E5-small embedding 384 chiều, SQLite FTS5/BM25 + dense cosine + RRF.
- LLM Ollama Qwen3 **1.7B**: tùy chọn để diễn đạt/hiểu câu, không được tạo ra fact hay IPA không có nguồn.
- Robot vật lý: tích hợp qua SDK, worker, BLE, ASR và TTS, không bắt buộc để chạy Web mô phỏng.

## 2. Sơ đồ kiến trúc

~~~text
                          NGƯỜI HỌC / GIÁO VIÊN
                                   |
       +---------------------------+-------------------------+
       |                           |                         |
   Chat NLP                   Robot Chat                Web quản trị
   (/chat)                    (/robot/chat)              (/upload,/mapping)
       |                           |                         |
       +--------------------- FastAPI 8000 ------------------+
                                   |
                      Hiểu ý định + session/scope
                      (lớp / tập / Unit / nguồn)
                                   |
             +---------------------+-----------------+
             |                                       |
      KB Retrieval                                RAG Retrieval
    SPARQL / Fuseki                          SourceBlock từ Dataset
     RDF / Ontology                         E5 + SQLite FTS5 / RRF
             |                                       |
             +---------------+-----------------------+
                             |
                   Kiểm tra chứng cứ nguồn
                    (SHA, trang PDF, Unit)
                             |
                     Grounded answer / UI
                             |
                    Robot TTS nếu được bật
~~~

### Pipeline nhập tài liệu — chỉ một đường ingest

~~~text
Global Success PDF
 → đọc/OCR + xác định metadata sách/trang
 → xử lý văn bản (cleaning / coreference / entity / relation)
    và xử lý dữ liệu cấu trúc
 → Candidate Facts
 → Canonical Assertions có provenance
 → tạo RDF
 → kiểm tra SHACL
 → staging / review / publish có kiểm soát
 → Fuseki + Dataset/SourceBlock
 → RAG xây index từ Dataset được xác minh
~~~

**Không tạo pipeline OCR/PDF thứ hai cho RAG** và không viết thẳng vào Fuseki production chỉ vì một câu truy vấn thiếu dữ liệu. RDF sai provenance/SHACL phải bị chặn/đưa vào review.

## 3. Nguồn dữ liệu và thứ tự ưu tiên

| Nhóm | Vai trò | Đường dẫn |
| --- | --- | --- |
| Official source registry | Định danh 16 sách/Dataset theo SHA | data/collections/official_sources.json |
| Dataset/SourceBlock | Tài liệu nguồn và trang, đơn vị dẫn chứng | data/datasets/ |
| Canonical assertions | Fact chuẩn hóa | data/canonical/ |
| RDF | Biểu diễn knowledge graph | data/rdf/ |
| Unit profiles | Metadata học tập theo Unit | data/working/unit_profiles_v1/ |
| Fuseki | RDF thực thi SPARQL | /AlphaminiEnglishAi trên 3030 |
| OWL/SHACL | Quy tắc cấu trúc và validation | ontology/education.ttl, ontology/education_shapes.ttl |
| Revision hoạt động | Nguồn runtime chung KB/RAG | data/unified/active.json → data/unified/revisions/<revision>/datasets, rag, canonical, manifest.json |
| RAG index | Tìm bằng E5 + lexical | revision hoạt động (fallback data/rag/kb/) |
| Học liệu bổ sung | OCR, từ vựng, ngữ pháp, bài tập và đáp án | data/reviewed/, data/working/, chứng cứ data/reports/ |
| Embedding model | E5 multilingual-small, 384 chiều | data/models/semantic-e5/ |
| Model & KB bàn giao | Tải offline khi chuyển máy | [Google Drive dự án](https://drive.google.com/drive/folders/1Cl9AUhzvFSEK4__fg04MELzdii9F5UIZ?usp=sharing) |

Thông tin sách lớp 1–12 có thể trùng tên Unit/từ vựng; **không suy ra lớp từ từ khóa đơn lẻ**. Sau khi học sinh khóa lớp, câu hỏi về lớp khác phải làm rõ trước khi đổi scope. Không lấy dữ liệu từ lớp khác để đủ câu trả lời. Trích dẫn đúng nguồn PDF, phân biệt số trang PDF và số trang in nếu hai số lệch.

**Độ đầy đủ dữ liệu không đồng nghĩa độ đúng đã nghiệm thu:** Dataset/OCR/Wordlist có thể có trường chưa được giáo viên duyệt. Khi thiếu bằng chứng, hiển thị phần thiếu hoặc yêu cầu xác minh thay vì tự bịa nghĩa, IPA hay ví dụ từ sách.

## 4. Các module nên đọc theo thứ tự

| Vị trí | Trách nhiệm chính |
| --- | --- |
| src/web/app.py | FastAPI khởi tạo, routes, health |
| src/web/routes_chat.py | Endpoint Chat và chọn chế độ KB/RAG |
| src/web/routes_robot.py | API Robot Chat, voice preview, chat/SDK |
| src/web/routes_upload.py | Nhập tài liệu qua Web |
| src/web/routes_mapping.py | Truy vấn và trình bày mapping |
| src/web/templates/ và src/web/static/ | HTML, CSS, JavaScript của UI |
| src/question_answering/ | Phân tích yêu cầu, chọn và ghép câu trả lời có nguồn |
| src/kb/ | Dữ liệu và truy xuất KB, kiểm soát công bố |
| src/ingestion/ | Đọc PDF/OCR và chuẩn hóa đầu vào |
| src/canonical/, src/structure/ | Fact và dữ liệu có cấu trúc |
| src/ontology/ và ontology/ | OWL, SHACL, rule/graph |
| src/rag/ | E5, FTS5, adapter truy xuất Dataset nguồn |
| src/robot/service.py | Hội thoại và kết nối Robot Alpha Mini |
| src/robot/multilingual_asr_service.py | Whisper Small auto detect Việt/Anh |
| config/ | Cấu hình Web, QA, RAG, Fuseki, LLM, Robot |
| scripts/ | Launcher, đồng bộ dữ liệu, QA, backup/validation |
| tests/ | Unit, integration, regression và smoke tests |
| docs/ | Tài liệu kiến trúc, triển khai và nhật ký xử lý lỗi |

Bắt đầu code theo một tính năng: **route → phần xử lý nghiệp vụ → nguồn Dataset/Fuseki → renderer → tests**. Đừng sửa UI hoặc nguồn dữ liệu khi chưa xác định nguyên nhân từ API/logic.

## 5. Các tính năng cụ thể

### 5.1 Chat NLP

- Nhận câu hỏi tiếng Việt, English, song ngữ và nhiều ý trong cùng câu; không hard-code câu trả lời theo Unit mẫu.
- KB-only: lấy fact có cấu trúc từ nguồn đã xác minh.
- RAG-only: tìm theo nội dung SourceBlock có metadata và từ/chứng cứ.
- KB + RAG: phối hợp theo phạm vi câu hỏi, nguồn phải nhất quán.
- Nếu câu hỏi yêu cầu 3 ví dụ, 2 mẫu câu, cách phát âm và số trang, câu trả lời phải đáp ứng đủ các phần **khi có nguồn**, hoặc nói rõ phần chưa chứng minh được.
- Không bịa citation, không tự chuyển lớp, không xóa tin nhắn đang soạn khi gọi API lỗi.
- Lịch sử hội thoại lưu qua backend Web/SQLite tùy đường chat; không nhầm Robot Chat với Global Chat.

### 5.2 Upload và Mapping

- **Upload:** PDF đi qua ingest, nhận diện sách/trang, tách dữ liệu, tạo fact/RDF qua validation; cần chống trùng bản/trang, giữ metadata.
- **Mapping:** hiển thị và kiểm tra các thực thể, quan hệ, SourceBlock; dữ liệu có thể được đối chiếu với Ontology/SHACL.
- Chỉ publish khi qua gate; không tự chuyển dữ liệu trong workspace thử sang Fuseki production.

### 5.3 Robot Chat, mô phỏng và Voice

- **Mô phỏng:** không bắt buộc robot kết nối; giữ khung chat và ô nhập, micro/tình trạng nghe là thành phần nội tuyến; có thể dùng loa máy tính cho TTS thử nghiệm.
- **Robot vật lý:** dùng worker SDK/BLE, nhận PCM, Whisper Small, gửi QA vào hội thoại, truyền câu trả lời TTS; PIN bảo vệ thao tác với thiết bị thật theo cấu hình.
- **“Hello Mini”** kích hoạt một lần cho phiên đang nghe; vòng lặp nghe/QA/TTS/tiếp tục nghe chỉ dừng khi người dùng thao tác Dừng.
- ASR auto detect Việt–Anh, transcript gốc cần được bảo toàn. Nếu không đủ độ tin cậy thì giữ bản nháp để người dùng kiểm tra, không tự đưa từ khác vào câu.
- Kiểm thử 20 lượt voice mô phỏng chứng minh state/session/history ở mức phần mềm; **không chứng minh micro/loa vật lý hoặc âm thanh phát ra đúng**.

Các tệp quan trọng của phần giao diện voice: src/web/static/js/robot-chat.js, src/web/static/js/robot-chat-voice-ui.js, src/web/static/js/robot-tts-simulator.js và src/web/static/css/robot-voice-inline-continuous.css.

### 5.4 Học liệu theo Unit, ôn tập và phát âm

- Unit: chủ đề, từ vựng (nghĩa/IPA), mẫu câu, ngữ pháp, các phần và bài tập văn bản. Bài cần ảnh/âm thanh không biến thành bài văn bản.
- Hội thoại chia người nói; trắc nghiệm tách lựa chọn; nối, điền, chia động từ và viết có yêu cầu rõ; đáp án có căn cứ ở cuối bài. Bài mở không có một đáp án duy nhất.
- Mỗi từ vựng hoặc Track có điều khiển nghe riêng; đọc nội dung đã chọn bằng TTS, không cần MP3.
- Luyện phát âm: nghe mẫu, học sinh nói, nhận dạng và phản hồi. ASR nhận đúng lời không đồng nghĩa đánh giá đủ từng âm vị; cần nghiệm thu phần cứng riêng.
- Ôn tập và trò chơi tại /review, /review/quiz, /review/game.

## 6. Phát triển tính năng đúng cách

1. Xác định hành vi người dùng, phạm vi lớp/Unit và bằng chứng cần có.
2. Tìm route hiện có, lần theo module nghiệp vụ và cấu hình; tránh thêm route hoặc pipeline thứ hai nếu có thể mở rộng code cũ.
3. Xử lý tổng quát theo intent, source identity và evidence; **không hard-code một từ, một Unit hay một câu tiếng Việt để chỉ cho test PASS**.
4. Nếu tạo/chỉnh sửa fact, phải truy về nguồn (SHA/PDF page/SourceBlock), chạy kiểm tra logic/SHACL và xét ảnh hưởng đến các lớp khác.
5. Giữ giao diện hiện hữu trừ khi có yêu cầu đổi; không để overlay chặn chat, không xóa lịch sử hoặc đưa kỹ thuật nội bộ lên giao diện học sinh.
6. Viết test cho ca đúng, ca thiếu dữ liệu, ca song ngữ, ca nhiều ngữ cảnh, ca lớp khác, mất kết nối và lặp lại lượt hỏi; kiểm tra API rồi UI.
7. Chỉ sau khi backup và QA đạt mới cân nhắc publish/merge. Không trộn Gold chưa được duyệt với bộ dữ liệu production.

## 7. Kiểm thử tối thiểu trước bàn giao

**Các lệnh chạy tại thư mục repo khi đã cài .venv:**

~~~powershell
# Kiểm tra Web hiện tại, không mở Web thứ hai
.\.venv\Scripts\python.exe -m scripts.start_web --check
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/fuseki/status

# Bộ kiểm tra Voice và hội thoại (không thay kiểm thử robot vật lý)
.\.venv\Scripts\python.exe -m pytest tests\test_robot_natural_followup_20261229.py -q
.\.venv\Scripts\python.exe -m pytest tests\test_robot_bilingual_conversation_preview_20261229.py -q
node scripts\qa_robot_browser_continuous_voice_20261229.js

# Kiểm tra nguồn/lớp và ontology theo script đang có
.\.venv\Scripts\python.exe -m pytest tests/test_coursework_student_formats_all_20261231.py tests/test_full_unit_dossier_20261230.py -q
.\.venv\Scripts\python.exe -m scripts.verify_ontology
~~~

Khi yêu cầu nghiệm thu chất lượng học liệu, **bắt buộc** có các câu QA độc lập do người kiểm tra đối chiếu với PDF thực tế, theo lớp/tập/Unit và số trang. Chỉ đếm test pass không chứng minh nội dung tiếng Anh sư phạm đã chính xác.

**Cần báo cáo rõ:** tình trạng Web, Fuseki, E5 index, OCR, Wordlist, Chat KB/RAG, robot mô phỏng và robot thật; ghi riêng các phần chưa được kiểm tra/duyệt. Không gộp kết quả giả lập thành xác nhận phần cứng.

## 8. Vận hành và xử lý sự cố

- **Web lỗi:** đọc terminal của scripts/dev_web.ps1 hoặc log .runtime/web_start.err.log; kiểm tra cổng 8000.
- **KB thiếu:** kiểm tra /AlphaminiEnglishAi, named graphs, manifest 16 nguồn và bản backup, không tự tạo lời giải.
- **RAG lỗi:** kiểm tra E5 model 384 chiều, source SHA, index cũ và cấu hình config/rag.yaml.
- **Voice lỗi:** xác định lỗi ở browser permission → PCM → Whisper → QA → TTS; không sửa transcript bằng regex hard-code theo bài.
- **Robot offline:** vẫn có thể dùng mô phỏng; không tuyên bố phần cứng đã nghiệm thu.
- **Windows port:** xác minh chủ sở hữu PID trước khi dừng; không kill tiến trình khác chỉ vì trùng cổng.
- **Data safety:** sao lưu trước phục hồi Fuseki/index; không công bố OCR/Wordlist chưa duyệt; giữ dữ liệu lớn và khóa bí mật ngoài Git.

## 9. Tài liệu tham chiếu sâu

- [Cài đặt đầy đủ / sao lưu / khắc phục lỗi](SETUP_WINDOWS.md).
- [Hướng dẫn sử dụng Web và Robot](USER_GUIDE.md).
- [Cấu hình E5/RAG](../AlphaMini_English_AI/config/rag.yaml).
- [Cấu hình Fuseki và SHACL](../AlphaMini_English_AI/config/fuseki.yaml).
- [Cài đặt robot, SDK và ASR](SETUP_WINDOWS.md#8-robot-thật-và-micro--loa).

Các báo cáo trong docs/ với ngày cũ là **lịch sử tiến độ**, không mặc nhiên phản ánh trạng thái mới nhất của tất cả module. Khi chỉnh sửa sản phẩm, đối chiếu source code và test thực tế.
