# AlphaMini English AI — OCR P2/P3/P4 sau phê duyệt của chủ dự án (24/11/2026)

## Trạng thái thực tế

**Người dùng đã đồng ý cả ba đề xuất sửa P0 qua ChatGPT.** Lệnh thực thi ghi nhận quyết định này riêng là `USER_CHAT_EXPLICIT_APPROVAL_2026_11_24`. File `p0_repair_human_review.csv` cũ còn `PENDING`; chúng tôi KHÔNG giả mạo chữ ký CSV hoặc nhập tên người duyệt độc lập. Đó là hai loại quyền/đảm bảo khác nhau.

- PDF gốc chính thức trong `data/canonical`: **16/16 SHA trùng đăng ký**. PDF thứ 17 ngoài danh mục giữ nguyên và không tham gia đo.
- **P2**: 95/95 bằng chứng CQ có provenance machine-consistent. 35/95 khối có một trong hai cờ cảnh báo, đã xem 35 ảnh crop bằng AI; 32 không thấy sai biệt chữ hiển nhiên, 1 lỗi nối từ OCR, 2 tiêu đề Unit bị tách. Sàng lọc AI **không phải** Gold được kiểm duyệt độc lập.
- **P3**: 7.562 cờ phân loại ngữ nghĩa + 20.724 cờ chất lượng OCR, trùng 2.799, hợp 25.487 khối. Hàng đợi đầy đủ `p3_merged_25487_priority.csv` đã phân loại và chia thành **306 lô không đếm trùng**, tối đa 100 SourceBlocks mỗi lô, ưu tiên 35 Gold, 2 lỗi mã hóa, 144 mẫu P4 có cảnh báo.
- **P4**: 192 mẫu/16 sách đã render PDF; **0/192 bản chép chuẩn độc lập**, `CER`/`WER` vẫn `null`; cổng nghiệm thu **BLOCKED**. Không dùng OCR so chính nó để báo 100%.
- Ontology `ontology/education.ttl`, Canonical/Dataset sản xuất và Fuseki sản xuất **không thay đổi**.

## Ba thay đổi đã được chủ dự án cho phép và kiểm thử trên bản sao cách ly

1. Lớp 9, PDF trang 63, block `d481abaf85a3e039affa2a234-p0063-b0036`: bản OCR `akite` được hiệu chỉnh thành `a kite` trong **shadow Dataset và shadow Canonical**. `raw_text` giữ đúng `akite` để audit. Cả `canonical.blocks[]` và `canonical.pages[].blocks[]` cùng được đồng bộ ở bản sao.
2. Lớp 4 tập 1, PDF trang 70, Unit 10: tạo semantic Unit title `Our summer holidays` liên kết 3 SourceBlocks gốc, không ghi đè khối `our summer`, số 10 hay `holidays`.
3. Lớp 5 tập 2, PDF trang 65, Unit 20: tương tự, giữ nguyên ba SourceBlocks, tạo `Our summer holidays`.

**Quan trọng:** sau khi truy vấn thật qua `_unit_sections` dùng Fuseki chỉ đọc, cả **Unit 10 lớp 4** và **Unit 20 lớp 5** đã có tiêu đề chính xác `Our summer holidays` trong chức năng tra cứu đang chạy. Không cần sửa lại nguồn RDF của hai Unit.

Bản thử nghiệm an toàn:
`data/working/ocr_user_approved_p0_v2/batch-b6df07b10146e8a0b6/`

Trong đó có:
- `manifest.json`: đối chiếu SHA của ba Dataset/Canonical gốc và phiên bản thử nghiệm, giấy phép user-chat riêng, quy trình rollback.
- `datasets/`, `canonical/`: 3 bản shadow theo SHA, duy trì số trang/khối.
- `ocr_text_corrections.json`: 1 sửa chữ.
- `unit_titles_overlay.json`: 2 reconstruction không làm thay đổi OCR thô.

**Kiểm thử cách ly:** `scripts.qa_user_approved_ocr_shadow_v2` xác thực 3 sách, tải được qua dataset_loader, đúng thứ tự/ID các khối, tìm được `a kite` đúng block trên bản shadow. Pipeline KB với 87 blocks lớp 9 PDF trang 63 trước/sau có **972 triples**, SHACL conforms, **0 SHACL violations**, `dry_run` hoàn toàn; đây **không chứng minh chất lượng RAG hay nghiệm thu Gold**.

## Vì sao chưa cập nhật ngay KB/Fuseki production?

Preflight đọc trực tiếp Fuseki `/AlphaminiEnglishAi` xác nhận `akite` đang nằm ở **7 triples thuộc 2 named graphs**:
- **5 triples** trong source graph của PDF SHA lớp 9, bao gồm `ex:sourceRawText` (PHẢI giữ nguyên dữ liệu OCR thô), `ex:labelEn`, `ex:prefLabel` và resource từ vựng `GS-VOCAB-akite`.
- **2 triples** trong `urn:alphamini:kb-v3:lexical-form-links`, liên quan lexical resource và `ex:normalizedLexicalForm` có định danh được suy ra từ giá trị `akite`.

Chỉ chạy SPARQL thay `ex:labelEn` không sửa lexical identity/links, tạo mâu thuẫn. Theo guard production `src/kb/publication_guard.py` cần phát hành được ủy quyền, có snapshot 2 named graphs, rebuild vocabulary/lexical graph và SHACL, đối chứng KB/RAG, rollback rồi mới áp dụng atomically. **Chưa có bước migrate đạt điều kiện đó; không vượt qua guard bằng HTTP UPDATE trực tiếp.**

Báo cáo preflight:
`data/reports/ocr_acceptance_v1/p0_fuseki_promotion_impact_v2.json`.

## Hai trường hợp mã hóa OCR đã tìm rõ nguồn ảnh

Trong `p3_encoding_two_visual_observations_v1.json`:
- Lớp 3 tập 1, PDF trang 68: `68 Unit 10 � Break time activities` là phần **footer trang**, dấu nguyên bản là en dash `–`, không phải phần từ vựng bài học.
- Lớp 5 tập 1, PDF trang 63: `VOI CUOC S�NG` là **watermark nền “VỚI CUỘC SỐNG”**, không phải bài học. Đề xuất bỏ khỏi KB/RAG retrieval mà vẫn giữ raw OCR để truy vết.
Cả hai là quan sát máy từ ảnh PDF, chưa tự động sửa nguồn sản xuất.

## Chạy lại công việc

Từ thư mục gốc `D:\DuAn\AlphaMini_English_AI`:

```powershell
.\.venv\Scripts\python.exe -m scripts.apply_user_approved_ocr_p0_v2 --accept-chat-approval
.\.venv\Scripts\python.exe -m scripts.qa_user_approved_ocr_shadow_v2
.\.venv\Scripts\python.exe -m scripts.plan_ocr_p3_merged_remediation_v2
.\.venv\Scripts\python.exe -m scripts.record_ocr_encoding_visual_v1
.\.venv\Scripts\python.exe -m scripts.audit_ocr_fuseki_promotion_impact_v2
.\.venv\Scripts\python.exe -m scripts.score_ocr_gold_review_v1 --write
```

Không dùng các báo cáo cũ có quy tắc sai “22 slot / 6 nguồn thiếu”; cấu hình đúng vẫn **16 cuốn đã đăng ký**, lớp 7–12 mỗi lớp một cuốn.

## Điều kiện cần trước nghiệm thu thật sự

1. Người duyệt đối chiếu và chép các bản chuẩn trên **192 mẫu P4** để đo CER/WER có ý nghĩa; kiểm duyệt OCR Wordlist, dấu, IPA, headings là điểm trọng yếu.
2. Duyệt bằng chứng Gold P2 dựa trên PDF thật, không suy diễn phê duyệt 3 proposal thành phê duyệt tất cả 95 blocks/384 câu hỏi.
3. Giải quyết/đóng hồ sơ 25.487 cờ rủi ro theo nhóm và kiểm định lấy mẫu đủ bao phủ.
4. Tái dựng lexical identities/links và thông qua isolated SHACL + ba nhánh kiểm thử **KB-only**, **RAG-only**, **KB+RAG**, sau đó mới có phát hành sản xuất và khóa Gold.

Báo cáo duy nhất hiển thị đầy đủ trạng thái: `data/reports/ocr_acceptance_v1/completion_status_20261124.json`.

## Kết quả cuối cùng của regression (24/11/2026)

- **109/109 tests PASS**, 0 fail, 1 cảnh báo deprecation Starlette anyio.
- Bộ test gồm OCR P2/P3/P4, user-chat shadow P0, nguồn 16 cuốn, Gold gate, readiness ontology và ba nhánh competency contract.
- **Không phải** là chứng nhận CER/WER hay release production; việc sửa lexical resource cần migration đồng bộ trước khi chạy RAG lại.
