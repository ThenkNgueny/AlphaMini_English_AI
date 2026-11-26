# AlphaMini English AI — Làm sạch câu trả lời Unit cho học sinh (24/11/2026)

## Vấn đề và nguyên nhân
Người dùng gặp câu trả lời lớp 5 Unit 3 có các chuỗi như `friendly — thân thin (OCR Wordlist, cần kiểm tra chính tả)`, `helpful — hay giúp d,`, `active — nǎng döng`, tên riêng `Emma` bị coi là từ vựng, cùng bản dịch AI `Thân thin` cho cả câu tiếng Anh. Nguyên nhân: QA trước đó cho phép chuỗi OCR Wordlist chưa được phục hồi xuất hiện như bản dịch, in nhãn kiểm toán trong câu trả lời học sinh, và chấp nhận bản dịch mẫu câu do model chỉ dịch vài từ.

## Thay đổi chương trình áp dụng chung
- `src/question_answering/unit_student_presentation_v5.py`: bộ quy tắc trình bày cho mọi Unit, không kiểm tra riêng tên bài/từ; chỉ sử dụng nghĩa đã có kiểm chứng nguồn theo thứ tự: người duyệt, PDF visual có SHA/Wordlist block, từ vựng đã được xác định, từ điển sẵn có; loại chuỗi OCR không đúng chính tả Việt và chú thích kỹ thuật; tên riêng không thành từ vựng. Nếu chưa có nghĩa đáng tin cậy, giữ tiếng Anh nhưng không tự gán nghĩa.
- `src/question_answering/unit_understanding_v1.py`: không phát hành nhãn `OCR`, `AI chưa duyệt`, `Gold`; không in thẳng machine-only draft; `Dịch:` chỉ được hiển thị khi có bản dịch nguồn đã kiểm tra hoặc quy tắc ngữ pháp có đầy đủ các từ có nghĩa. Không gọi Ollama trong việc hiển thị nếu kết quả gợi ý không được sử dụng, tránh tải RAM không cần thiết. Dữ liệu mô hình vẫn lưu trong kho làm việc.
- `data/working/unit_wordlist_visual_checks_v5/9d116addc2d7f578142c1b8376879ee722fb8357be2e312a86c1ef0cb8b6aaff.json`: bản chép ảnh hai trang Wordlist PDF vật lý 80–81 lớp 5, tập 1: active = nhanh nhẹn, năng động, hăng hái; clever = thông minh, lanh lợi; friendly = thân thiện; helpful = hay giúp đỡ, tốt bụng; kèm SHA PDF, trang, headword SourceBlock, raw OCR, SHA ảnh chứng minh, nhãn `MODEL_VISUAL_PDF_SOURCE_CHECK_NOT_HUMAN_GOLD`, không nhận là kiểm duyệt Gold của người.
- `data/reports/qa/unit_wordlist_pdf_visual_v5/`: ảnh render gốc để có thể đối chiếu lại.

## Kiểm thử và giới hạn
- Bộ hồi quy liên quan: **218 passed, 0 failed, 1 deprecation warning**, với Unit parser, source coverage, UI renderer và promotion pipeline. Sau bản sửa cuối bỏ lệnh Ollama không dùng, **43 passed** và audit 170 Unit passed.
- `scripts/audit_student_unit_reader_v5.py`: đọc toàn bộ 170 Unit, ghi kết quả `data/reports/qa/student_unit_reader_cleanup_v5.json`. Không có nhãn kiểm duyệt không mong muốn; các danh sách chọn hiện có gồm 1008 mục từ (280 mục có nghĩa tiếng Việt đã có căn cứ, 728 mục tiếng Anh chỉ hiển thị từ gốc); 501 mẫu câu, trong đó 9 có bản dịch đủ căn cứ. **Không được diễn giải là 728 từ có nghĩa đã được khôi phục.**
- Kiểm tra thực tế `/api/chat` trên Web chạy cổng 8000: 4/4 POST HTTP200 với lớp5 Unit3 KB-only/KB+RAG, lớp4 Unit3, lớp8 Unit7; báo cáo `data/reports/qa/student_unit_reader_live_api_v5.json`. Các nghĩa sai không xuất hiện. Lớp 4 Unit 3 đã có ba bản dịch cấu trúc câu hoàn chỉnh, lớp 5 Unit 3 ba bản dịch hoàn chỉnh.
- PDF, Dataset, Canonical, Fuseki, Gold và vector index không bị thay đổi bởi việc cải thiện trình bày. Dữ liệu chưa kiểm tra không được tạo cảm giác đáng tin bằng cách che cảnh báo rồi giữ nguyên nghĩa sai.

## Chính sách hiển thị
Trình bày rõ ràng như sách học: tiếng Anh, nghĩa Việt đáng tin, ví dụ và bản dịch có đủ căn cứ, nguồn trang PDF. Trạng thái audit/OCR/AI để trong dữ liệu nội bộ, không trình bày cùng nghĩa từ cho học sinh. Nếu thiếu căn cứ, giữ nguyên câu tiếng Anh thay vì phát minh nghĩa.
