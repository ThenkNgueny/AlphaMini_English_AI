# AlphaMini Web — một ứng dụng, một cấu hình chính

**Ngày kiểm tra:** 21/11/2026. Web là FastAPI (không có bản Web/Workbench thứ hai).
Cổng duy nhất `http://127.0.0.1:8000/` được đọc từ `config/app.yaml`.
Phiên bản ứng dụng cũng được đọc từ `config/app.yaml`; không sửa trực tiếp
số phiên bản trong `src/web/app.py`.

## Nguồn cấu hình

| Hạng mục | Nguồn duy nhất | Kiểm tra |
| --- | --- | --- |
| Tên, phiên bản, host/port Web và KB chính | `config/app.yaml` | `src/runtime_contract.py` |
| Model E5, 384d, model path, chỉ mục và retrieval | `config/rag.yaml` | `src/rag/embedding_config.py` |
| RDF, named graph, SHACL và chính sách publish | `config/fuseki.yaml` | Hợp đồng với `config/app.yaml` |
| Luật QA, mẫu câu hỏi, SPARQL template | `config/qa.yaml` | Không chi phối công tắc KB/RAG Web |
| OCR / ingestion / structure | `config/ocr.yaml`, `config/ingestion.yaml`, `config/structure.yaml` | Chỉ dùng pipeline KB |

`ALPHAMINI_RAG_EMBEDDER=e5` là ghi đè **trong tiến trình**. HashBag
chỉ dùng rollback/test với chỉ mục tự tạo; không có Web RAG riêng và
không nạp lại PDF từ RAG.

## Luồng Web thực tế

- `src/web/app.py`: FastAPI, health/status và routers.
- `routes_upload.py` + `ingest_runner.py`: một pipeline nhận PDF → KB.
- `routes_chat.py` + `chat_rag_bridge.py`: tùy chọn KB, RAG, Ollama độc lập.
- `routes_rag.py`: E5/FTS5 search và RAG query, **chỉ đọc KB Dataset JSON**.
- `routes_mapping.py`: tìm kiếm Mapping/RDF có nguồn.
- `db.py`: SQLite Web, schema migration riêng với phiên bản ứng dụng.
- `templates/`, `static/`: giao diện người dùng.

| Giao diện/API | Địa chỉ |
| --- | --- |
| Trang chính | `http://127.0.0.1:8000/` |
| Upload | `/upload`, `POST /api/upload` |
| Chat | `/chat`, `POST /api/chat` |
| Mapping | `/mapping` |
| Health | `/health` |
| E5 trạng thái | `GET /api/rag/status` |
| RAG tìm kiếm | `POST /api/rag/search` |
| RAG QA | `POST /api/rag/query` |
| API docs | `/api/docs` |

## Khởi động từ VS Code

```powershell
cd D:\DuAn\AlphaMini_English_AI
.\scripts\dev_web.ps1
```

Đầu ra log Uvicorn hiển thị trực tiếp, Ctrl+C dừng Web. Script tự kích
hoạt E5 offline trong phạm vi dự án và chỉ khởi động một Web ở 8000.
`dev_web.ps1` bật **Auto Reload**: theo dõi thay đổi `.py` ở `src/`, `scripts/`,
tự nạp lại tiến trình FastAPI ngay sau khi lưu code; chờ log
`Application startup complete` rồi nhấn **F5** trên trình duyệt, không cần
chạy lại lệnh trong terminal ở mỗi lần sửa QA. HTML/CSS/JS có thể cần
`Ctrl+F5` để tránh cache. Auto Reload không thay thế việc khởi động lại
khi đóng terminal, thay cấu hình môi trường/model hay đồng bộ Dataset/RAG.
Các launcher khác gọi `scripts.start_web` **không có `--reload`** nên vẫn chạy
chế độ bình thường; không mở thêm Web hoặc cổng khác.
Dùng `scripts/start_alpha_qwen3.ps1` nếu cần đồng thời Qwen3; nó cũng
gọi chung `scripts.start_web --restart`, không tạo một server Web khác.

Fuseki production: `http://127.0.0.1:3030/AlphaminiEnglishAi`.
Ollama: `http://127.0.0.1:11434` (tùy chọn). Không tắt chốt bảo vệ
publish chỉ để chạy kiểm thử. Test ghi/xóa RDF chỉ được phép ở một
Fuseki **riêng biệt và dùng dữ liệu có thể bỏ**, tuyệt đối không ghi vào
`AlphaminiEnglishAi`.

## Kiểm tra hợp đồng và nghiệm thu

```powershell
.\.venv\Scripts\python.exe -m scripts.check_runtime_contract
.\.venv\Scripts\python.exe -m pytest -q tests/test_runtime_contract.py
```

Bộ nghiệm thu E2E và ma trận QA lớp 1–12 được mô tả tại
`docs/acceptance-e2e.md`. Kết quả máy tự động không tương đương duyệt
thủ công nghĩa từ, IPA/OCR hay WordSense.
