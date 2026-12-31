# AlphaMini English AI

**Trợ lý học Tiếng Anh Global Success lớp 1–12** kết hợp Knowledge Base (RDF/OWL/SHACL), Apache Jena Fuseki, RAG E5, Chat NLP và Robot Alpha Mini. Chạy trên **Windows, localhost**; có chế độ mô phỏng để không cần robot thật.

**Đọc theo thứ tự:** [README](README.md) → [Cài đặt từ máy mới](docs/SETUP_WINDOWS.md) → [Kiến trúc và phát triển](docs/PROJECT_GUIDE.md).

## 1. Các chức năng và địa chỉ

| Chức năng | URL (sau khi chạy Web) | Nội dung |
| --- | --- | --- |
| Tổng quan | http://127.0.0.1:8000/ | Điều hướng |
| Chat NLP | http://127.0.0.1:8000/chat | Hỏi đáp KB/RAG, bằng chứng PDF |
| Robot Chat | http://127.0.0.1:8000/robot/chat | Robot mô phỏng và robot thật |
| Upload | http://127.0.0.1:8000/upload | Ingest PDF vào KB |
| Mapping | http://127.0.0.1:8000/mapping | RDF và nguồn dữ liệu |
| Trạng thái | http://127.0.0.1:8000/status | Chẩn đoán |
| API Swagger | http://127.0.0.1:8000/api/docs | Tài liệu API |

**Chốt kiến trúc:** một Web trên cổng **8000**; một Dataset Fuseki chính **AlphaminiEnglishAi** trên cổng **3030**; một pipeline ingest PDF; RAG sử dụng lại dữ liệu nguồn từ KB, không tạo kho ingest PDF riêng.

## 2. Tải AI model và kho tri thức

**[Google Drive — AI model và kho tri thức của dự án](https://drive.google.com/drive/folders/1Cl9AUhzvFSEK4__fg04MELzdii9F5UIZ?usp=sharing)**

Tải các gói được chia sẻ rồi giải nén. **Đối chiếu tên và cấu trúc thực tế trước khi chép**: danh mục bên trong Drive chưa được xác minh trong lần cập nhật tài liệu này.

| Thành phần | Vị trí khôi phục / kiểm tra |
| --- | --- |
| Danh mục 16 nguồn sách lớp 1–12 | data/collections/official_sources.json |
| Dữ liệu KB, SourceBlock, RDF | data/datasets/, data/canonical/, data/rdf/, data/working/unit_profiles_v1/ |
| Chỉ mục RAG | data/rag/kb/ |
| Model E5 multilingual-small | data/models/semantic-e5/ |
| Database Apache Jena Fuseki | Dataset AlphaminiEnglishAi trong run/databases của bản Fuseki tương ứng |
| Model Qwen3 (Ollama) | Ollama phải nhận model qwen3:1.7b qua lệnh ollama list |
| Model nhận dạng tiếng nói Whisper Small | Theo đường dẫn model_dir trong config/robot/asr_runtime.json |

**Git không chứa đầy đủ dữ liệu/model/runtime.** Các bản cập nhật dữ liệu (bao gồm bài tập, đáp án và đối chiếu OCR) cần khôi phục từ gói kho tri thức mới nhất; mã nguồn mới không tự thay thế gói dữ liệu. Clone repo chỉ có code sẽ không đủ để trả lời câu hỏi SGK. Không ghi đè database Fuseki khi đang chạy, không đổi tên Dataset, không xóa dữ liệu vì bị Git ignore. Hướng dẫn restore an toàn: [docs/SETUP_WINDOWS.md](docs/SETUP_WINDOWS.md).

## 3. Cài đặt từ máy mới (Windows)

**Cần:** Windows 10/11, PowerShell, Git, Python 3.13.x (máy phát triển dùng 3.13.2), **Java 21**, **Fuseki 6.1.0**, Ollama (nếu cần chế độ Qwen3), đủ dung lượng lưu model/dataset.

**Bước 1 — lấy mã nguồn và tạo Python venv:**

~~~powershell
git clone https://github.com/ThenkNgueny/AlphaMini_English_AI.git
cd AlphaMini_English_AI\AlphaMini_English_AI
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install fastapi uvicorn pydantic python-multipart rdflib pyshacl pymupdf PyYAML requests httpx pytest
~~~

Đây là **thư viện Web/KB cơ bản, chưa phải lockfile đầy đủ**. Dự án hiện chưa cung cấp một lockfile thống nhất cho tất cả Web/KB/RAG. Môi trường Robot và ASR có lockfile riêng trong config/robot/.

**Bước 2 — chuẩn bị E5:**

~~~powershell
.\scripts\setup_e5_local.ps1 -Stage install
# Nếu chưa tải E5 từ Google Drive và muốn dùng Hugging Face:
# .\scripts\setup_e5_local.ps1 -Stage model
.\scripts\setup_e5_local.ps1 -Stage verify
~~~

Script E5 sử dụng model trong data/models/semantic-e5/ (384 chiều). Nếu bước cài thư viện gặp lỗi tương thích phiên bản, xem [hướng dẫn thiết lập](docs/SETUP_WINDOWS.md).

**Bước 3 — phục hồi dữ liệu từ Drive, cài Fuseki và kiểm tra:**

~~~powershell
Invoke-WebRequest 'http://127.0.0.1:3030/$/ping' -UseBasicParsing
Invoke-RestMethod 'http://127.0.0.1:3030/$/datasets'
~~~

Trong danh sách phải có **/AlphaminiEnglishAi**. Chỉ thấy HTTP 200 **không có nghĩa** dữ liệu 16 nguồn đã đầy đủ.

**Bước 4 — Ollama và Qwen3 cho cấu hình đầy đủ:**

~~~powershell
# Nếu máy chưa có model, cần kết nối mạng:
ollama pull qwen3:1.7b
ollama list
Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
~~~

Nếu đã khôi phục model hợp lệ từ bản sao Ollama, không cần tải lại; **không chép các tệp model tùy ý vào cấu trúc nội bộ Ollama**.

**Bước 5 — mở Web:**

~~~powershell
.\scripts\dev_web.ps1
# Hoặc chạy không bật tự reload:
# .\.venv\Scripts\python.exe -m scripts.start_web
~~~

Mở **http://127.0.0.1:8000/**. Script dev_web chỉ chạy Web + cấu hình E5, **không tự bật Fuseki/Ollama**. Để chạy launcher tích hợp sau khi đã cấu hình các đường dẫn phụ thuộc máy:

~~~powershell
.\scripts\start_all.ps1 -SimulatorOnly
# Không dùng -SimulatorOnly nếu muốn khởi động cả robot vật lý đã cấu hình.
~~~

**Cảnh báo:** scripts/start_dependencies.ps1 hiện dùng đường dẫn Fuseki/Java cố định của máy phát triển; config/llm/qwen3_1_7b.json có đường dẫn lưu Ollama riêng. Không chạy launcher tích hợp trên máy mới trước khi đối chiếu đường dẫn. Chi tiết: [docs/SETUP_WINDOWS.md](docs/SETUP_WINDOWS.md#3-cấu-hình-đường-dẫn-phụ-thuộc-máy).

## 4. Kiểm tra và sửa lỗi nhanh

~~~powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/fuseki/status
Invoke-RestMethod http://127.0.0.1:8000/api/rag/status
.\.venv\Scripts\python.exe -m scripts.start_web --check
~~~

Nếu Web chạy nhưng Chat thiếu dữ liệu, kiểm tra Fuseki /AlphaminiEnglishAi, 16 nguồn trong official_sources.json, Dataset và E5 index trước khi nghi ngờ AI. Nếu trình duyệt chưa thấy giao diện mới, nhấn **Ctrl+F5**. Dừng Web chạy trong terminal bằng **Ctrl+C** (không tự dừng Fuseki/Ollama).

## 5. Mô phỏng, robot thật và voice

- **Mô phỏng:** vào /robot/chat → chọn Mô phỏng Alpha Mini; có thể dùng mic/loa máy tính nếu cho phép truy cập.
- **Robot thật:** cần mạng LAN, SDK/worker riêng, Whisper Small, cấu hình audio và kết nối robot bằng tay. Xem [docs/SETUP_WINDOWS.md](docs/SETUP_WINDOWS.md#8-robot-thật-và-micro--loa).
- **Hội thoại voice:** “Hello Mini” → nghe Việt/Anh → hỏi đáp → TTS → nghe tiếp cho đến **Dừng nghe**; bản nghe không chắc chắn được giữ để xác nhận.
- **Giới hạn:** mô phỏng 20 lượt và phản hồi SDK không chứng minh micro/loa robot thật hoạt động chính xác.

## 6. Luồng xử lý

~~~text
PDF Global Success → OCR / trích xuất cấu trúc → Candidate facts
 → Canonical Assertions → SHACL → RDF → Fuseki
                       ↘ Dataset/SourceBlock → E5 + FTS5/BM25 (RAG)
Người dùng → Web/Robot → NLU + phạm vi lớp/tập/Unit
 → KB/RAG → xác minh nguồn & trang PDF → câu trả lời → TTS (nếu bật)
~~~

**Tài liệu dành cho người tiếp nhận:** [Kiến trúc, module, dữ liệu và quy tắc phát triển](docs/PROJECT_GUIDE.md); [Cài đặt, khôi phục, vận hành, kiểm thử](docs/SETUP_WINDOWS.md). Các tài liệu lịch sử trong docs/ giữ để tra cứu nhưng không thay thế hai hướng dẫn này.

**An toàn:** không commit dữ liệu có bản quyền, model, database production, token, PIN hoặc cache; không tự publish RDF vào Fuseki production khi chưa có kiểm tra nguồn/SHACL và backup.
