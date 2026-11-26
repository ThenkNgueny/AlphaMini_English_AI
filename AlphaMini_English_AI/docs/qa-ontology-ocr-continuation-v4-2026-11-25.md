# AlphaMini English AI — QA/OCR/Ontology tiếp tục nghiệm thu 25-11-2026

## 1. Kết quả mới được chạy trên workspace
- Đã viết `scripts/benchmark_three_arm_source_corrected_v4.py`, không sửa bảng benchmark Silver v2 đã khóa. Bộ so sánh chạy trực tiếp `/api/chat` với cùng 28 câu hỏi song ngữ / 3 chế độ, Ollama tắt.
- Khi chấm KB-only chỉ dùng rows của KB; khi chấm RAG-only chỉ dùng `evidence[].raw` có SHA, Dataset, trang và SourceBlock kiểm tra với Dataset gốc; khi chấm Hybrid dùng cả hai, loại trùng theo định danh nguồn. Không nâng nội dung RAG lên Human Gold.
- Kết quả 84 lượt truy vấn: KB 17/28 PASS, RAG 7/28, Hybrid 17/28. RAG có 5/28 lượt trả bằng chứng được chấp nhận; 290 trích dẫn SourceBlock theo các lượt, không phát hiện trích dẫn cần loại trong phạm vi bộ lọc. Hybrid có 5 lượt với RAG evidence nhưng vẫn 17/28 như KB. Không thể tuyên bố Ontology cải thiện độ chính xác ở thời điểm này.
- `data/reports/qa/competency_three_arm_source_corrected_v4.json`: kết quả toàn bộ ca, facet lỗi và thời gian từng chế độ. Bộ kiểm thử module mới và RAG/ontology liên quan: 15/15 passed.
- Đã viết `scripts/qa_release_gate_v1.py`: một báo cáo điều kiện phát hành fail-closed liên kết 16 PDF SHA, 95 Gold OCR anchors, 7.562+20.724 cảnh báo, 192 OCR ground truth, CER/WER, benchmark 28, 16 nguồn Ontology proof, và trạng thái ontology ablation. `--strict` trả exit code khác 0 khi chưa đủ điều kiện. Không tự chuyển Silver thành Gold.
- Lúc chạy: 3/10 tiêu chí qua (PDF SHA, cùng tập 28 câu / 3 chế độ, integrity tiền đề cho 16 nguồn Ontology); 7/10 chặn do chưa có duyệt độc lập OCR / CER-WER / QA Gold / thực nghiệm Ontology trước-sau.
- Các 11 ca lỗi KB/Hybrid phân tán CQ06,10,11,12,13,16. Quan sát: CQ10 vi sai tham chiếu; CQ11 en/CQ16 không nhận dạng intent; CQ13 title-only chưa hỏi làm rõ grade/volume; CQ06 câu ví dụ chưa được xuất đúng văn bản và SourceBlock. Giải quyết phải bằng routing/QA hợp lệ, không hardcode theo câu kiểm thử.

## 2. Điều kiện thực tế còn thiếu, không được tự chế
- OCR: 0/95 anchor được người kiểm tra độc lập; 0/192 reference text xác thực; CER/WER không xác định. Có ảnh PDF crop và offline P0 reviewer từ giai đoạn trước; không tự thêm tên người duyệt hay nội dung sách đoán.
- Gold QA: 384 câu hỏi ứng viên song ngữ, chưa có bộ Gold độc lập đã khóa, không có `data/gold/competency_gold_source_lock_v2.json` tại thời điểm kiểm tra.
- Ontology: 3 luật có 89.259 proof trace từ 16 RDF gốc; chưa có Gold ablation trước/sau 2 phiên bản OWL + SHACL trên graph cách ly. Không ghi Fuseki production.
- Phải xác minh chất lượng thực tế từng tác vụ, không chuyển các 7 lỗi blocker thành trạng thái passed bằng sửa nhãn.

## 3. Những file mới
- scripts/benchmark_three_arm_source_corrected_v4.py
- tests/test_benchmark_three_arm_source_corrected_v4.py
- data/reports/qa/competency_three_arm_source_corrected_v4.json
- scripts/qa_release_gate_v1.py
- tests/test_qa_release_gate_v1.py
- data/reports/qa/integrated_release_gate_v1.json

## 4. Ưu tiên tiếp theo, tự động xử lý không hỏi lại
1. CQ13: xử lý title-only trùng hoặc không rõ grade / volume; hỏi làm rõ, không in catalogue vô điều kiện.
2. CQ16: exact SourceBlock provenance khi câu trích nguồn có SHA/page/block duy nhất, nếu trùng phải hỏi làm rõ. Đối chiếu PDF/Dataset/Fuseki không đoán.
3. CQ10/CQ11/CQ06: hỗ trợ câu hỏi kết hợp / tìm đa nguồn, luôn bảo toàn chứng cứ và báo chưa xác minh khi thiếu.
4. Duyệt OCR/Gold: chỉ sau khi có reviewer độc lập mới cho qua các gate và chạy thí nghiệm Ontology.
