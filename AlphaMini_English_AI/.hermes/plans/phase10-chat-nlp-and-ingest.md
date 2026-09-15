# Phase 10: Chat NLP + Ingest PDF tự động (2026-09-15)

## Goal
1. **Ingest PDF tự động**: drop PDF trên UI → bấm "Xử lý" → tự chạy MarkItDown/PaddleOCR → push Fuseki.
2. **Chat NLP**: nhập câu NL Vi/Anh → intent parser (rule-based) → query KB → response template-based NL Việt.
3. **UI redesign gọn**: 2 tab — **Bảng điều khiển** (upload + KB state + ingestion progress) + **Chat NLP** (messages + input).

## Constraints (đã chốt với user)
- 🔥 KHÔNG LLM/RAG/TTS/AlphaMini/chatbot phụ thuộc OpenAI.
- 🔥 Chat NLP = rule-based intent + template response, deterministic.
- 🔥 0 file `.md` mới (plan này nằm trong `.hermes/plans/`, không tính).
- 🔥 Backend = FastAPI + vanilla HTML/JS/CSS.
- 🔥 OCR = PaddleOCR v6 medium EN+VI.
- 🔥 MarkItDown = primary text converter.
- 🔥 KHÔNG spawn background process trên máy user để verify; chỉ dùng `pytest TestClient` in-process.

## Stack có sẵn (tận dụng)
- `src/ingestion/canonical_pipeline.py` (`run_pipeline`, `PdfCanonicalPipeline`)
- `src/kb/query_engine.py` (`parse_and_query`, `QueryResult`, 7 pattern regex)
- `src/kb/fuseki_client.py` (`FusekiClient`)
- `src/ingestion/web.py` (đã có UI serve + routes)
- `docs/workbench.html` + `.css` + `.js` (Phase 9, cần redesign)

## Checkpoints (mỗi cái verify trước khi qua cái tiếp)

### CP1 — Response builder (pure function, deterministic)
- Tạo `src/kb/response_builder.py`:
  - `build_response(result: QueryResult) -> str` — convert rows → NL Việt.
  - Hỗ trợ 7 pattern: `list_grades`, `list_units_grade`, `unit_grade`, `vocab_grade`, `book_grade`, `topic`, `raw`, `nomatch`, `empty`, `error`.
  - Templates đa dạng (không phải 1 dòng cố định) — chia sẵn nhiều câu mở đầu + cách kết thúc.
- Test: `tests/test_response_builder.py` — ít nhất 1 test mỗi pattern.
- Verify: `pytest tests/test_response_builder.py -q`.

### CP2 — Endpoint `/api/chat`
- Thêm vào `web.py`:
  - `POST /api/chat` body `{message: str}` → `{response: str, pattern: str, count: int, query: str, rows: list[dict]}`.
  - `GET /api/chat/examples` → `["lớp 1 có những đơn vị nào?", ...]` (7 example tương ứng 7 pattern).
- Test: `tests/test_chat_endpoint.py` — TestClient, mock FusekiClient.
- Verify: `pytest tests/test_chat_endpoint.py -q`.

### CP3 — Endpoint `/api/ingest` (multipart upload)
- Thêm vào `web.py`:
  - `POST /api/ingest` (multipart `file: UploadFile`) → enqueue job, trả `{job_id}`.
  - `GET /api/ingest/status` → `{current: {job_id, filename, progress, log_tail} | null}`.
  - Dùng `BackgroundTasks` + thread-safe state dict (`_ingest_state`).
  - Pipeline: `PdfCanonicalPipeline.run(pdf_path) → blocks_jsonl → kb/pipeline.upload(blocks_jsonl, fuseki, ...)`.
  - Progress callback append vào log_tail (max 50 dòng).
- Test: `tests/test_ingest_endpoint.py` — TestClient với PDF fixture nhỏ (text PDF 2 trang).
- Verify: `pytest tests/test_ingest_endpoint.py -q`.

### CP4 — UI redesign 2 tab
- Sửa `docs/workbench.html`:
  - Tab bar: `[Bảng điều khiển] [Chat NLP]`.
  - Panel 1 (Bảng điều khiển):
    - Upload zone: `<input type=file accept=".pdf">` + button "Xử lý".
    - Ingestion progress: progress bar + log tail (auto-refresh mỗi 2s khi active).
    - KB state panel: tổng triples, số graphs, last ingest timestamp.
    - Quick examples chips (click → fill vào chat input hoặc gọi thẳng).
  - Panel 2 (Chat NLP):
    - Message list (bot/user, NL Việt).
    - Input box + Enter để gửi.
    - Mỗi response có collapsible `<details>` để xem raw rows + SPARQL.
- Sửa `docs/workbench.css`: layout 2 panel, responsive (mobile fallback stack).
- Sửa `docs/workbench.js`:
  - `API = "http://localhost:8000"` (giữ nguyên).
  - `chatSend(message)` POST `/api/chat`.
  - `ingestStart(file)` POST multipart `/api/ingest`.
  - `ingestPoll()` GET `/api/ingest/status`.
  - `loadKBState()` GET `/api/health` (đã có) + `/api/kb/state` (CP3 sẽ thêm).
- Verify: `pytest tests/test_web_ui.py` (TestClient, kiểm tra HTML body có tab markers).

### CP5 — Full suite
- Chạy: `.venv/Scripts/python.exe -m pytest -q` (mục tiêu: 100% pass, trừ 2 pyshacl skip đã biết).
- `compileall -q src tests` → exit 0.
- Tóm tắt: báo cáo file thay đổi + số test pass/fail + UI verify thủ công (để user tự test trên PC).

## Out of scope
- LLM/RAG (đã chốt KHÔNG).
- Watch folder tự động (CP3 chỉ upload UI).
- Login/auth.
- TTS/text-to-speech (đã chốt KHÔNG).
- Multi-user / collaboration.

## Risks
- Pipeline ingestion chạy đồng bộ hay background? Chọn BackgroundTasks (FastAPI) để tránh block HTTP. State lưu in-memory (chỉ chạy 1 job cùng lúc).
- PDF lớn (>50 trang) có thể tốn 1-2 phút — progress polling quan trọng.
- Memory: in-memory state bị mất khi restart server (OK cho dev local).

## File thay đổi dự kiến
- `src/kb/response_builder.py` (NEW)
- `src/ingestion/web.py` (thêm 3 endpoint)
- `docs/workbench.html` (redesign)
- `docs/workbench.css` (thêm 2-tab layout + chat styles)
- `docs/workbench.js` (thêm chat + ingest handlers)
- `tests/test_response_builder.py` (NEW)
- `tests/test_chat_endpoint.py` (NEW)
- `tests/test_ingest_endpoint.py` (NEW)
- `tests/test_web_ui.py` (NEW)
