# AlphaMini English AI — 110 câu Silver và Ollama/GOLD (24/11/2026)

## Phạm vi và kết quả đã đo
- Đã chạy đầy đủ 110/110 câu từ data/qa_eval/grade1_12_source_silver_v1.json bằng FastAPI TestClient, KB-only (rag=false, ollama=false), SQLite phiên tách biệt, Fuseki chỉ đọc. Các lớp 1–12 đều được kiểm tra. Không thay fixture.
- Grounded/provenance phù hợp: 98/110 (89,09%). **Grounded không đồng nghĩa đúng ngữ nghĩa, và có trường hợp trả 'không có đủ nguồn' cũng được tính là xử lý đúng theo rubric.**
- Strict anchor completeness: 58/61 (95,08%), 3 ca chưa đạt là g04-vocabulary, g08-vocabulary, g09-vocabulary.
- 49 ca không có anchor chi tiết/thuộc nhóm open annotation nên chưa được chấm độ đầy đủ; semantic accuracy chuẩn Gold chưa có.
- Intent accuracy được báo 100% nhưng chỉ 1 ca đủ điều kiện chấm intent; không suy ra độ chính xác intent chung.
- 16/16 PDF chính thức tại data/canonical/s-<SHA[:32]>/sources/original.pdf được băm SHA256 lại và khớp manifest; không có file mất/hash sai.

## Tỷ lệ grounded theo loại câu
| Nhóm | Đạt / tổng |
|---|---:|
| unit | 12/12 |
| unit_count | 12/12 |
| vocabulary | 12/12 (3 ca anchor không đầy đủ) |
| page | 12/12 |
| example | 12/12 |
| grammar | 12/12 (không kết luận mọi quy tắc đã xác minh) |
| meaning | 6/12 |
| ipa | 6/12 |
| no_evidence | 12/12 |
| cross_grade | 2/2 |

## 12 trường hợp cần xử lý ưu tiên
- g01-meaning, g01-ipa — lớp 1, cụm school playground: Wordlist/Glossary chưa đủ xác minh.
- g03-meaning, g03-ipa — lớp 3, cụm Hello and goodbye: nhánh nhiều headwords hoặc thiếu Glossary.
- g05-meaning, g05-ipa — lớp 5, city: Wordlist/Glossary chưa đủ.
- g07-meaning, g07-ipa — lớp 7, doing: Wordlist/Glossary chưa đủ.
- g09-meaning, g09-ipa — lớp 9, widerstreets and: có rủi ro OCR ghép chữ; phải kiểm tra PDF trước khi dịch/phát âm.
- g11-meaning, g11-ipa — lớp 11, forms: Wordlist/Glossary chưa đủ.
- Một số mục fixture khác có chuỗi không chuẩn như toberespectedbecauseofsomething. Đây là dấu hiệu rà soát OCR, **không phải kết luận chắc chắn nội dung PDF gốc sai**.
- Lưu ý riêng: Grade4 unknownheadwordxyz là chuỗi kiểm tra phản ứng khi không có nguồn; không được thêm vào Wordlist.

## Ollama đã chạy thực tế — không dùng trực tiếp trong QA
- Local Ollama HTTP 200, qwen3:0.6b, hỗ trợ văn bản nhưng KHÔNG hỗ trợ đọc ảnh scan.
- Có script scripts/ollama_source_enrichment_shadow_v1.py chọn cụm từ *tự động* từ 110 câu Silver, đối chiếu profile Unit, SourceBlock trong Dataset và bản PDF đúng SHA. Không hardcode lớp/từ/tên bài.
- 12 mục từ fixture: 11 có thể truy ra SourceBlock; 1 mục giả không có source và đã bị loại.
- Đã gọi mô hình thật với 6 từ có nguồn; tạo đề xuất nghĩa/IPA **shadow-only**, tất cả chờ kiểm duyệt. Kiểm tra cho thấy nghĩa tiếng Việt không đạt tiêu chí chất lượng (0/6 đầu ra còn hợp lệ sau lọc), IPA 6 mục đều chưa xác minh và có ví dụ sai rõ rệt. Không nên dùng model 0.6b để bổ sung IPA tự động.
- Các ý tưởng AI lưu riêng tại data/reports/qa/ollama_source_enrichment_shadow_v1.json và CSV data/reports/qa/ollama_source_enrichment_review_v1.csv; không có quyền tự nhận đã duyệt Gold; không tự nhập Canonical, Dataset, RDF, Fuseki hay trả lời chính thức.

## Gold OCR vẫn chưa thể nghiệm thu
- P2: 95 điểm chứng cứ nguồn có SHA/ID phù hợp, 0/95 được kiểm tra độc lập trên bản in PDF theo CSV.
- P4: 0/192 bản chép chuẩn độc lập. CER và WER phải ở trạng thái null, không được thay bằng số ước đoán/độ tin cậy Ollama.
- P3: 25.487 SourceBlock duy nhất được gắn cờ OCR/semantic; ưu tiên rà 35 crop Gold trước, sau đó 192 mẫu P4, tiếp theo là các batch ảnh/logic rủi ro. Không mặc định mọi warning là lỗi OCR.
- Muốn dùng Ollama đọc lại phần OCR bị thiếu cần cài một mô hình có khả năng thị giác (Vision) và cấp hình/crop từ PDF gốc. Lượt đọc của Vision vẫn chỉ tạo *OCR candidate*, chưa phải Gold độc lập; con người phải đối chiếu/cấp reference_text.

## Quy trình thực hiện thực tế
1. Mở data/reports/ocr_acceptance_v1/p2_review_gallery.html, rà 95 anchor theo PDF gốc, chép đúng và ghi reviewer/decision trong p2_gold_95_review.csv.
2. Mở data/reports/ocr_acceptance_v1/p4_review_gallery.html, đối chiếu mẫu phân tầng 12 block/cuốn; nhập reference_text, pdf_checked, reviewer và review_decision vào p4_stratified_ground_truth.csv.
3. Sau khi có bản chép chuẩn mới chạy python -m scripts.score_ocr_gold_review_v1 --write; tính CER/WER có mẫu số, không dùng bản AI tạo làm ground truth.
4. Tách phê duyệt ngữ nghĩa của các đề xuất nghĩa/IPA từ Ollama; đối chiếu Wordlist/PDF hoặc từ điển có nguồn được giáo viên chấp thuận. Trường hợp không có đủ nguồn, QA cần nói rõ chưa xác minh.
5. Chỉ sau khi dữ liệu sửa đạt SHACL, liên kết từ vựng xuyên graph và QA shadow, mới xem xét cập nhật bản production và chạy hồi quy 110 câu lần nữa.

## Kết quả và file
- Báo cáo chi tiết 110 câu: data/reports/qa/grade1_12_source_silver_report.json
- Báo cáo tổng hợp: data/reports/qa/qa_full_110_and_ollama_gold_gap_v1.json
- CSV 110 câu cần kiểm duyệt: data/reports/qa/qa_full_110_review_v1.csv
- Đề xuất Ollama chưa duyệt: data/reports/qa/ollama_source_enrichment_shadow_v1.json
- CSV xét duyệt đề xuất Ollama: data/reports/qa/ollama_source_enrichment_review_v1.csv
- Trạng thái Gold: data/reports/ocr_acceptance_v1/acceptance_gate.json
- Kiểm thử bộ sinh Ollama + benchmark: 11/11 PASS (0 failed).

**Trạng thái cuối:** SILVER_110_EXECUTED, OCR_GOLD_PENDING_HUMAN_REVIEW; model bổ sung nội dung chỉ là đề xuất cô lập, không được coi là nguồn xuất bản.