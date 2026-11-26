# AlphaMini — Kiểm toán OCR & bằng chứng Gold (P2–P4, 2026-11-23)

## Phạm vi và dữ liệu gốc

- **Danh mục:** 16 sách Global Success lớp 1–12 đã đăng ký SHA; lớp 7–12 mỗi lớp **một cuốn**. Không tồn tại “sáu tập 2 còn thiếu”.
- **Nguồn vật lý:** `data/canonical/s-<32-ký-tự-SHA>/sources/original.pdf`. Từng bản đã được băm SHA-256 và **16/16 khớp chính xác** với `data/collections/official_sources.json`. Mỗi nguồn có `manifest.json`, `canonical.json`, `data/datasets/ds-<16-ký-tự-SHA>/dataset.json`.
- `data/canonical` thực tế chứa 17 PDF: 16 được đăng ký và **1 ngoài danh mục** (SHA bắt đầu `8bebda2d`). Nguồn ngoài danh mục được loại khỏi thống kê QA, không bị xóa.
- **Không sửa** PDF, Canonical, Dataset, RDF/SHACL, Fuseki `/AlphaminiEnglishAi`, mẫu Gold, hoặc bất kỳ trạng thái kiểm duyệt độc lập nào.

## P2 — Bằng chứng Gold

**95 SourceBlocks bằng chứng CQ**, gồm **11 có cờ phân loại `needs_review` trực tiếp**, đã được nối và đối chiếu tự động: PDF SHA, trang trong PDF, nguồn, Block ID, văn bản của Dataset với Canonical, văn bản trong luồng OCR và hàng đợi CQ. Đạt **95/95 nhất quán metadata**. Đã tạo **82 ảnh trang PDF gốc riêng biệt** dùng trong 95 bằng chứng và bổ sung ảnh trang của mẫu P4.

PDF của 11 bằng chứng ưu tiên không có text layer đọc được bằng PyMuPDF (0 ký tự). Máy không thể suy ra chữ in đúng chỉ bằng cách so sánh Canonical ↔ Dataset, vì cả hai có thể kế thừa cùng một lỗi OCR.

**Quan sát thị giác hỗ trợ kiểm tra (không phải kiểm duyệt Gold độc lập):** 11/11 khối nằm trên các trang Unit tương ứng; **2/11 khối là tiêu đề bị tách nhiều SourceBlocks**, không thể dùng riêng khối chữ “our summer” làm **tên Unit đầy đủ**:
- Lớp 4, tập 1, trang PDF 70, Unit 10: đầu trang in **Our summer holidays**; khối `our summer`, khối số `10`, khối `holidays` được tách rời và thứ tự đọc có thể làm sai tiêu đề.
- Lớp 5, tập 2, trang PDF 65, Unit 20: đầu trang in **Our summer holidays**, phân tách tương tự.
- Chỉ tạo **đề xuất xác minh và ghép tiêu đề**, **không ghi đè SourceBlock** và không tự nhận người duyệt.

Mở **`data/reports/ocr_acceptance_v1/p2_review_gallery.html`** trực tiếp trong trình duyệt (file HTML tĩnh, không cần localhost). Bảng công tác **`p2_gold_95_review.csv`** lưu cột kiểm tra chữ, số Unit, tên Unit, trật tự đọc, nguồn PDF và ghi chú. 95/95 vẫn chờ người duyệt độc lập xác nhận chữ trên PDF.

## P3 — Hai lớp cảnh báo KHÁC NHAU

Một vấn đề quan trọng trước đây bị gộp nhầm:

| Nguồn cờ | Số SourceBlocks | Bản chất |
|---|---:|---|
| `block.needs_review` | 7.562 | Phân loại nội dung/ranh giới/từ vựng |
| `block.quality.needs_review` | 20.724 | Chất lượng nhận dạng OCR, chủ yếu `LOW_OCR_CONFIDENCE` |
| Giao của hai tập | 2.799 | Trùng đối tượng, không được tính hai lần |
| **Hợp khác nhau** | **25.487** | Cần có quyết định xử lý độc lập, không mặc nhiên sai OCR |

Cụ thể 7.562 cờ phân loại:
- `NO_CONTENT_EVIDENCE`: **4.004**, cần phân biệt phần nội dung, nhãn, header, bản quyền hoặc đồ họa.
- `AMBIGUOUS_TOKEN_OR_SENTENCE`: **2.952**, cần kiểm tra phép phân đoạn, ngắt dòng, dấu câu.
- `VOCABULARY_GATE_AMBIGUOUS`: **606**, cần đánh giá ngữ cảnh Wordlist/nghĩa từ, không tạo WordSense không có căn cứ.

Trong 20.724 cờ OCR chất lượng có **20.722 `LOW_OCR_CONFIDENCE`** và **2 `SUSPICIOUS_TEXT_ENCODING`**. Chú ý: độ tin cậy thấp **không chứng minh** văn bản bị nhận sai. Trong số 7.562 cờ nội dung, **2.268** khối vẫn có confidence OCR ≥ 0,9.

Hai bảng theo dõi **riêng**:
- `data/reports/ocr_acceptance_v1/p3_ocr_7562_triage.csv`
- `data/reports/ocr_acceptance_v1/p3_ocr_quality_20724_triage.csv`

Các dòng có `source_sha256`, số trang và `block_id`, nguyên nhân, độ ưu tiên, đề xuất sửa, đường dẫn PDF gốc, trạng thái **PENDING**. Một SourceBlock có thể xuất hiện trong **cả hai CSV**, nhưng hợp chỉ đếm một lần.

**Không tự sửa ký tự hay nhãn nội dung:** sau khi kiểm tra PDF gốc, người duyệt ghi quyết định và `corrected_text` vào bảng. Đối với sửa lỗi OCR thực sự, cần phiên bản reviewed overlay có truy vết; sau đó mới đồng bộ RDF/KB có kiểm thử hồi quy, tuyệt đối không chỉnh JSON nguồn mà không ghi lại SHA/Block trước–sau.

## P4 — Bộ đo chất lượng & cổng nghiệm thu

- Mẫu ngẫu nhiên tái lập **12 khối/sách x 16 cuốn = 192** khối (seed `20261123`), loại trang mở đầu PDF 1–5. Đã đưa mẫu từ **4 nhóm**: cảnh báo OCR-only (4), cảnh báo nội dung-only (3), cả hai (2), và sạch/đối chứng (3) cho mỗi sách.
- Bảng `data/reports/ocr_acceptance_v1/p4_stratified_ground_truth.csv`. Mở `p4_review_gallery.html` để so sách chữ trên PDF gốc với OCR.
- Chỉ tính **CER = khoảng cách Levenshtein ký tự / số ký tự bản gốc** và **WER = khoảng cách Levenshtein từ / số từ bản gốc** khi có `reference_text` do người duyệt chép từ PDF, `pdf_checked=true`, `review_decision`, tên và ghi chú đủ điều kiện.
- Phép đo giữ nguyên Unicode NFC, phân biệt hoa/thường, chỉ chuẩn hóa khoảng trắng; tổng CER/WER được tính trên toàn bộ ký tự/từ tham chiếu thay vì trung bình sai theo mẫu.
- Ngưỡng đề xuất cần đáp ứng: **CER ≤ 1%**, **WER ≤ 2%** trên mẫu độc lập và không có lỗi chưa xử lý ảnh hưởng Gold/KB. Đây là **mục tiêu**, không phải điểm đã đạt.

**Trạng thái hiện tại:** `0/192` bản chép chuẩn được phê duyệt; **CER/WER = null**, **không được kết luận đạt**. Tệp `data/reports/ocr_acceptance_v1/acceptance_gate.json` ghi rõ điều kiện chặn P2, P3, P4. Khi có chỉnh sửa OCR, cần phát hành reviewed overlay và chạy kiểm thử lại trước nghiệm thu.

## Công cụ chạy lại

Tại `D:\DuAn\AlphaMini_English_AI`:

```powershell
.\.venv\Scripts\python.exe -m scripts.execute_ocr_gold_audit_v3
.\.venv\Scripts\python.exe -m scripts.build_ocr_review_gallery_v1
.\.venv\Scripts\python.exe -m scripts.score_ocr_gold_review_v1 --write
.\.venv\Scripts\python.exe -m pytest -q tests/test_execute_ocr_gold_audit_v3.py
```

Lần chạy lại **giữ các cột kiểm duyệt** trong CSV chỉ khi nguồn SHA/trang/block/văn bản không thay đổi, không tự phê duyệt bất kỳ trường nào. Sau khi duyệt, chạy lại checker để lấy điểm CER/WER và kiểm tra cổng nghiệm thu. Không đưa các điểm máy tự so sánh vào độ chính xác Gold.

## Lưu ý nghiệm thu

- Việc đủ 16/16 nguồn PDF **không chứng nhận** OCR chính xác.
- Việc 95/95 khớp Metadata/Canonical/Dataset **không chứng nhận** chữ trên bản in chính xác.
- Một cờ `needs_review` về ngữ nghĩa **không phải bằng chứng** OCR sai.
- Lớp 7–12 mỗi lớp **một cuốn**, không truy tìm “tập 2”.
- Các quan sát thị giác máy được ghi rõ `MODEL_ASSISTED`, không ghi `human_gold_approved`.
- Không áp dụng bản sửa vào nguồn hoặc published Fuseki cho đến khi có bản kiểm duyệt và kế hoạch migration có SHA–page–block–test.



## P0 bổ sung — 35 bằng chứng Gold có cảnh báo OCR hoặc phân loại (2026-11-23)

Sau khi kiểm toán hai trường cờ độc lập, 95 bằng chứng Gold có:
- **11** `block.needs_review=true` về phân loại nội dung.
- **24** `block.quality.needs_review=true` về độ tin cậy OCR.
- **35 SourceBlocks khác nhau** cần xem ảnh ưu tiên. Không nhầm 11 cảnh báo ngữ nghĩa với toàn bộ nguồn có rủi ro nhận dạng.

`scripts.prepare_ocr_p0_gold_visual_v1` đã cắt sát vùng OCR trên PDF gốc theo tọa độ `bbox`/quy mô trang, giữ khoảng xung quanh để kiểm tra ranh giới từ. Ba contact sheets tại `data/reports/ocr_acceptance_v1/p0_gold_crop_contact_01.jpg` đến `...03.jpg` dùng để rà soát ảnh độc lập; JSON `p0_gold_35_visual_review_pack.json` liên kết SHA, trang, khối, vùng ảnh.

**Tình huống cụ thể tìm thấy khi xem ảnh P0:**
- **Tiếng Anh 9, PDF trang 63**, SourceBlock `...-p0063-b0036`: OCR **`akite`**, chữ PDF in **`a kite`**; lỗi dính khoảng trắng. Đề xuất sửa **chỉ một khối** và không đoán từ lân cận.
- **Tiếng Anh 4 tập 1, PDF trang 70, Unit 10** và **Tiếng Anh 5 tập 2, PDF trang 65, Unit 20**: tiêu đề in `Our summer holidays`, nhưng OCR tách thành các khối `our summer`, số Unit, `holidays`. Đề xuất tạo derived Unit title có 3 block provenance, KHÔNG thay nguyên bản từng khối.

Ba trường hợp đều được tạo **machine-sourced proposals** với đường dẫn PDF bản gốc, nguồn SHA-256, SHA của ảnh kiểm tra, SHA Dataset, và (các) Block ID:
`data/reports/ocr_acceptance_v1/p0_machine_repair_proposals_v1.json`.

### Duyệt sửa an toàn, không cần localhost

Mở trực tiếp trên Windows:

`D:\DuAn\AlphaMini_English_AI\data\reports\ocr_acceptance_v1\p0_repair_review_offline.html`

UI HTML chạy tại `file://`; từng đề xuất có link PDF trang gốc, ảnh cắt, text trước/sau, biểu mẫu quyết định, tên người duyệt, ngày, và các hộp xác nhận kiểm tra SHA / ký tự / bố cục và việc duyệt độc lập. Nhấn **Tải CSV quyết định kiểm tra**, đặt file tại:

`data/reports/ocr_acceptance_v1/p0_repair_human_review.csv`

Nếu không duyệt, giữ `PENDING`. File CSV mẫu ban đầu gồm 3 dòng PENDING; không có auto-approve. Sau khi người thật duyệt, chạy:

```powershell
.\.venv\Scripts\python.exe -m scripts.stage_approved_ocr_p0_v1
```

Bộ nhập sẽ bác bỏ hồ sơ sai SHA/Block ID/trang, sai nội dung PDF được chép, thay đổi text đề xuất, reviewer giả, thiếu xác nhận trực tiếp PDF hoặc thiếu lý do có nghĩa. **Ngay cả khi duyệt xong**, kết quả chỉ vào file `data/reports/ocr_acceptance_v1/p0_human_reviewed_overlay_staging_v1.json`. Không có công cụ nào tự ghi đè Dataset/Canonical/Fuseki/Gold.

Muốn tạo lại toàn bộ:
```powershell
.\.venv\Scripts\python.exe -m scripts.execute_ocr_gold_audit_v3
.\.venv\Scripts\python.exe -m scripts.build_ocr_review_gallery_v1
.\.venv\Scripts\python.exe -m scripts.prepare_ocr_p0_gold_visual_v1
.\.venv\Scripts\python.exe -m scripts.stage_p0_ocr_proposals_v1
.\.venv\Scripts\python.exe -m scripts.stage_approved_ocr_p0_v1
.\.venv\Scripts\python.exe -m scripts.build_ocr_p0_repair_workbench_v1
```
**Lưu ý:** `p0_repair_human_review.csv` được giữ nguyên khi chạy lại, trừ khi operator cố ý chọn `--reset-template` (xóa phê duyệt). Sau khi có staging đã được người duyệt xác minh mới xây dựng publish/migration có backup, SHACL + invariants, đánh giá lại Gold và ba nhánh KB/RAG; thời điểm hiện tại **không phát hành**.

