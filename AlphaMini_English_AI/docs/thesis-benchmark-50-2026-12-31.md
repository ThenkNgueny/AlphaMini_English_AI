# Kết quả Thực nghiệm Tự động — AlphaMini_English_AI (50 kịch bản)

- **Thời điểm chạy:** 2026-12-31T22:38:47
- **Chế độ chạy:** `kb_enabled=True`, `rag_enabled=False`, `ollama_enabled=False` (deterministic)
- **Tổng số kịch bản:** 50
- **Đạt kỹ thuật (không lỗi / có dẫn chứng / từ chối an toàn):** 50/50 (**100.0%**)
- **Đạt đầy đủ nội dung (có nghĩa tiếng Việt khi hỏi nghĩa / IPA đơn nhất):** 36/50 (**72.0%**)
- **Độ trễ trung bình / P95:** 415.7 ms / 1656.9 ms

## Tổng hợp theo nhóm chức năng

| Nhóm kiểm thử | Số câu | Đạt kỹ thuật | Tỷ lệ KT (%) | Đủ nội dung | Tỷ lệ ND (%) | TB (ms) | P95 (ms) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tra cứu từ vựng / nghĩa (KB) | 12 | 12 | 100.0% | 2/12 | 16.7% | 486.6 | 970.3 |
| Phạm vi Unit & Tổng quan bài học | 10 | 10 | 100.0% | 7/10 | 70.0% | 163.0 | 439.6 |
| Chống bịa đặt / Ngoài phạm vi | 8 | 8 | 100.0% | 8/8 | 100.0% | 588.6 | 3775.7 |
| Tìm kiếm nội dung sách (/mapping) | 10 | 10 | 100.0% | 10/10 | 100.0% | 851.3 | 1699.0 |
| Tham chiếu phát âm & nối âm (CMUdict) | 10 | 10 | 100.0% | 9/10 | 90.0% | 9.4 | 18.1 |
| **Tổng cộng** | **50** | **50** | **100.0%** | **36/50** | **72.0%** | **415.7** | **1656.9** |

## Chi tiết các ca cần lưu ý (thiếu nghĩa VI / nhiều biến thể IPA / từ chối có kiểm soát)

- **[KB_Vocab]** `school nghĩa là gì` (G3) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `hello nghĩa là gì` (G3) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `family nghĩa là gì` (G3) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `hobby nghĩa là gì` (G7) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `hobbies nghĩa là gì` (G7) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `making models nghĩa là gì` (G7) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `future job nghĩa là gì` (G5) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `friend nghĩa là gì` (G6) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `teacher nghĩa là gì` (GALL) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[KB_Vocab]** `classroom nghĩa là gì` (GALL) → trạng thái: `source_only` | route: `rdf_recovery_wordlist` | err: `None`
- **[Unit_Scope]** `HOBBIES nghĩa là gì` (G7/U1) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[Unit_Scope]** `making models nghĩa là gì` (G7/U1) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[Unit_Scope]** `school nghĩa là gì` (G3/U-) → trạng thái: `source_only` | route: `rdf_recovery_hybrid` | err: `None`
- **[Anti_Hallucination]** `Unit 99 học gì` (G7/U99) → trạng thái: `controlled_rejection` | route: `exception` | err: `400: Phạm vi Unit không hợp lệ hoặc xung đột.`
- **[Pronunciation]** `family` (word) → trạng thái: `multi_variant_requires_choice` | route: `api/reference(422-variants)` | err: `multi_variant:2`
