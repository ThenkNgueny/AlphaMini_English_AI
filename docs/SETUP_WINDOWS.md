# Cài đặt & vận hành AlphaMini trên Windows

**Dành cho:** người nhận source hoặc chạy dự án trên máy mới. Cập nhật: **31/12/2026**. Nếu chỉ cần hiểu chương trình, đọc [PROJECT_GUIDE.md](PROJECT_GUIDE.md); nếu muốn mở nhanh, quay về [README](../README.md).

## 1. Sơ đồ dịch vụ

| Dịch vụ | Cổng mặc định | Vai trò | Bắt buộc |
| --- | --- | --- | --- |
| FastAPI/Chat/Robot UI | 8000 | Web và REST API | Có |
| Apache Jena Fuseki | 3030 | Dataset chính /AlphaminiEnglishAi | Có cho KB có dữ liệu |
| Ollama | 11434 | Qwen3 1.7B tùy chọn | Với launcher tích hợp / chế độ dùng Qwen |
| Worker Alpha Mini | 8770 | Kết nối robot thật | Không nếu mô phỏng |
| BLE bridge | 8766 | Điều khiển kết nối robot | Không nếu mô phỏng |
| Whisper ASR robot | 8798 | Thu âm từ robot qua LAN | Không nếu mô phỏng |
| Whisper preview cục bộ | 8799 | Nhận dạng mic máy tính | Khi dùng voice mô phỏng |

Các dịch vụ chạy trên máy Windows triển khai; website **không cần tài khoản/phiên học tự khóa** để chat, nhưng phần điều khiển robot vật lý có thể cần xác nhận PIN theo cấu hình.

## 2. Yêu cầu & bản sao từ Drive

**Hệ điều hành:** Windows 10/11, PowerShell, Python 3.13.x, Git, Java 21, Fuseki 6.1.0. Nếu dùng Ollama: cài từ trang phân phối chính thức và kiểm tra bằng lệnh **ollama --version**. Không cần GPU để dùng E5-small CPU; Whisper Small có cấu hình CPU int8, nhưng hiệu năng tùy máy.

**Nguồn bàn giao model & kho tri thức:** [Google Drive của dự án](https://drive.google.com/drive/folders/1Cl9AUhzvFSEK4__fg04MELzdii9F5UIZ?usp=sharing).

Thứ tự khôi phục an toàn: tải gói → kiểm tra dung lượng/giải nén → đối chiếu thư mục thực tế với bảng dưới → tắt dịch vụ liên quan → sao lưu đích → chép **đúng thư mục** → kiểm tra bằng lệnh read-only. **Chưa xác minh danh sách file trong Drive**: không tự giả định có đủ bản backup Fuseki, model và chỉ mục; nếu thiếu phải yêu cầu người bàn giao cung cấp đúng bản.

| Dữ liệu | Đích | Ghi chú |
| --- | --- | --- |
| Source manifest | data/collections/official_sources.json | 16 nguồn Global Success lớp 1–12; kiểm tra ID/SHA |
| Dataset được sinh từ PDF | data/datasets/ | Bảo toàn dataset ID, page metadata |
| Canonical KB | data/canonical/ | Không xóa hoặc tự tạo lại khi chưa có nguồn |
| RDF source | data/rdf/ | Truy vết đồ thị nguồn |
| Learning profile | data/working/unit_profiles_v1/ | Theo Unit |
| RAG E5 index | data/rag/kb/ | Phải khớp Dataset và model |
| E5 model | data/models/semantic-e5/ | intfloat/multilingual-e5-small, embedding 384 |
| Whisper Small | Đích từ config/robot/asr_runtime.json | Bắt buộc đúng snapshot/revision, kiểm tra hash khi có |
| Fuseki TDB2 | run/databases/AlphaminiEnglishAi | Chỉ restore offline với phiên bản định dạng tương thích |
| Ollama | Model qwen3:1.7b trong registry Ollama | Kiểm tra bằng ollama list, không chép trực tiếp blob vào mục bất kỳ |

Tệp PDF gốc không nhất thiết nằm trong runtime Chat Dataset-only, nhưng cần giữ bản sao hợp lệ để kiểm tra OCR/trang và nhập lại PDF. **Không phát tán nội dung sách nếu không có quyền sử dụng.**

### Bản dữ liệu đang phục vụ (bắt buộc để tái hiện kết quả mới nhất)

- Giữ nguyên data/unified/active.json cùng thư mục mà pointer trỏ tới trong data/unified/revisions/. Revision có manifest.json, datasets/, canonical/, rag/, RDF/SHACL liên quan. Không đổi revision hoặc sửa pointer bằng tay.
- Khôi phục data/collections/official_sources.json, data/canonical/, data/datasets/, data/rdf/ và PDF gốc theo SHA. Giữ dữ liệu nguồn để đối chiếu; revision đang hoạt động dùng chung cho KB/RAG.
- Khôi phục data/reviewed/, data/working/, data/reference/ và các chứng cứ OCR được tham chiếu trong data/reports/ (đặc biệt ocr_independent_v1/ và ocr_full_visual_v1/ nếu có). Các tệp coursework_student_layout_v1.json, coursework_machine_spacing_v1.json, coursework_visual_line_review_v1.json, coursework_content_enrichment_v1.json, coursework_answer_keys_v1/derived_keys.json và coursework_text_catalog_v1.json phải khớp phiên bản nguồn. Code mới không tự khôi phục các sửa đổi học liệu.
- Backup Fuseki cần đúng Dataset AlphaminiEnglishAi và đồng bộ revision. Không ghi đè TDB2 đang mở.
- Danh mục bên trong Drive chưa được xác minh; kiểm tra đủ tệp trước khi bàn giao. Không mặc định Drive có SDK, Whisper hoặc dữ liệu mới nhất.

Kiểm tra pointer, không ghi dữ liệu:

~~~powershell
.\.venv\Scripts\python.exe -c "from src.data_source import active_root, datasets_root, rag_root_for; print(active_root()); print(datasets_root()); print(rag_root_for())"
~~~

Nếu active_root() là None, runtime có thể dùng Dataset gốc, không phải revision bàn giao mới nhất.

## 3. Cấu hình đường dẫn phụ thuộc máy

**Điểm dễ gây lỗi nhất khi chuyển máy:** các launcher hiện chưa hoàn toàn portable.

- **scripts/start_dependencies.ps1** hiện tham chiếu Fuseki ở **D:\DuAn\apache-jena-fuseki-6.1.0**, sử dụng Java **C:\Program Files\Java\jdk-21\bin\java.exe**, và kiểm tra có sẵn thư mục **run/databases/AlphaminiEnglishAi**. Hãy đặt đúng đường dẫn này **hoặc điều chỉnh đường dẫn trong script cho máy của bạn trước khi chạy**.
- **config/llm/qwen3_1_7b.json** cấu hình model Qwen3:1.7b và **model_storage** theo máy phát triển. Điều chỉnh cấu hình hoặc chuẩn bị vị trí Ollama tương ứng; muốn Ollama nhận model, dùng registry/API đúng cách.
- **config/rag.yaml** trỏ tới data/models/semantic-e5 và data/rag/kb; không đổi sang model khác khi chưa tái tạo index.
- **config/fuseki.yaml** quy định Dataset **AlphaminiEnglishAi** (phân biệt chữ hoa/thường). Không tạo thêm Dataset cho từng lớp.

Khi chạy một **máy hoàn toàn mới**, nên tự khởi động và kiểm tra Fuseki + Ollama trước, rồi chạy **scripts/dev_web.ps1**, thay vì chạy ngay scripts/start_all.ps1. Điều này giúp tách lỗi phụ thuộc máy khỏi lỗi ứng dụng.

## 4. Tạo môi trường Python cho Web/KB/RAG

Tại thư mục repo mới clone:

~~~powershell
git clone https://github.com/ThenkNgueny/AlphaMini_English_AI.git
cd AlphaMini_English_AI\AlphaMini_English_AI
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-web.txt
~~~

**Chưa có lockfile tổng cho core.** Đây là danh sách phụ thuộc chính rút từ code/môi trường, không phải cam kết tất cả tính năng đã tái lập trên máy mới. Môi trường được kiểm tra tại dự án có FastAPI 0.133.1, Uvicorn 0.41.0, RDFLib 7.6.0, pySHACL 0.40.1, PyMuPDF 1.28.2 và Python 3.13.2; nếu kết hợp phiên bản khác phải thử lại.

**Cài/kiểm tra E5:**

~~~powershell
.\scripts\setup_e5_local.ps1 -Stage install
# Nếu chưa có thư mục model và muốn tải lại từ Hugging Face:
# .\scripts\setup_e5_local.ps1 -Stage model
.\scripts\setup_e5_local.ps1 -Stage verify
~~~

Script tải từ Hugging Face có revision cố định, không cần chạy Stage model khi đã có model hoàn chỉnh từ nguồn bàn giao. Script Stage install có các version pin riêng; nếu kho package chưa cung cấp được, không sửa model path/index hoặc hạ phiên bản tùy tiện. Đọc [cấu hình E5/RAG](../AlphaMini_English_AI/config/rag.yaml).

Nếu muốn chạy **ingest OCR**: môi trường OCR là **.venv-ocr/** và file thư viện là **requirements-ocr.txt**. OCR không bắt buộc khi chỉ dùng các Dataset đã phục hồi; không cài OCR vào .venv chính nếu không cần.

### OCR khi cần nhập PDF mới

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt
py -3.13 -m venv .venv-ocr
.\.venv-ocr\Scripts\python.exe -m pip install rapidocr_onnxruntime==1.2.3 onnxruntime==1.30.0 numpy==2.5.3 opencv-python==5.0.0.93 Pillow PyYAML pyclipper shapely six
~~~

OCR dùng venv riêng theo requirements-ocr.txt; không cài PaddleOCR vào Python 3.13 Windows. Nếu chỉ dùng kho đã bàn giao thì không phải OCR lại toàn bộ sách.

## 5. Khởi động và khôi phục Fuseki

Cài Java 21 và Apache Jena Fuseki 6.1.0. Khôi phục backup database khi Fuseki **đã dừng hẳn**. Nếu chỉ có RDF Turtle/N-Quads mà không có backup TDB2, cần phương án import/khôi phục riêng và đối chiếu graph/SHA; **không coi một Dataset rỗng là thành công**. Giữ nguyên bản backup để rollback.

Sau khi Fuseki chạy, dùng:

~~~powershell
Invoke-WebRequest 'http://127.0.0.1:3030/$/ping' -UseBasicParsing
Invoke-RestMethod 'http://127.0.0.1:3030/$/datasets'
Invoke-RestMethod 'http://127.0.0.1:8000/api/fuseki/status'
~~~

Dòng thứ ba chỉ chạy sau khi Web đã khởi động. Kiểm tra danh sách có **/AlphaminiEnglishAi** và các named graphs nguồn trong Dataset, không nhầm với /al, /Test hay /education_kb nếu máy có nhiều Dataset lịch sử.

Không reset, xóa, nạp lại hoặc publish vào Dataset production khi chưa có bản sao lưu và xác nhận provenance/SHACL.

## 6. Ollama và model Qwen3

~~~powershell
ollama --version
ollama list
# Nếu không tìm thấy qwen3:1.7b và được phép tải qua mạng:
ollama pull qwen3:1.7b
Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
~~~

Nếu tải model từ Drive, chỉ restore bằng phương thức mà bản sao Ollama hỗ trợ; cần xác nhận **ollama list** hiển thị model. Cấu hình dự án tại config/llm/qwen3_1_7b.json. Ollama là hỗ trợ phân tích/diễn đạt, **không phải nguồn dữ kiện thay Fuseki**.

## 7. Chạy ứng dụng

**Cách dễ debug nhất:** khởi động Fuseki và Ollama riêng trước, sau đó:

~~~powershell
.\scripts\dev_web.ps1
~~~

Script dùng Python trong .venv, cấu hình E5, chạy FastAPI 8000 với Python auto-reload. Lưu Python → đợi log startup → F5; CSS/JS → Ctrl+F5.

**Không auto reload:**

~~~powershell
.\.venv\Scripts\python.exe -m scripts.start_web
# Kiểm tra status một Web đã chạy:
.\.venv\Scripts\python.exe -m scripts.start_web --check
~~~

**Launcher tích hợp:** chỉ dùng sau khi đã chỉnh các đường dẫn trong mục 3 và khôi phục mọi phần phụ thuộc:

~~~powershell
.\scripts\start_all.ps1 -SimulatorOnly   # Không chạy worker robot vật lý
# .\scripts\start_all.ps1                 # Có worker robot vật lý, cần LAN/SDK
~~~

Script start_all hiện kiểm tra **Fuseki + Qwen3 1.7B** kể cả với -SimulatorOnly; không có model Ollama sẽ báo lỗi.

**Mở thử:** http://127.0.0.1:8000/ · /chat · /robot/chat · /upload · /mapping · /status · /api/docs.

### Theo dõi Web đã chạy

~~~powershell
.\scripts\dev_all.ps1 -StatusOnly
~~~

dev_web.ps1 dùng --restart --reload; chỉ chạy khi muốn chủ động khởi động hoặc restart Web. Autoreload rồi F5 trình duyệt, không restart Fuseki/Ollama. Launcher start_all.ps1 có -ReuseWeb để giữ tiến trình Web.

## 8. Robot thật và micro / loa

Chỉ thực hiện khi cần demo Alpha Mini thật, dùng cùng mạng LAN và được cấp quyền truy cập robot. Web Chat mô phỏng không cần bước này.

~~~powershell
# Tạo hai venv RIÊNG cho robot SDK và Whisper
py -3.13 -m venv .runtime\robot\.venv
py -3.13 -m venv .runtime\robot\.asr-venv
.\.runtime\robot\.venv\Scripts\python.exe -m pip install -r config\robot\requirements-education.lock.txt
.\.runtime\robot\.asr-venv\Scripts\python.exe -m pip install -r config\robot\requirements-asr.lock.txt

# Sau khi chuẩn bị model Whisper và cấu hình LAN/audio_network.json:
.\scripts\start_robot.ps1
~~~

SDK nhà cung cấp nằm ngoài Git; nhận bản SDK được phép phân phối từ người bàn giao, đặt đúng src/robot/vendor/mini/, không chép thư viện không rõ nguồn hoặc thông tin đăng nhập. Trước khi khởi động, cần kiểm tra SDK ở **src/robot/vendor/**, model Whisper Small tại **config/robot/asr_runtime.json**, file **.runtime/robot/runtime/audio_network.json**, cấu hình đúng IP máy Windows và đúng mạng. Script có kiểm tra nghiêm ngặt và sẽ dừng nếu thiếu thành phần; **không tự chế file cấu hình IP khi chưa xác minh**. PIN chỉ áp dụng khi điều khiển robot vật lý theo cấu hình bảo vệ.

- **Web simulator:** có thể dùng micro máy tính, ASR preview (8799), TTS loa máy tính nếu máy hỗ trợ.
- **Robot thật:** micro và loa của robot, worker SDK (8770), BLE (8766), ASR (8798).
- **Luồng thoại:** Hello Mini một lần → tiếp tục nghe/hỏi đáp → chỉ dừng khi nhấn Dừng nghe. Câu nghe chưa chắc được giữ làm bản nháp để xác nhận.
- **Điều kiện nghiệm thu:** phải có robot thật trực tuyến; mô phỏng 20 lượt hoặc SDK ACK chưa xác nhận chất lượng loa vật lý.

## 9. Kiểm thử sau cài đặt

~~~powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/fuseki/status
Invoke-RestMethod http://127.0.0.1:8000/api/rag/status
.\.venv\Scripts\python.exe -m scripts.verify_ontology
.\.venv\Scripts\python.exe -m pytest tests\test_robot_natural_followup_20261229.py -q
.\.venv\Scripts\python.exe -m pytest tests/test_coursework_student_formats_all_20261231.py tests/test_full_unit_dossier_20261230.py tests/test_robot_inline_listening_20261230.py tests/test_robot_vocabulary_replay_20261230.py -q
node scripts\qa_robot_browser_continuous_voice_20261229.js
~~~

Lệnh Node cuối cần cài Node.js, chỉ là **mô phỏng kiểm thử 20 lượt**, không thay kiểm tra âm thanh thực. Nên kiểm tra thủ công trong Chat một câu lớp 4/Unit 7, câu từ vựng và câu đối chiếu PDF; xác nhận số trang đúng thay vì chỉ kiểm tra server HTTP 200.

## 10. Sửa lỗi thường gặp

| Triệu chứng | Chẩn đoán ưu tiên |
| --- | --- |
| 8000 không mở | Kiểm tra Web terminal/log .runtime/web_start.err.log, Python .venv và port 8000 |
| Fuseki 3030 không lên | Kiểm tra Java 21, đường dẫn Fuseki và backup TDB2; tuyệt đối không tạo Dataset trống để bỏ qua |
| Chat lên nhưng không có sách | Kiểm tra manifest 16 nguồn, Dataset, Fuseki named graphs, nguồn SHA và scope lớp/tập/Unit |
| RAG chưa hoạt động | Kiểm tra E5 model (384 chiều), data/rag/kb và việc index có khớp Dataset |
| Ollama/model missing | Kiểm tra ollama list và qwen3:1.7b; config/llm/qwen3_1_7b.json |
| Micro trình duyệt không hoạt động | Cấp quyền micro; dùng localhost; kiểm tra ASR preview 8799 và trạng thái trình duyệt |
| Robot không kết nối | Kiểm tra LAN, audio_network.json, SDK/Whisper venv, firewall theo từng cổng; không mở firewall bừa bãi |
| Giao diện hiện bản cũ | Ctrl+F5, kiểm tra static JS/CSS và script Web đang phục vụ |
| Ctrl+C không tắt dịch vụ khác | Ctrl+C chỉ dừng tiến trình Web foreground; Fuseki/Ollama/worker có vòng đời riêng |
| Port đang bị chiếm | Dùng Get-NetTCPConnection + Get-CimInstance để xác minh PID thuộc dịch vụ nào; không kill PID không rõ |

**Bàn giao đạt khi:** người khác có thể restore đủ 16 nguồn và model, bật Fuseki/Ollama/Web, mở 3 màn hình chính, truy vấn ra chứng cứ trang PDF, chạy smoke test, và biết rõ phần nào chưa nghiệm thu robot thật.

**Tiếp theo:** [Kiến trúc / phát triển](PROJECT_GUIDE.md) · [Hướng dẫn người dùng](USER_GUIDE.md).
