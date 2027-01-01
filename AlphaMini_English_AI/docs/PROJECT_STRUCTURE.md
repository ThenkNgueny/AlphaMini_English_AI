# Cấu trúc Khoa học Dự án — AlphaMini English AI

Tài liệu mô tả kiến trúc phân tầng chuẩn hóa của **`AlphaMini_English_AI`** (không đổi đường dẫn runtime đang chạy để bảo toàn toàn bộ import, kiểm thử và dịch vụ).

## 1. Phân tách miền ở gốc Workspace (`D:\KB\english-robot-rag\`)

| Thư mục | Vai trò | Cổng / Ghi chú |
| :--- | :--- | :--- |
| `AlphaMini_English_AI/` | Repo Git chính (`main`, origin: `ThenkNgueny/AlphaMini_English_AI`) | Chứa hệ thống KB/RAG/Web `:8000` và bản đồng bộ `alphamini-web/` |
| `alphamini-web/` | Ứng dụng điều khiển robot production cục bộ | Web `:8765`, BLE `:8766`, SDK workers `:8770..8785` |
| `alphamini-research/` | Reverse engineering APK/DEX/Ghidra & nghiên cứu giao thức | Tách biệt hoàn toàn khỏi runtime production |
| `models/` | Mô hình cục bộ (Ollama, Pronunciation) | Không commit lên Git |
| `github-alphamini-upload/` | Mirror upload cũ (`feature/alphamini-web-audio-integration`) | Đã merge PR #1 — giữ sạch, không push từ đây |

## 2. Kiến trúc phân tầng `AlphaMini_English_AI/AlphaMini_English_AI/`

```text
AlphaMini_English_AI/
├─ config/             # Cấu hình hệ thống (app.yaml, rag.yaml, llm.json)
├─ ontology/           # Schema OWL/TBox (education.ttl) & SHACL (education_shapes.ttl)
├─ data/               # Dataset JSON, RDF v3, chỉ mục RAG E5, báo cáo (reports/)
├─ audio/              # Dữ liệu âm thanh & transcript bài nghe Global Success
├─ src/                # Mã nguồn chính phân theo miền chức năng
│  ├─ ingestion/       # Nhập PDF, OCR & trích xuất khối văn bản
│  ├─ canonical/       # Chuẩn hóa cấu trúc sách & SourceBlock
│  ├─ structure/       # Nhận diện tiêu đề, phân cấp Unit/Lesson
│  ├─ kb/              # Đọc/ghi Apache Jena Fuseki (SPARQL, SHA provenance)
│  ├─ mapping/         # Ánh xạ Dataset -> RDF & SHACL validation
│  ├─ ontology/        # Quản lý Ontology & kiểm định ngữ nghĩa
│  ├─ rag/             # Truy xuất vector E5-small (384d) + FTS5
│  ├─ question_answering/ # NLU song ngữ, lập kế hoạch & tổng hợp câu trả lời
│  ├─ llm/             # Quản lý Ollama/Qwen3 & cầu nối susu_bridge.py
│  ├─ pronunciation/   # Chấm phát âm cục bộ (Wav2Vec2 CTC + CMUdict, :8801)
│  ├─ audio_transcripts/ # Khôi phục & tra cứu transcript bài nghe
│  ├─ robot/           # Giao tiếp Robot Alpha Mini, TTS/ASR, listening_media.py
│  ├─ evaluation/      # Module chấm điểm & kiểm chứng chất lượng
│  ├─ web/             # FastAPI Web/API (:8000), templates/, static/
│  └─ cli/             # Giao diện dòng lệnh nội bộ
├─ scripts/            # Kịch bản vận hành, benchmark & bảo trì
│  ├─ start_web.py, web_managed.py, start_complete.ps1, start_pronunciation.ps1
│  ├─ thesis_benchmark.py, benchmark_pronunciation_calibration.py
│  └─ fit_pronunciation_calibration.py, restore_audio_transcripts.py, export_listening_inventory.py
├─ tests/              # 470+ kiểm thử tự động Python (.py) & trình duyệt (.cjs)
├─ docs/               # Tài liệu kỹ thuật, nghiệm thu & mục lục (docs/README.md)
├─ tools/              # Công cụ phát triển bổ trợ
└─ .runtime/           # Dữ liệu chạy & lưu trữ backup cũ (gitignored)
```

## 3. Dịch vụ & Cổng kết nối

| Dịch vụ | Địa chỉ | Chức năng |
| :--- | :--- | :--- |
| Web & API chính | `127.0.0.1:8000` | Chat KB/RAG, Tra cứu sách, Robot UI, `/pronunciation` |
| Apache Jena Fuseki | `127.0.0.1:3030` | Kho tri thức RDF (`AlphaminiEnglishAi`) |
| Ollama (tùy chọn) | `127.0.0.1:11434` | Hỗ trợ hiểu ngôn ngữ / diễn đạt cục bộ |
| Pronunciation API | `127.0.0.1:8801` | Tham chiếu CMUdict & chấm phát âm Wav2Vec2 |
| Robot Web / Workers | `127.0.0.1:8765`, `:8766`, `:8770..8785` | Điều khiển LAN/BLE & nhiều robot |

## 4. Quy ước vệ sinh mã nguồn

1. **Không để file backup trong source active**: Mọi file `*.before_*`, `*.bak`, `*.pre-*`, `*.tmp` phải chuyển vào `.runtime/archive/`.
2. **Bảo toàn tính tái lập**: `docs/thesis-benchmark-50-2026-12-31.md` được sinh trực tiếp từ `scripts/thesis_benchmark.py`, tách rõ *Đạt kỹ thuật* và *Đủ nội dung*.
3. **Chạy kiểm thử theo thay đổi**: Kiểm tra cú pháp (`py_compile` / `node --check`) và `pytest` phạm vi liên quan trước khi commit/push.
