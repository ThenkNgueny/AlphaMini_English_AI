# AlphaMini English AI — Quy trình nghiệm thu Gold, kiểm thử đối chứng và truy vết luật (v2)

**Phạm vi:** Global Success lớp 1–12; cơ chế đánh giá, không thay đổi dữ liệu production. Bản ghi này phân biệt dữ liệu nguồn, kiểm thử máy Silver, Gold do con người xác minh và suy luận Ontology.

## Trạng thái nguồn và OCR

- **Danh mục đã được xác nhận:** lớp 1–2 mỗi lớp 1 cuốn, lớp 3–6 mỗi lớp 2 tập, lớp 7–12 mỗi lớp 1 cuốn. Tổng cộng **16/16 nguồn SHA đã đăng ký**, không thiếu 6 tập 2 của lớp 7–12. Đây là phạm vi chương trình theo thông tin chủ dự án xác nhận.
- Tất cả **1.624/1.624 trang** của 16 nguồn đã nhập có Dataset JSON; **89.088 khối** văn bản; **7.562** khối `needs_review`. Đủ trang **không tương đương** OCR đúng hoặc kiến thức đã duyệt.
- Thư mục cục bộ `../TaiLieu` hiện có 9 PDF; đó không phải toàn bộ 16 PDF đã có Dataset SHA đăng ký. **Không yêu cầu thêm sáu tập 2 lớp 7–12**, không nhập sách giả; nguồn đã đăng ký phải được giữ nguyên SHA và SourceBlock.
- `scripts.audit_gold_ocr_and_sources_v2` phân loại **95 SourceBlock duy nhất** đang được 384 ứng viên CQ sử dụng; **11** cần xem OCR trực tiếp, **86** nằm trên trang có khối OCR bị đánh cờ. Hàng đợi `data/qa_eval/gold_ocr_review_queue_v2.json` đưa các khối trực tiếp vào hàng ưu tiên và giữ `original_pdf_checked:false` cho đến khi người thật đối chiếu trang PDF.
- Để thêm nguồn mới: nhận PDF đầy đủ hợp lệ → xác định rõ grade/volume, SHA-256, số trang → ingest cách ly, giữ SourceBlock → kiểm tra trùng lặp/canonical/SHACL → xác minh nguồn độc lập → **sau đó** mới trình duyệt thay đổi `official_sources.json`. Tránh sửa Fuseki primary; một server cổng **3030**.

## Bộ chấm CQ đã nâng cấp

`scripts/competency_rubrics_v2.py` chứa các tiêu chí có kiểu và **mức chấm riêng**:

| CQ | Bộ chấm tự động được phép chứng minh | Những gì máy **không** được chứng nhận |
|---|---|---|
| CQ01/02 | Tên, số Unit, grade/volume, graph nguồn | Tiêu đề đã chuẩn từ bản in nếu OCR chưa duyệt |
| CQ03 | Đếm số Unit theo số cuốn **thực tế được cấu hình** cho từng lớp; kiểm tra đúng dữ liệu cấu trúc | Chưa xác nhận đúng ngữ nghĩa/số Unit từ mục lục PDF khi chưa có người duyệt |
| CQ04–06 | Đúng đoạn, block, trang, ví dụ có nguồn | Nội dung tiếng Anh đúng về mặt sư phạm |
| CQ07 | Kiểm tra câu trả lời không bịa nghĩa/IPA chưa duyệt | Chính xác nghĩa/IPA khi chưa có Gold tương ứng |
| CQ08 | Chỉ PASS nếu nêu rõ trang vượt biên, trang cuối PDF, không bịa dữ kiện | Trả về rỗng tự động được coi là đúng |
| CQ09 | Phân biệt `OUTSIDE_CONFIGURED_VOLUMES` với `SOURCE_NOT_REGISTERED`: lớp 7–12 **không có tập 2** | Không được nói “tập 2 chưa được đăng ký” hoặc đề xuất tải PDF tập 2 không tồn tại |
| CQ10 | Đủ **cả** tên Unit, câu ví dụ và toàn bộ dẫn chứng | Có một phần đáp án vẫn đạt |
| CQ11 | Phân biệt các Unit trùng tên theo **từng** grade, volume, số Unit, SHA/page/block | Chỉ khớp mặt chữ / nhập thực thể |
| CQ12 | Từng lần xuất hiện từ vựng theo đúng SHA/page/block và grade | Tự suy ra đồng nghĩa hoặc owl:sameAs |
| CQ13 | Chỉ PASS nếu yêu cầu làm rõ lớp/tập, không liệt kê nhầm 170 Unit | Trả lời mặc định một Unit khi thiếu phạm vi |
| CQ16 | Khớp chính xác trang, SourceBlock, SHA và dẫn chứng trả về | Chỉ nói “có nguồn” chung chung |
| CQ14–15 | Kiểm thử tính bất biến nhập lại và giả mạo SHA/SourceBlock trên dataset cách ly | Gold QA đối thoại hoặc nghiệm thu ngữ nghĩa |

Một ca được gán `PASS`, `FAIL` hoặc `UNSCORABLE`. Hai loại phép đo được công bố riêng: `SILVER_SOURCE_CONTRACT` (cấu trúc/dẫn chứng) và `SILVER_ABSTENTION_SAFETY` (an toàn khi thiếu căn cứ). **Không cộng hai nhóm này thành điểm Gold Accuracy.**

Lệnh thử nhanh (không ghi vào primary):

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_competency_rubrics_v2.py tests/test_gold_freeze_ocr_ontology_gate_v2.py
.\.venv\Scripts\python.exe -m scripts.audit_gold_ocr_and_sources_v2 --write
.\.venv\Scripts\python.exe -m scripts.prepare_gold_freeze_v2 --check
```

## Đóng băng Gold

Trạng thái sau tái tạo theo cấu trúc 16 cuốn: **384 ứng viên, 384 PENDING, 0 APPROVED**, 0 lỗi SourceBlock; chưa có Gold do người duyệt độc lập xác nhận. `scripts.prepare_gold_freeze_v2 --check` tạo báo cáo `data/reports/qa/gold_freeze_gate_v2.json`; cổng hiện là **GOLD_FREEZE_BLOCKED**. Không có tệp `data/gold/competency_gold_v1.json` và **không được tạo giả**.

Sau khi chuyên gia xác nhận từng case bằng PDF gốc, người duyệt có tên thật, ghi chú, `pdf_checked` và chữ ký nguồn không đổi, chạy:

```powershell
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --approve "CQ01-g01v1-vi" --reviewer "Tên người duyệt" --note "Đã xem PDF gốc và đối chiếu Unit, trang, SourceBlock, nội dung" --pdf-checked
.\.venv\Scripts\python.exe -m scripts.prepare_gold_freeze_v2 --check
# CHỈ sau khi mọi kiểm tra PASSED:
.\.venv\Scripts\python.exe -m scripts.prepare_gold_freeze_v2 --freeze
```

`--freeze` phát hành Gold + `data/gold/competency_gold_source_lock_v2.json` với SHA256 fixture, nguồn, rubric, Ontology và SHACL. Cơ chế giữ nguyên tiêu chí fail-closed. Không thể thay bước duyệt con người bằng `human_gold=True` tự động.

## Đối chứng 3 cấu hình Silver hiện tại

`scripts.competency_gold_v1 --baseline --sample-strategy stratified_balanced --limit 28` chọn **14 cặp VI/EN**, phủ 14 loại CQ, 12 grade. Mỗi mode KB-only, RAG-only và KB+RAG chạy cùng câu hỏi, `ollama_enabled=False`, đọc Fuseki trên cổng 3030. Ghi file riêng `data/reports/qa/competency_v2_final_{kb|rag|hybrid}_28.json`, không ghi production.

`scripts.compare_competency_runs_v1` từ chối so sánh nếu khác case ID, signature, rubric, SHA nguồn, chiến lược chọn mẫu, hoặc snapshot Dataset JSON. `scripts.freeze_silver_benchmark_v2` kiểm tra đồng thời cả ba file, chốt bản đánh giá **Silver**, ghi `data/reports/qa/competency_silver_three_arm_lock_v2.json`.

**Giới hạn:** không có snapshot SHA của toàn bộ graph Fuseki được xác minh độc lập; kết quả chỉ là Silver source contract, **chưa chứng minh hiệu ứng nhân quả do thay Ontology**. Cả ba mode hiện giữ cùng Ontology, nên phép chênh lệch chủ yếu đo lựa chọn tuyến truy vấn/truy xuất.

## Chặn phát hành luật suy luận trước Gold

`scripts.prepare_ontology_ablation_v2` tạo `data/reports/qa/ontology_ablation_readiness_v2.json`. Chỉ sau khi đã có Gold được chốt và hai phiên bản Ontology khác nhau, snapshot graph độc lập, SHACL hợp lệ, rubric độc lập và nguồn được kiểm soát, mới chạy so sánh trước/sau.

**Hợp đồng đề xuất cho một luật suy luận tương lai (KHÔNG tạo luật thật trong production):**

```json
{
  "derived_claim": {"subject": "SOURCE_SCOPED_RESOURCE", "predicate": "ALLOWLISTED_PROPERTY", "object": "VALUE"},
  "rule": {"id": "REVIEWED_RULE_ID", "revision_sha256": "PINNED_SHA", "status": "HUMAN_REVIEWED"},
  "premises": [
    {"source_sha256": "EXACT_PDF_SHA", "page": 1, "block_id": "EXACT_SOURCE_BLOCK",
     "assertion_status": "REVIEWED", "graph": "SOURCE_NAMED_GRAPH"}
  ],
  "proof": {"used_rule": "REVIEWED_RULE_ID", "premise_keys": ["PDF_SHA:PAGE:BLOCK"], "depth": 1},
  "shacl_conforms": true,
  "gold_lock_sha256": "FROZEN_GOLD_SHA"
}
```

Các kiểm tra bắt buộc: mọi premise tồn tại và giữ SHA; không cross-grade join nếu thiếu grade/book/unit identity; không `owl:sameAs` tự tạo; không circular proof; depth/rows/graph giới hạn; không xuất bản nếu `SHACL FAIL`, thiếu bản duyệt quy tắc, thiếu dấu vết hoặc Gold lock thay đổi. Mỗi kết luận trả về phải nêu quy tắc và tất cả nguồn tiền đề. **Hiện chưa tạo hay publish bất kỳ luật suy luận mới nào do Gold gate đang BLOCKED.**



## Kết quả kiểm tra 3-arm Silver cân bằng được khóa (28 ca)

Tập chấm cuối có **14 cặp song ngữ**, phủ cả 14 CQ hỏi đáp và đủ 12 lớp. Cả ba mode có cùng SHA fixture, chỉ mục nguồn, Snapshot Dataset JSON, rubric code, Ontology SHA; sinh câu bằng Ollama đã tắt.

| Cấu hình | PASS | FAIL | UNSCORABLE | Silver pass / scorable |
|---|---:|---:|---:|---:|
| KB-only | 17 | 11 | 0 | 17/28 = 60,7% |
| RAG-only | 4 | 24 | 0 | 4/28 = 14,3% |
| KB + RAG | 17 | 11 | 0 | 17/28 = 60,7% |

Kết quả RAG-only vs KB+RAG: 13 ca cải thiện, **0 ca hồi quy** sau khi phân biệt mã từ chối hợp lệ `glossary_entry_not_verified` với lỗi truy vấn thực. Các kiểm tra này gồm độ chính xác phạm vi/dẫn chứng và **abstention safety**; chúng không phải điểm ngữ nghĩa Gold và không phải chứng minh suy luận ontology. Cả 28/28 ca đều được chấm theo rubric Silver sau khi sửa chính xác cấu hình 16 cuốn. CQ03 đã có đầy đủ nguồn đã đăng ký theo cấu trúc sách, nhưng số Unit vẫn chờ người duyệt đối chiếu mục lục PDF gốc.

Artifact đã được khóa: `data/reports/qa/competency_silver_three_arm_lock_v2.json`. Đối chiếu từng ca:
- `data/reports/qa/competency_v2_final_rag_vs_hybrid_28.json`
- `data/reports/qa/competency_v2_final_kb_vs_hybrid_28.json`

Chương trình `scripts.triage_competency_remediation_v2` tạo `data/reports/qa/competency_remediation_v2.json` và tệp Markdown cùng tên: chỉ ra lỗi phổ biến như router/query, câu nhiều yêu cầu chưa đủ, nguồn không khớp SHA/page/block, bỏ qua làm rõ Unit cùng tên, thiếu trích dẫn. Đây là danh sách khắc phục có kiểm soát, không tự phát triển hoặc phát hành quy tắc Ontology mới.

**Kiểm thử:** các nhóm kiểm tra v2 và v1 bao gồm kiểm tra âm tính, ràng buộc ba cấu hình khóa nguồn và cặp tiếng Việt–Anh. Kiểm tra hồi quy được chạy lại sau mỗi thay đổi bộ chấm. Bộ kiểm thử bất biến CQ14–15 có 18/18 ca riêng đã đạt.

**Chốt nghiệm thu thực tế:** Gold gate vẫn `GOLD_FREEZE_BLOCKED` (384/384 chưa được người duyệt PDF gốc xác nhận). Ontology before/after vẫn `ONTOLOGY_ABLATION_BLOCKED` (chưa có after-version, Gold hay snapshot source graph cách ly). Hai cổng này không được bỏ qua dù kết quả Silver đã khóa.

## Điều kiện nghiệm thu (Definition of Done)

- Bộ đánh giá tự động có kiểm thử âm tính và báo cáo PASS/FAIL/UNSCORABLE từng CQ.
- Sáu nguồn còn thiếu được **phân loại là UNKNOWN** cho đến khi có PDF chính thống; OCR review queue rõ vị trí ưu tiên.
- Gold thực sự đóng băng chỉ sau kiểm duyệt bản PDF gốc và SHA khóa.
- KB-only/RAG-only/Hybrid đối chứng chặt, cùng Gold và cùng source/version. Đo micro/macro theo CQ, grade, language, latency, abstention và lỗi dẫn chứng.
- Hai Ontology revision khác nhau, kiểm thử snapshot nguồn cách ly, SHACL, và từng kết luận suy ra có truy vết thì mới công bố luật.

**Rủi ro:** nhận diện nhầm tập 2 của lớp 7–12, OCR header trùng với nội dung Unit, WordSense chưa duyệt, so khớp mặt chữ bị tính là suy luận, lưu ca giả Gold, RAG không trả cấu trúc SourceBlock, chênh lệch kết quả do môi trường thay đổi.
