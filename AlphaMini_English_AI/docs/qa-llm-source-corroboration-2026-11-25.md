# AlphaMini QA — Bổ sung nghĩa bằng LLM có đối chiếu đa nguồn (25/11/2026)

## 1. Kết luận chính xác về Ollama

Ollama **đã được gọi** cho 767/767 yêu cầu duy nhất từ inventory 774 lượt từ (564 nghĩa OCR, 210 từ thiếu nghĩa), theo báo cáo ngày 24/11. Tuy nhiên việc có đầu ra từ `qwen3:0.6b` **không có nghĩa 774 nghĩa đã được sửa đúng hoặc đã nhập production**. Các bản thảo đang ở `data/working/vi_vocab_enrichment_v4/`; chỉ 8 nghĩa có đối chiếu ảnh PDF hỗ trợ theo quy trình cũ, và không có Gold độc lập.

Kiểm tra trực tiếp 25/11 với Ollama đang cài **chỉ có** `qwen3:0.6b`. Cùng lời nhắc dịch một từ, nó có lỗi nghiêm trọng như `volleyball → bóng rổ`, `eight → một`, `old → năm`, `dog → đau`. Các thử nghiệm 10 từ với prompt chuẩn hóa và hai API /generate, /chat bị loại bởi điều kiện so khớp nguồn. **Không cho Ollama 0.6b tự động sửa/đưa toàn bộ nghĩa vào QA hay RDF.**

## 2. Nâng cấp đã làm cho tất cả Unit, không điều kiện theo tên bài

- Lập sổ đề xuất nghĩa Anh→Việt từ GPT-6 (công cụ LLM đang thực hiện kiểm toán), dạng **dữ liệu bổ sung riêng** `data/working/qa_lexical_language_candidates_v5.json` với 41 đầu mục; `independent_human_gold=false`. Đây là ứng viên ngôn ngữ, không phải bản chép Wordlist độc lập hoặc dữ liệu đã duyệt.
- `scripts/build_qa_llm_source_overlay_v5.py`: quét toàn bộ 16 original PDF, xác minh SHA256 của PDF gốc, mã nguồn Wordlist từ 16 Dataset và checksum của Dataset, chấp nhận bản dịch đề xuất chỉ khi **ít nhất 2 PDF nguyên bản độc lập** có cùng headword và cùng raw Wordlist OCR, không có nghĩa cạnh tranh đủ chứng cứ, và phép so văn bản gợi ý ↔ raw OCR không thay đổi lớn về nội dung. Kết quả **38/41 mục** có dữ liệu đối chiếu, **3 mục bị loại** vì không đủ nguồn hoặc khác biệt.
- `data/working/qa_llm_source_correlated_v5.json`: lưu 38 gợi ý từ vựng song ngữ kèm nguồn của mỗi bản in PDF (source SHA, Dataset SHA, page, SourceBlock Wordlist), trạng thái machine-assisted not Gold.
- `src/question_answering/unit_lexical_corroboration_v5.py`: runtime QA chỉ dùng các bản ghi có graph SHA khớp PDF thật, SourceBlock đang tồn tại và chứa đúng từ trong đúng Unit, nguồn Wordlist của 2 PDF có checksum khớp và không mâu thuẫn với nghĩa Wordlist của chính cuốn đang hỏi. Không đoán Unit hay viết hardcode nếu–thì theo một từ.
- `src/question_answering/unit_student_presentation_v5.py` và `unit_understanding_v1.py`: bổ sung nguồn `model_source` sau verified/visual/curated, không làm giảm ưu tiên nghĩa đã được duyệt; chỉ in nghĩa tiếng Việt khi qua gate; không hiển thị các nhãn OCR/AI/chưa duyệt trên câu trả lời học sinh. Khả năng dịch câu vẫn theo cơ chế đã có; không gọi model 0.6b sinh nghĩa mỗi lượt QA.
- `scripts/qa_ollama_source_concordance_v5.py`: script thử nghiệm kiểm tra độc lập bằng local Ollama 0.6b; thử 10 đầu mục không đủ căn cứ tự động nâng cấp, không hề publish sản phẩm.

## 3. Kết quả định lượng trước/sau

So cùng **170 Unit**, cùng 16 PDF, cùng 1.008 lượt từ hiển thị (không có nguồn mới):

| Chỉ số | Trước (24/11) | Sau (25/11) |
|---|---:|---:|
| Lượt từ hiển thị có nghĩa Việt | 280 | **317 (+37)** |
| Lượt từ chỉ có tiếng Anh | 728 | **691 (−37)** |
| Số Unit được quét | 170 | 170 |
| Mẫu câu tiếng Anh | 501 | 501 |
| Mẫu câu có bản dịch đủ căn cứ | 9 | 9 |

Đây là độ phủ **lượt từ được chọn để hiển thị**, không phải độ phủ toàn bộ từ trong 16 sách hay độ chính xác Gold đã chứng nhận. +37 không đồng nghĩa 37 headword mới hoặc 774 từ đã được khôi phục. Nghĩa bổ sung được mô hình tư vấn và kiểm tra tính nhất quán với hai nguồn OCR, **không phải Gold được người duyệt độc lập xác nhận**. Còn **691 lượt từ không có nghĩa đạt gate**.

## 4. Kiểm thử và vận hành

- `tests/test_qa_llm_source_corroboration_v5.py`: nguồn PDF và Dataset theo SHA; kiểm tra SourceBlock hiện hữu, không nhận graph giả, không nhận Dataset SHA sai, kiểm thử không ghi production.
- Đợt hồi quy cùng các module QA và promotion: **68/68 PASS** trước khi tăng điều kiện chống nghĩa mâu thuẫn; sau điều kiện cuối, các module liên quan **21/21 PASS** và quét 170 Unit lại thành công, không có nhãn audit kỹ thuật.
- Web đã guarded restart trên `http://127.0.0.1:8000`. 3 POST API thực tế Grade1 Unit2, Grade3 Unit4, Grade5 Unit3 đều HTTP 200, đúng một source graph/câu và không có các chuỗi OCR AI cũ. Báo cáo `data/reports/qa/qa_llm_source_corroboration_live_20261125.json`.
- PDF gốc, Canonical JSON, Dataset production, RDF/Fuseki, Gold và chỉ mục RAG **không thay đổi** do bổ sung nghĩa này. Chỉ đọc JSON overlay ở working directory.
- Báo cáo baseline trước overlay: `data/reports/qa/student_unit_reader_pre_llm_source_corroboration_20261125.json`.
- Báo cáo quét sau overlay: `data/reports/qa/student_unit_reader_cleanup_v5.json`.

## 5. Việc còn lại

1. Để nâng chất lượng cho **691 lượt từ còn thiếu**, cần dùng model dịch thuật đủ năng lực (không phải `qwen3:0.6b` hiện tại), chạy **1 headword/1 ngữ cảnh** thay vì batch nhiều headword, gắn đối chiếu Wordlist PDF/crop và xác minh ngữ nghĩa. Không tự cài model mới/tải từ Internet trong lần này.
2. Tổ chức phê duyệt độc lập trước khi promotion các nghĩa machine-only sang Canonical/Dataset/Fuseki. Không giả mạo Gold; không tự quyết khi nhiều nghĩa hoặc ngữ cảnh mâu thuẫn.
3. Cần Gold QA theo 12 lớp và đánh giá 110 câu Silver sau thay đổi để biết cải thiện học thuật, không chỉ tăng số nghĩa được trình bày.
4. Tách bản dịch mẫu câu khỏi từ vựng, dùng validation cấu trúc câu + thực thể + thời gian + hành động và QA người học; không bắt LLM dịch mất chủ ngữ.

**Phân biệt rõ:** chỉ số **đã triển khai** là +37 lượt từ được bổ sung vào output QA nhờ nguồn Wordlist đa PDF và ứng viên LLM; chỉ số **chưa hoàn tất** là 691 lượt từ thiếu dịch, 774 mục không được người duyệt độc lập phê duyệt và Gold OCR/QA chưa đóng.


## 6. Kết quả đánh giá Silver lần này

Đã thử chạy lại \`python -m scripts.qa_grade1_12_benchmark --evaluate\` cho toàn bộ 110 câu trên code mới. Sau khoảng 110 giây mới xử lý đến **21/110**, vì mỗi ca đọc Fuseki và thực hiện TestClient. Đã **hủy lượt kiểm thử dài** để không kéo dài thêm tác vụ; 21 ca đầu chỉ là dấu vết từng câu, **không phải kết quả tổng hợp** và không được công bố tỉ lệ mới. Báo cáo 110 câu cũ ngày 24/11 được lưu bản sao ở \`data/reports/qa/grade1_12_source_silver_pre_llm_corroboration_20261125.json\`; KHÔNG dùng tỉ lệ 98/110 của ngày 24/11 làm kết quả của code mới.

Lượt cải thiện **đã nghiệm thu kỹ thuật tại thời điểm thay đổi**: 68/68 kiểm thử nhiều phân hệ thành công trước siết nguồn; sau siết nguồn 21/21 bộ kiểm thử liên quan, 170/170 lượt dựng Unit, và 3/3 HTTP API thật. Kết quả dịch tiếng Việt mới chỉ **317/1008 lượt từ**, còn 691 chưa đủ căn cứ; Gold người duyệt vẫn bằng 0.
