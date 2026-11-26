# AlphaMini English AI — OCR hỏng và nghĩa tiếng Việt còn thiếu: sửa toàn hệ thống (25/11/2026)

## Kết luận

Đã xử lý trực tiếp project `D:\DuAn\AlphaMini_English_AI` cho **toàn bộ 16 PDF / 170 Unit (lớp 1–12)**, không thêm điều kiện theo số Unit hoặc tên bài học. Luồng sử dụng **kết quả LLM trong kho bổ sung QA riêng**, không tự sửa SourceBlock gốc, không thay Canonical/Dataset, Fuseki/RDF hay Gold độc lập.

Điểm nghẽn gốc là 767 yêu cầu từ được gửi `qwen3:0.6b`, nhưng mô hình nhỏ dịch sai nhiều từ (volleyball→bóng rổ, eight→một, old→năm), và chưa có kết nối an toàn giữa sửa OCR/nội dung hội thoại với QA người học. Bộ sửa mới phân biệt nghĩa **in trong Wordlist PDF đã OCR sai** với nghĩa **LLM chỉ suy ra từ câu gốc**.

## Hệ thống sửa lỗi được triển khai

### Tầng A: khôi phục nghĩa OCR trên Wordlist cùng PDF

- Nguồn: `data/working/vi_vocab_enrichment_v4/inventory.json` và `finalized_results.json`, gốc 774 lượt từ/767 yêu cầu.
- Kho đề xuất: `data/working/qa_llm_ocr_proposals_v6/batch-01.json`, `batch-02.json`, `batch-03.json`, `batch-04-missing.json`. Nghĩa Việt do GPT-6 đề xuất ở lượt sửa này, **không phải** bằng chứng văn bản in của sách hay Gold.
- Code `scripts/repair_ocr_missing_glosses_v6.py`: SHA256 của 16 PDF nguyên bản, Dataset original SHA, nguyên bản tiếng Anh nằm trong SourceBlock/Unit; ghép đúng headword Wordlist, trang và Block; so sánh nghĩa đã được mô hình phục hồi với OCR gốc sau bỏ dấu (SequenceMatcher, ngưỡng OCR 0.73), từ thiếu nghĩa lấy chứng cứ Wordlist trùng trong **cùng sách**, hoặc nguồn được in độc lập ở **ít nhất 2 sách** để tránh đa nghĩa như `like` / `may`. Luôn lưu raw OCR và chứng cứ, không tự chấp nhận nếu khác nghĩa quá xa.
- Kết quả `data/working/qa_ocr_missing_repaired_v6.json`: **495/767** đề xuất vượt cổng nguồn, gồm **484 OCR sửa và 11 nghĩa thiếu có Wordlist đối chiếu**; **272** đưa sang hàng đợi `data/reports/qa/qa_ocr_missing_review_queue_v6.json` (**73 OCR + 199 thiếu nghĩa**).
- Runtime `src/question_answering/unit_ocr_repair_overlay_v6.py`: tái xác minh SHA PDF, Dataset SHA, Unit content hash, SourceBlock hiện tại, Wordlist evidence; chỉ bổ sung QA, không thay nội dung gốc.

### Tầng B: từ thiếu Wordlist — nghĩa mô hình dựa vào đúng ngữ cảnh Unit

- Bộ tham khảo nguồn `data/working/qa_contextual_source_candidates_v7.json`: 156 headword ứng viên được GPT-6 đánh giá về ngôn ngữ, trong đó một số đa nghĩa phải đối chiếu nguyên văn câu nguồn trước khi chấp nhận. Toàn bộ là **model-only, chưa Human Gold**.
- `scripts/build_contextual_qa_glosses_v7.py`: kiểm tra đúng `context_sentence` đầy đủ trong `profile.language_examples` có bằng chứng, nguyên SourceBlock thực chứa headword, graph SHA, Dataset SHA và Unit content fingerprint; không tạo câu tiếng Anh mới và không suy đoán Unit.
- Kết quả `data/working/qa_contextual_english_vi_shadow_v7.json`: từ **199 yêu cầu thiếu nghĩa còn tồn đọng**, **148 bản dịch ngữ cảnh mô hình được gắn source English**, **51 yêu cầu không đủ tiêu chí, tiếp tục chờ** (26 không qua quy tắc ngôn ngữ, 24 không có đủ câu ngữ cảnh, 1 bản dịch không hợp lệ). **148 bản dịch không phải nghĩa Wordlist in trong sách**, chưa được giáo viên/G​old phê duyệt; trạng thái nội bộ giữ rõ nguồn gốc này.
- Runtime `src/question_answering/unit_contextual_lexicon_v7.py`: tải cache JSON, kiểm chứng current PDF SHA, Dataset hash, graph, grade/volume/Unit, Unit content fingerprint, headword trong SourceBlock, full sentence SHA và examples. Không thay thế nếu cùng sách có Wordlist in ra.
- `src/question_answering/unit_understanding_v1.py`: ưu tiên nghĩa từ `approved/visual/curated`, tiếp theo kho đa PDF v5, kho Wordlist OCR v6, cuối cùng bổ sung nguồn-ngữ-cảnh v7. Không hiển thị chuỗi kỹ thuật OCR/AI/chưa duyệt trong đáp án học sinh; metadata lưu trong JSON nội bộ.
- Ví dụ xử lý đúng đa nghĩa: `I like cooking.` → **like — thích**; `They may complete ... by April.` → **may — có thể**, không bị lẫn tháng Năm. Những chỗ chưa đủ ngữ cảnh không tự chọn nghĩa.

## Kết quả thực tế theo cùng 170 Unit và 1.008 lượt từ được chọn

| Bước | Có nghĩa tiếng Việt | Chỉ còn tiếng Anh |
|---|---:|---:|
| Trước sửa này, bản QA v5 | **317** | 691 |
| Sau OCR Wordlist v6 và kiểm soát đa nghĩa | **732** | 276 |
| Sau bổ sung câu nguồn v7 | **869** | **139** |

Lợi ích của lượt sửa: **+552 lượt từ có nghĩa Việt**, từ 31,4% lên 86,2% trên **1.008 lượt từ được chọn trong báo cáo QA 170 Unit**, không phải toàn bộ từ của 16 cuốn, không phải tỉ lệ chính xác Gold. **139 lượt từ chưa có nghĩa** không được dịch bằng đoán. Số câu nguồn 501 và bản dịch đủ căn cứ 9/501 **chưa thay đổi** (khác task).

### Kiểm thử

- Pytest liên quan 9 modules: **94 passed, 0 failed** trong 55,67 giây, bao gồm chống giả SourceBlock, đổi source graph, Dataset SHA bị sửa, sai ngữ cảnh, không biến `like` thành `giống như` khi nói về sở thích, không biến `may` modal thành tháng Năm.
- Audit `python -m scripts.audit_student_unit_reader_v5`: **170/170 hồ sơ** dựng QA, không có nhãn audit nội bộ, **869 có nghĩa /139 chưa có nghĩa**; báo cáo `data/reports/qa/student_unit_reader_cleanup_v5.json`.
- Sau guarded restart `python -m scripts.start_web --restart`, Web thật `http://127.0.0.1:8000`: **6/6 POST /api/chat HTTP 200 và đúng 1 graph nguồn**. Grade3 Unit5 5 nghĩa ngữ cảnh, Grade10 Unit6 modal may, Grade3 Unit9 sửa OCR blue/colour, Grade8 Unit4 weave/gong, Grade5 Unit3 các nghĩa đã đối chiếu, Grade4 Unit8 like/art. Báo cáo `data/reports/qa/qa_ocr_missing_final_live_20261125.json`.
- Web: server PID 26580; guarded startup command đang chạy như service trong long task; không dừng nếu người dùng đang sử dụng.
- Chưa chạy lại **110 Silver trên đúng phiên bản v7**, chưa có Gold độc lập mới, chưa đo CER/WER OCR P4. Không khẳng định full release đạt 100%.

## Giới hạn và việc cần hoàn thiện

- Trong **495** mục v6, cổng so khớp OCR với Wordlist chỉ chứng minh *tính tương hợp văn bản OCR*, không phải người đã đối chiếu độc lập từng ô trong ảnh PDF. Metadata: `human_gold=false`, mỗi đề xuất có raw OCR, SHA, Wordlist page/block. Cần duyệt ảnh PDF độc lập trước khi coi là bản chép chính thức.
- **148** v7 là nghĩa từ do GPT-6 tạo, kiểm tra bằng nguồn tiếng Anh/câu Unit, **không thể gọi là nghĩa in Wordlist**. Cần review chuyên môn nếu sử dụng làm dữ liệu dạy học đã phê duyệt.
- **139 lượt từ được chọn trong 170 Unit** còn thiếu nghĩa; mặt khác vẫn có một số **headword tiếng Anh OCR sai**, ví dụ OCR tiếng Việt lẫn sang vị trí headword. Việc này thuộc sửa extractor/source pipeline và cần ảnh PDF gốc, không nên sửa bừa trên RDF.
- Từ chưa có Wordlist nhưng thiếu câu ngữ cảnh, nghĩa đa nghĩa khó xác định hoặc chữ OCR sai nặng cần review ảnh PDF / thêm Gold. QA ưu tiên **không bịa**.
- Lớp từ vựng **khác** với dịch câu: 9/501 câu đã dịch trước đây. Việc dịch toàn bộ mẫu câu, CER/WER P4, freeze Gold và chuẩn hóa Dataset/Fuseki cần các task riêng, không được tuyên bố hoàn thành ở đây.

## Quy trình chạy lại

```powershell
Set-Location 'D:\DuAn\AlphaMini_English_AI'
.\.venv\Scripts\python.exe -m scripts.repair_ocr_missing_glosses_v6
.\.venv\Scripts\python.exe -m scripts.build_contextual_qa_glosses_v7
.\.venv\Scripts\python.exe -m scripts.audit_student_unit_reader_v5
.\.venv\Scripts\python.exe -m pytest -q tests/test_qa_contextual_lexicon_v7.py tests/test_qa_ocr_missing_repair_v6.py tests/test_qa_llm_source_corroboration_v5.py tests/test_student_unit_presentation_v5.py tests/test_unit_bilingual_source_llm_v2.py tests/test_unit_language_corpus_v3.py tests/test_unit_understanding_v1.py tests/test_vi_vocab_full_batch_v4.py tests/test_reviewed_vocab_promotion_v1.py
```

Tất cả kho sửa bổ sung nằm ở `data/working/` và `data/reports/qa/`. Không ghi đè PDF gốc, Canonical, Dataset, Fuseki, vector RAG hoặc Gold; không có Git commit/push.
