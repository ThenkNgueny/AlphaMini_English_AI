# AlphaMini English AI — Lô 774 nghĩa tiếng Việt, OCR và Ollama (24/11/2026)

## 1. Phạm vi đã thực thi (không hardcode)
Thực hiện trên Windows tại D:\DuAn\AlphaMini_English_AI. Dữ liệu đầu vào được tự động tạo từ 170 hồ sơ Unit (16 PDF Global Success lớp 1–12). Chỉ các từ đang được chọn hiển thị bởi chính renderer QA mới vào danh sách. Mọi từ được liên kết với SHA256 PDF gốc, SourceBlock thật (cả trường hợp 11 block_id cũ rỗng được re-anchor vào chính PDF và Unit), Unit, tập, lớp, Wordlist p/block và raw OCR.

- 564 từ đang hiển thị nghĩa `OCR Wordlist, cần kiểm tra chính tả`.
- 210 từ đang hiển thị `chưa xác minh được nghĩa tiếng Việt`.
- 774 lần xuất hiện (ngữ cảnh Unit), gộp 7 bản trùng nguồn thành 767 yêu cầu model duy nhất.
- LLM đã thực sự được gọi trên 767/767 yêu cầu qua local Ollama `qwen3:0.6b`.
- 16/16 bản PDF chính thức đã SHA256 đối chiếu khi lập inventory; 0 mục bị loại vì thiếu SourceBlock sau khi re-anchor dựa trên block thật.
- Không nạp thêm/sửa PDF, Dataset, Canonical, Ontology, Fuseki; dữ liệu thử nghiệm lưu riêng.

## 2. Hậu kiểm nghiêm ngặt
| Trạng thái sau cùng | Số yêu cầu duy nhất | Xử lý |
|---|---:|---|
| AI đọc và đối chiếu trực tiếp ảnh Wordlist PDF, không phải Gold độc lập | 8 | Đưa vào shadow hiển thị kèm cảnh báo và SHA ảnh |
| Mô hình chỉ lặp lại chuỗi OCR cũ (không khôi phục) | 391 | Không tính là bản sửa, giữ OCR cũ |
| Mô hình thay đổi nghĩa/chữ quá xa OCR hoặc không đủ chứng cứ | 157 | Chờ người kiểm tra |
| Mô hình tự dịch từ tiếng Anh không có bằng chứng Wordlist xác nhận | 114 | Chờ người kiểm tra |
| Đề xuất bị loại vì nội dung không an toàn/không đủ chuẩn nghĩa Việt | 92 | Không đưa vào QA |
| Đáp án mô hình bị lặp bất thường cùng lô | 5 | Chờ rà soát, không đưa vào QA |
| **Tổng** | **767** | **0 bản được phê duyệt Gold độc lập** |

Ví dụ chất lượng mô hình quá yếu: `seven` → `lục bát`, `old` → `năm`, `ears` → `đôi mắt`, `touch` không đổi `chm`. Bộ lọc *không* coi chuỗi được chép lại là OCR đã sửa và không chấp nhận các nghĩa suy đoán không có xác nhận.

## 3. Tám nghĩa AI nhìn ảnh Wordlist gốc
Người viết báo cáo đã mở ảnh render từ PDF gốc (SHA ảnh lưu trong ledger), đối chiếu cột headword và nghĩa in trên trang gốc; đây là kiểm tra bằng mô hình AI chứ không phải giáo viên/người duyệt Gold độc lập:

| Lớp/tập | PDF trang | Từ | Nghĩa đọc từ ảnh |
|---|---:|---|---|
| 9/1 | 137 | unpleasant | không thoải mái, không vui vẻ |
| 8/1 | 138 | longevity | sự sống lâu, tuổi thọ |
| 8/1 | 139 | protect | bảo vệ |
| 8/1 | 139 | on sale | đang (được bán) hạ giá |
| 7/1 | 139 | private | riêng, tư |
| 7/1 | 140 | bumpy | lồi lõm, nhiều ổ gà |
| 6/1 | 72 | plaster | băng, gạc y tế |
| 6/1 | 72 | rock | tảng đá, phiến đá |

Ảnh render: `data/reports/qa/vi_ocr_batch_v4_pdf_visual/`; ledger mô hình nhìn ảnh: `data/working/vi_vocab_enrichment_v4/pdf_visual_model_transcriptions_v4.json` (gắn source SHA, Wordlist headword block, PDF page, image SHA).

## 4. Kiến trúc và cách tái sử dụng
- `scripts/batch_ocr_vi_enrichment_v4.py`: lập inventory, chạy nhóm Ollama có nhật ký lưu nối tiếp/resume, xuất các entries đã qua hậu kiểm.
- `scripts/finalize_vi_vocab_enrichment_v4.py`: phát hiện echo, dịch nhảm, lỗi semantic; so với Wordlist từ 16 PDF khác và 8 hình gốc đã xem. Phân loại có nguồn/không đủ nguồn; không coi điểm `confidence` là xác suất đúng.
- `src/question_answering/unit_enrichment_overlay_v4.py`: khi QA truy Unit, chỉ trả giá trị từ overlay đúng SHA PDF gốc, SourceBlock, word, Unit fingerprint và trang; với ảnh còn kiểm tra SHA ảnh, tránh đọc file giả. Không nhận nguyên văn đầu ra model từ journal.
- `src/question_answering/unit_understanding_v1.py`: gọi overlay chung cho mọi Unit và hiển thị cảnh báo rõ `AI đối chiếu ảnh Wordlist PDF gốc; chưa Gold độc lập`.
- Lưu trữ: `data/working/vi_vocab_enrichment_v4/model_results.jsonl` giữ đủ 767 bản trả lời thô; `finalized_results.json` giữ quyết định; `books/<source_sha>.json` chỉ chứa 8 giá trị đã qua đọc ảnh; `inventory.json` giữ đủ 774 liên kết nguồn.

## 5. Kiểm chứng
- Pytest: **123 passed**, 1 cảnh báo deprecation Starlette/anyio, 0 failed, gồm kiểm thử batch 774, SHA, không cho model sai được chấp nhận, dữ liệu overlay chính xác.
- Đã guarded restart Web AlphaMini cổng 8000. **6/6 API thực đạt**: lớp8 Unit7 protect ở KB-only & KB+RAG; lớp7 Unit6 private; lớp6 Unit5 plaster; lớp9 Unit5 unpleasant; lớp3 Unit2 seven phải không chứa lục bát.
- Báo cáo API thực: `data/reports/qa/vi_vocab_774_live_api_v4.json`.
- CSV hỗ trợ kiểm tra độc lập 774 dòng: `data/reports/qa/vi_vocab_774_review_v4.csv`.
- Báo cáo tổng hợp `data/reports/qa/vi_vocab_774_qa_audit_v4.json`, chi tiết phân loại `data/reports/qa/vi_vocab_enrichment_v4_summary.json`.

## 6. Giới hạn cần xử lý tiếp
**Đã chạy Ollama trên toàn bộ 774 mục, nhưng chỉ 8 nghĩa đã được AI mở ảnh nguồn kiểm tra và đưa vào shadow.** Như vậy đây KHÔNG phải 774 nghĩa chính xác đã hoàn thành. Thống kê gốc 210 từ thiếu nghĩa không biến thành 0; OCR chưa chuẩn cũng không biến thành Gold.
Mô hình cài trên máy chỉ có `qwen3:0.6b` text-only (không nhìn ảnh); không đủ năng lực để tự khôi phục Wordlist scan tiếng Việt với chất lượng an toàn. Muốn giải quyết phần còn lại cần mô hình Vision OCR đa ngôn ngữ mạnh hơn để đọc trực tiếp hàng Wordlist theo cột, mô hình dịch mạnh hơn và quy trình duyệt độc lập. Không tự ghi sai vào KB/Fuseki.
Trạng thái P4 vẫn 0/192 bản chép chuẩn độc lập; CER/WER vẫn null. Không giả mạo chứng nhận Gold.

## 7. Kiểm tra cuối sau nạp Web
- Pytest liên quan: 123/123 passed, 0 failed; một cảnh báo Starlette/anyio deprecation.
- Đã guarded restart Web port 8000; POST /api/chat 6/6 HTTP 200, đúng một source graph và có evidence: G8 Unit7 protect (KB-only & KB+RAG), G7 Unit6 private, G6 Unit5 plaster, G9 Unit5 unpleasant và G3 Unit2 seven không bị dịch bịa thành lục bát.
- Đã chạy lại audit 170/170 Unit bằng scripts.audit_unit_bilingual_coverage_v3: 800/1010 từ vẫn có nghĩa để hiển thị, 210 mục còn thiếu; số cảnh báo Wordlist OCR giảm 564 -> 556 nhờ đúng 8 mục AI đối chiếu ảnh. Vì các mục này vốn đã có nghĩa OCR, không có tăng giả tạo độ phủ 79,21%.
- File API: data/reports/qa/vi_vocab_774_live_api_v4.json.
- Sửa scripts.batch_ocr_vi_enrichment_v4.py để tự chạy lại khi đổi model mà không xóa nhật ký: kết quả gắn model name, đổi model mới thêm lượt mới và giữ lịch sử. Chưa chạy mô hình mới vì trên máy chỉ có qwen3:0.6b.
