# AlphaMini English AI — Kiểm toán và sửa QA theo cơ chế chung (24/11/2026)

## Phạm vi
Không thêm mapping cố định tên Unit → lớp/tập. Các kết quả phải khớp title đầy đủ, SHA/graph, grade, volume, Unit, trang và SourceBlock hiện hành trong Fuseki. Không thay bản gốc PDF, Canonical, Dataset production, Ontology, named graphs Fuseki hay Gold.

## Các sửa đổi
1. Chuẩn hóa chữ đ tiếng Việt trước Unicode NFKD trong source_unit_title_v3.py.
2. Nguồn danh mục Unit thực trong source_unit_reverse_title_v3.py được dùng để khôi phục tên không trích dẫn bằng đối chiếu nguyên cụm, ưu tiên tên dài nhất và bảo toàn trường hợp trùng tên; kiểm thử sinh từ 32 Unit thuộc 16 nguồn PDF.
3. grounded_composer.py: lọc graph SHA + lớp + tập + Unit trước khi chấp nhận RAG result. Không để hit sai đứng đầu chặn hit đúng và không đưa Unit khác cùng sách vào bằng chứng.
4. source_typed_listing_v3.py: khi taxonomy OCR gắn sai nhãn, truy vấn các khối other trong cùng Unit; vocab phải có từ khớp nguyên văn live SourceBlock, grammar chỉ công bố câu có nguồn với trạng thái chưa duyệt chứ không nhận là quy tắc.
5. source_explicit_pdf_qa_v3.py: giữ loại dữ liệu yêu cầu khi người dùng còn chỉ định trang PDF, không bắt tất cả về GET_PAGE_CONTENT.
6. source_reverse_glossary_v3.py: xử lý dataset path stale theo fail-closed, không làm văng lỗi toàn QA.
7. vocabulary_sequence_v3.py: không lấy mẫu ngẫu nhiên cả lớp khi người dùng đã nêu Unit; đồng thời ưu tiên điều kiện chữ cái đầu. Unit thiếu trong nguồn không được lờ đi.
8. src/web/static/js/qa-markdown.js, css/qa-markdown.css, chat.js, base.html, chat.html: HTML escaping và Markdown cho câu trả lời có tiêu đề/danh sách/bảng/code, tránh bảng trống hoặc cú pháp Markdown thô và tránh HTML injection.

## Benchmark 30 câu Silver (cùng fixture)
- Trước: 24/30 grounded = 80,0%. Sau: 26/30 grounded = 86,7%.
- Strict anchored success: 94,4% trên 18 trường hợp có thể chấm, không thay đổi.
- Hai ca cải thiện: g01-grammar và g04-vocabulary. g04 completeness proxy bằng 0 do kỳ vọng có từ không hợp lệ unknownheadwordxyz, không phải dữ liệu thực bị thiếu.
- Grade 1/Grade 3 còn bốn ca meaning/IPA không đủ nguồn chép chuẩn. Human Gold semantic accuracy chưa đo, 192 mẫu P4 chưa có reference để tính CER/WER.

## Live API
Đã guarded restart riêng Web port 8000; xác minh GET /health và hai static Markdown JS/CSS 200.
Đã thử thực 8 POST /api/chat: All about me Unit 1 lớp 5; At the street market Unit 3 lớp 1 ở KB-only và KB+RAG; Grade4 Unit1 vocabulary; Grade1 Unit1 grammar candidates; lọc page14 Grade3; Unit20 Grade3 Vol1 không tồn tại; Unit99 Grade4 bị từ chối; tất cả đúng nguồn, không gán Gold.
Report: data/reports/qa/qa_systemic_local_live_20261124.json
Silver before: data/reports/qa/grade1_12_source_silver_before_systemic_v4.json
Silver after: data/reports/qa/grade1_12_source_silver_report.json

## Chạy lại
Python: python -m pytest -q tests/test_qa_rag_scope_first_v4.py tests/test_qa_sparse_taxonomy_fallback_v4.py tests/test_qa_source_catalogue_metamorphic_v4.py tests/test_qa_source_typed_listing_v3.py tests/test_chat_grounded_composer_v1.py tests/test_vocabulary_sequence_v3.py tests/test_vocabulary_by_initial_v3.py tests/test_source_unit_reverse_title_v3.py tests/test_reverse_unit_title_compound_content_v4.py tests/test_unit_number_and_title_compound_intent_v4.py tests/test_source_unit_title_v3.py tests/test_source_multigrade_unit_titles_v3.py tests/test_explicit_pdf_qa_v3.py tests/test_qa_source_glossary_v3.py
JavaScript: node --test tests/test_qa_markdown_render.cjs

## Chưa thể khẳng định
Không có bằng chứng để nói 100% mọi diễn đạt QA đều đã đúng. Cần kiểm toán toàn bộ 110 câu Silver và đánh giá semantic Gold được duyệt; không tự điền ý nghĩa/IPA hoặc xóa lỗi OCR khi chưa xác minh PDF gốc.
## Kết quả kiểm thử cuối cùng
- **287/287 pytest PASS** (0 failure, 1 Starlette/anyio deprecation warning).
- **4/4 Node QA Markdown tests PASS** (bao gồm HTML/XSS escaping).
- **8/8 API Web live checks PASS**, đã guarded restart Web 8000.
- Benchmark Silver: grounded **24/30 -> 26/30** (+6,67 điểm phần trăm); strict anchor **94,4% không đổi**, human Gold vẫn không đo được.
- Không có thao tác ghi vào Fuseki, Ontology, Canonical/Dataset production.
