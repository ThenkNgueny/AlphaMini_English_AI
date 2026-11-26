# AlphaMini English AI — Nghiệm thu độ phủ nghĩa từ vựng QA đã chọn, phiên bản v8

**Ngày kiểm tra:** 2026-11-25  
**Kho Windows:** `D:\DuAn\AlphaMini_English_AI`  
**Web:** http://127.0.0.1:8000/chat

## 1. Kết quả và chính xác phạm vi

- **170/170 hồ sơ Unit** trong bộ 16 PDF Global Success lớp 1–12 đã được dựng và kiểm tra.
- Trước lần sửa v8: **869/1.008 lượt mục từ đang được QA chọn hiển thị** có nghĩa tiếng Việt; 139 lượt chỉ có tiếng Anh.
- Sau lần sửa v8: **1.008/1.008 lượt mục từ đang được QA chọn hiển thị có nghĩa tiếng Việt; 0 mục thiếu**, theo `scripts.audit_student_unit_reader_v5`, báo cáo `data/reports/qa/student_unit_reader_cleanup_v5.json`.
- **139/139 đề xuất nghĩa bổ sung** được ghép với đúng nguồn và phiên bản Dataset hiện tại, 0 hồ sơ còn trong hàng đợi v8.
- **106/106 kiểm thử Python**, **8/8 POST /api/chat Web thật HTTP 200** mỗi ca đúng một source graph, thuật ngữ nghĩa xuất hiện và không lộ nhãn kiểm tra nguồn. Chi tiết Web tại `data/reports/qa/qa_selected_full_coverage_live_20261125.json`.
- Trong khi đó, `profile.vocabulary` chứa **2.636 lượt mục từ OCR quan sát được (2.252 chuỗi phân biệt)** trên 170 Unit; nhiều chuỗi là OCR dính chữ, mục bảng, từ thiếu chính tả, tên riêng và tiếng Việt bị gán nhầm làm tiếng Anh. Đây **không phải** mẫu số của kết quả 1.008/1.008 và **chưa được rà soát và dịch toàn bộ**. Không được tuyên bố 100% cho toàn bộ 2.636 bản ghi thô, hay cho mọi từ trong 16 PDF.
- **100% chỉ là độ phủ nghĩa được hiển thị**, **không** phải độ chính xác ngữ nghĩa hoặc tỷ lệ nghĩa được **human-Gold độc lập** công nhận.
- **Dịch câu tiếng Anh không thuộc phạm vi vừa hoàn tất**: 501 câu ví dụ, 9 câu có bản dịch trong kiểm toán hiện tại.
- **Chưa chạy lại benchmark 110 câu Silver** sau v8.

## 2. Vấn đề gốc và giải pháp

### Lỗi nguồn

Một số hồ sơ Unit lớp 10–12 lưu source placeholder chỉ có `source_graph` và trang đầu Unit, thiếu `source_block`. Script `scripts/build_qa_selected_coverage_v8.py` đã lấy **đúng SourceBlock của câu ví dụ có thật trong profile hiện hành**, kiểm tra nó đang tồn tại trong Dataset SHA-pinned của PDF gốc, không sáng tạo bằng chứng. Trường hợp SourceBlock chứa trang vật lý hợp lệ nhưng `source.page` do công cụ trích xuất ghi sai cũng được đối chiếu với ID Block và scope.

### OCR Wordlist nằm ngoài trang dạy học

Từ đầu Unit có thể được định nghĩa tại Wordlist appendix nhiều trang sau. Runtime `src/question_answering/unit_selected_gloss_final_v8.py` cho phép bổ sung nghĩa khi bộ chọn từ xác định `printed_unit_wordlist_ocr` với đúng `wordlist_page`, SourceBlock ID, source graph và Dataset hiện hành, dù sách chưa khôi phục được cột nghĩa OCR sang cấu trúc `book_wordlist_meanings`.

### Dịch máy đa nghĩa và sửa từ OCR

Nguồn nghĩa v8 là `data/working/qa_remaining_model_lexical_proposals_v8.json`, **GPT-6 đề xuất** tiếng Việt. Không hardcode theo tên Unit, lớp hoặc câu hỏi trong runtime; chỉ tập tin dữ liệu đề xuất có các cảm nhận ngữ cảnh như **like — thích**, **may — có thể** trong câu xin phép, **last — kéo dài** khi nói thời lượng trận bóng; mọi nghĩa đang sử dụng phải khớp chữ trong SourceBlock thật và content fingerprint Unit.

Đã kiểm tra trực quan ảnh crop **PDF gốc** đối với một số từ bị OCR dính/mất chữ hoặc chọn sai cột:

- `lftver` → **leftover — thức ăn thừa**; `iliveable` → **liveable — đáng sống**;
- `craftvilage` → **craft village — làng nghề thủ công**;
- `permsion` → **permission — sự cho phép**;
- `approprately` → **appropriately — một cách phù hợp**;
- `fishand chips` → **fish and chips — món cá và khoai tây chiên**;
- OCR trượt cột nghĩa `su biet on` → từ in **gratitude — sự biết ơn, lòng biết ơn**; `mang vac` → **heavy lifting — việc mang vác nặng**;
- OCR trượt cột nghĩa `tan cong` → từ in **attack — cuộc tấn công, tấn công**.

Ảnh từ gốc và SHA được giữ trong `data/reports/qa/qa_ocr_headword_visual_v8/`. Đây là **model-assisted image checks**, **không phải** giáo viên duyệt độc lập. OCR gốc và nội dung PDF không bị viết lại.

## 3. Quy tắc lưu trữ

- Bản dịch v8: `data/working/qa_selected_100pct_source_pinned_v8.json` (139 đề xuất, 0 pending).
- Runtime QA fallback: `src/question_answering/unit_selected_gloss_final_v8.py`; kết nối trong `src/question_answering/unit_understanding_v1.py` **sau** reviewed/visual/curated/v5/v6/v7 đã có trước.
- Mỗi mục v8 ghi `model_only=true`, `independent_human_gold=false`, SHA PDF, Dataset digest, SourceBlock, Unit content hash và câu ngữ cảnh được bảo toàn. Thay đổi nguồn/sai SHA → fail-closed.
- Nghĩa do AI bổ sung không được tuyên bố là nghĩa in Wordlist nguyên văn khi PDF chỉ có câu tiếng Anh; không tự động ghi vào `Canonical`, `Dataset`, `Fuseki`, `RDF`, hoặc Gold.
- Đáp án học sinh hiển thị từ vựng và nghĩa, còn metadata đánh giá chất lượng giữ trong JSON nội bộ.

## 4. Nghiệm thu kỹ thuật

- `tests/test_qa_selected_100pct_coverage_v8.py`: 12 test mới cho 139 hồ sơ, toàn bộ 170 Unit, ảnh PDF, từ đa nghĩa, bản dịch mới, chống sai source SHA/Unit SHA/Dataset SHA và ảnh bị thay, giữ nguyên nghĩa đã reviewed.
- Tổng 10 module kiểm thử QA trước và sau v8: **106 passed, 0 failed**, ngày 25/11.
- Web thật sau guarded restart: **8/8 POST /api/chat** đáp ứng đầy đủ, mỗi ca có duy nhất một source graph; áp dụng các lớp 1, 4, 6, 9, 10, 12. Báo cáo máy: `data/reports/qa/qa_selected_full_coverage_live_20261125.json`.
- URL Web `http://127.0.0.1:8000/chat`; guarded web job NEXORA vẫn hoạt động. **Không tự ý dừng**.

## 5. Phần còn ngoài nghiệm thu 100% hiện tại

1. Phân loại 2.636 hồ sơ từ OCR thô: từ hợp lệ, từ sai chính tả, tiếng Việt lệch cột, các chuỗi OCR dính nhau; chỉ từ hợp lệ mới được đưa vào mẫu số kiểm toán toàn bộ vocabulary. Các nguồn không rõ phải có ảnh PDF xác minh.
2. Review độc lập (human-Gold) nghĩa AI theo PDF và ngữ cảnh; hiện **0 lần phê duyệt mới** trong công việc v8. Không dùng 100% độ phủ để chứng minh 100% chính xác.
3. Dịch câu/giải thích ngữ pháp, bộ kiểm thử 110 Silver mới và nghiệm thu OCR CER/WER/P4 là các mục tiêu tách biệt.

## 6. Cách kiểm tra lại

```powershell
Set-Location 'D:\DuAn\AlphaMini_English_AI'
.\.venv\Scripts\python.exe -m scripts.build_qa_selected_coverage_v8
.\.venv\Scripts\python.exe -m scripts.audit_student_unit_reader_v5
.\.venv\Scripts\python.exe -m pytest -q tests/test_qa_selected_100pct_coverage_v8.py tests/test_qa_contextual_lexicon_v7.py tests/test_qa_ocr_missing_repair_v6.py tests/test_qa_llm_source_corroboration_v5.py tests/test_student_unit_presentation_v5.py tests/test_unit_bilingual_source_llm_v2.py tests/test_unit_language_corpus_v3.py tests/test_unit_understanding_v1.py tests/test_vi_vocab_full_batch_v4.py tests/test_reviewed_vocab_promotion_v1.py
```

**Kết luận:** Đạt 100% **độ phủ nghĩa tiếng Việt khi QA trình bày 1.008 lượt từ được chọn**, 170 Unit, với code + Web thật đã nghiệm thu kỹ thuật; nhưng **chưa đạt 100% kiểm duyệt ngữ nghĩa độc lập, chưa thể tuyên bố hoàn thiện hết 2.636 lượt từ OCR thô**.
