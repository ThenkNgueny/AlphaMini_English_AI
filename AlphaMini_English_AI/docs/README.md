# Mục lục Tài liệu — AlphaMini English AI

Tài liệu kỹ thuật và báo cáo thực nghiệm của `AlphaMini_English_AI` (Global Success lớp 1–12), đã đối chiếu với nhánh `main` trên GitHub (`https://github.com/ThenkNgueny/AlphaMini_English_AI.git`).

> **Nguyên tắc chuẩn hóa:** Giữ nguyên tên 22 file đã được track trên `origin/main` để không làm gãy các liên kết nội bộ; gom toàn bộ tài liệu theo 4 nhóm chức năng bên dưới và đánh dấu rõ trạng thái đồng bộ GitHub.

## 1. Tổng quan & Nghiệm thu hệ thống

| Tài liệu | Trạng thái GitHub | Nội dung chính |
| :--- | :--- | :--- |
| [`REVIEW_FULL_BASE_2026-11-25.md`](REVIEW_FULL_BASE_2026-11-25.md) | `origin/main` | Rà soát tổng thể toàn bộ base code, dữ liệu và kiến trúc (25/11/2026) |
| [`competency-gold-coverage-v1.md`](competency-gold-coverage-v1.md) | `origin/main` | Kiểm kê độ bao phủ nguồn lớp 1–12 và bộ ứng viên CQ/Gold QA |
| [`competency-gold-evaluation-v2.md`](competency-gold-evaluation-v2.md) | `origin/main` | Quy trình nghiệm thu Gold, đối chứng 3 cấu hình KB/RAG/Hybrid (28 ca cân bằng VI/EN) |

## 2. OCR, Provenance & Ontology

| Tài liệu | Trạng thái GitHub | Nội dung chính |
| :--- | :--- | :--- |
| [`AUDIT_OCR_SHA_QA_ONTOLOGY_2026-11-25.md`](AUDIT_OCR_SHA_QA_ONTOLOGY_2026-11-25.md) | `origin/main` | Audit liên kết SHA-256, OCR, QA và Ontology |
| [`OCR_QA_ONTOLOGY_EXECUTION_2026-11-25.md`](OCR_QA_ONTOLOGY_EXECUTION_2026-11-25.md) | `origin/main` | Nhật ký thực thi pipeline OCR → QA → Ontology |
| [`RAG_OCR_ONTOLOGY_CONTINUATION_2026-11-25.md`](RAG_OCR_ONTOLOGY_CONTINUATION_2026-11-25.md) | `origin/main` | Tiếp nối đồng bộ RAG, OCR và Ontology |
| [`qa-ontology-ocr-continuation-v4-2026-11-25.md`](qa-ontology-ocr-continuation-v4-2026-11-25.md) | `origin/main` | Cập nhật v4 cho luồng QA/Ontology/OCR |
| [`ocr-gold-p2-p4-acceptance-v1.md`](ocr-gold-p2-p4-acceptance-v1.md) | `origin/main` | Nghiệm thu OCR Gold pha P2–P4 |
| [`ocr-review-after-chat-approval-2026-11-24.md`](ocr-review-after-chat-approval-2026-11-24.md) | `origin/main` | Rà soát OCR sau phê duyệt |
| [`grade11-unit1-glossary-ipa-ocr-fix-2026-11-24.md`](grade11-unit1-glossary-ipa-ocr-fix-2026-11-24.md) | `origin/main` | Hiệu đính glossary/IPA/OCR lớp 11 Unit 1 |
| [`qa-ocr-missing-vietnamese-repair-2026-11-25.md`](qa-ocr-missing-vietnamese-repair-2026-11-25.md) | `origin/main` | Khắc phục thiếu nghĩa tiếng Việt do OCR |

## 3. Chất lượng QA & Từ vựng

| Tài liệu | Trạng thái GitHub | Nội dung chính |
| :--- | :--- | :--- |
| [`qa-bilingual-systemic-all-units-v3-20261124.md`](qa-bilingual-systemic-all-units-v3-20261124.md) | `origin/main` | Kiểm tra song ngữ toàn bộ 170 Unit (v3) |
| [`qa-llm-source-corroboration-2026-11-25.md`](qa-llm-source-corroboration-2026-11-25.md) | `origin/main` | Đối chiếu nguồn cho câu trả lời có hỗ trợ LLM |
| [`qa-numbered-unit-title-compound-intent-fix-2026-11-24.md`](qa-numbered-unit-title-compound-intent-fix-2026-11-24.md) | `origin/main` | Sửa nhận diện ý định kép cho tiêu đề Unit có số |
| [`qa-reverse-unit-multi-intent-fix-2026-11-24.md`](qa-reverse-unit-multi-intent-fix-2026-11-24.md) | `origin/main` | Sửa truy vấn ngược tên bài đa ý định |
| [`qa-reviewed-vocabulary-promotion-20261124.md`](qa-reviewed-vocabulary-promotion-20261124.md) | `origin/main` | Quy trình đưa từ vựng đã duyệt vào nguồn chính |
| [`qa-selected-vocabulary-100pct-2026-11-25.md`](qa-selected-vocabulary-100pct-2026-11-25.md) | `origin/main` | Kiểm tra độ phủ từ vựng được chọn |
| [`qa-silver-110-ollama-gold-review-20261124.md`](qa-silver-110-ollama-gold-review-20261124.md) | `origin/main` | Rà soát bộ 110 câu Silver (lớp 1–12) |
| [`qa-student-unit-clean-output-fix-2026-11-24.md`](qa-student-unit-clean-output-fix-2026-11-24.md) | `origin/main` | Chuẩn hóa đầu ra Unit cho học sinh |
| [`qa-systemic-no-hardcode-fixes-2026-11-24.md`](qa-systemic-no-hardcode-fixes-2026-11-24.md) | `origin/main` | Các bản sửa hệ thống đảm bảo không hardcode đáp án |
| [`qa-unit-bilingual-grounded-ollama-20261124.md`](qa-unit-bilingual-grounded-ollama-20261124.md) | `origin/main` | Trình bày Unit song ngữ gắn nguồn với Ollama |
| [`vi-vocab-774-ollama-source-shadow-report-20261124.md`](vi-vocab-774-ollama-source-shadow-report-20261124.md) | `origin/main` | Báo cáo đối chiếu 774 mục từ vựng tiếng Việt |

## 4. Phát âm, Listening MCP & Thực nghiệm Luận văn (31/12/2026 – 01/01/2027)

| Tài liệu | Trạng thái GitHub | Nội dung chính |
| :--- | :--- | :--- |
| [`PROJECT_STRUCTURE.md`](PROJECT_STRUCTURE.md) | `Local — chờ push` | Sơ đồ cấu trúc khoa học phân tầng, dịch vụ/cổng kết nối và quy ước vệ sinh repo |
| [`AUDIO_ASSETS_GUIDE.md`](AUDIO_ASSETS_GUIDE.md) | `origin/feat/pronunciation-docs-20270101` | Hướng dẫn lưu trữ, link [Google Drive `audio mini`](https://drive.google.com/drive/folders/1tUKxh1n5127XqDXCZpzcIOqgjQU2BJDP?usp=sharing) & khôi phục gói âm thanh (~2,04 GB) kèm manifest SHA-256 |
| [`UI_AND_RELEASE_NOTES_2027-01-01.md`](UI_AND_RELEASE_NOTES_2027-01-01.md) | `Local — chờ push` | Nhật ký hoàn thiện `/pronunciation` (sidebar + quay lại), tinh gọn `/robot/listening` theo sách và dọn sạch repo |
| [`listening-mcp.md`](listening-mcp.md) | `Local — chờ push` | Tài liệu tích hợp MCP cho thư viện & phát bài nghe Global Success |
| [`pronunciation-calibration.md`](pronunciation-calibration.md) | `Local — chờ push` | Hiệu chỉnh điểm phát âm trên SpeechOcean762 (MAE / Pearson r, mô tả rõ là *engineering pilot*) |
| [`thesis-benchmark-50-2026-12-31.md`](thesis-benchmark-50-2026-12-31.md) | `Local — chờ push` | Báo cáo thực nghiệm 50 kịch bản tách rõ **Đạt kỹ thuật (50/50 — 100%)** và **Đủ nội dung (36/50 — 72%)**, bản gốc sinh từ `scripts/thesis_benchmark.py` vào `data/reports/thesis_benchmark_50.md` |

## Ghi chú trung thực khi trình bày trước hội đồng

- **Cổng Gold:** Theo `competency-gold-evaluation-v2.md`, 384/384 ứng viên CQ vẫn ở trạng thái `PENDING` (`GOLD_FREEZE_BLOCKED`) cho đến khi có người duyệt đối chiếu PDF gốc; các số liệu 3-arm (KB/RAG/Hybrid) là kiểm thử *Silver source contract*.
- **Phát âm:** Kết quả SpeechOcean762 là *engineering pilot* trên người nói tiếng Trung (`n=48` câu test), chưa thay thế đánh giá giọng người Việt (ví dụ L2-ARCTIC) hay giám khảo giáo viên.
- **Benchmark 50 câu:** Chạy ở chế độ deterministic (`kb_enabled=True`, `rag_enabled=False`, `ollama_enabled=False`). 10/12 câu `KB_Vocab` tìm thấy dẫn chứng trong sách nhưng chưa có nghĩa tiếng Việt từ Wordlist; ca `family` trả `HTTP 422` kèm 2 biến thể IPA (`multi_variant_requires_choice`).
