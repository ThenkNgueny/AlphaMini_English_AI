# KIỂM TOÁN TOÀN BỘ BASE — ALPHAMINI ENGLISH AI

Ngày: **25/11/2026**. Workspace được kiểm tra: `D:\DuAn\AlphaMini_English_AI`. Loại kiểm tra: **read-only với dữ liệu production**, xem mã nguồn, Git, Workboard, báo cáo nghiệm thu, runtime localhost và chọn một số kiểm thử. Tài liệu này là **audit do ChatGPT tổng hợp**, không phải nghiệm thu Gold của giáo viên, không tự đánh dấu task hoàn thành.

## 1. Kết luận

Dự án **đã chạy được** và có hầu hết tầng phần mềm chính: PDF ingestion → Canonical/Dataset JSON → mapping RDF/SHACL → Apache Jena Fuseki → E5 RAG → QA KB/RAG → UI web. Nhưng **chưa đủ điều kiện chốt nghiệm thu cuối cùng**, vì các nguồn chính chưa có Gold OCR độc lập, độ đầy đủ nghĩa từ/dịch câu còn thấp, Gold QA chưa được duyệt, kiểm thử hồi quy/release chưa khóa, và Git chứa nhiều thay đổi không commit.

Không gán tỷ lệ % hoàn thành cho toàn hệ thống khi chưa có checklist task đã duyệt và các chỉ số Gold. **Hoàn thành code khác với đạt nghiệm thu dữ liệu.**

## 2. Bằng chứng trực tiếp và trạng thái từng phân hệ

| Nhóm | Đã xác minh | Trạng thái |
|---|---|---|
| Nguồn học liệu | 16/16 nguồn PDF đăng ký, mỗi nguồn có PDF gốc, Canonical và Dataset; 170 unit_profiles; 12 khối lớp, số cuốn theo manifest 16 | **Có dữ liệu và cấu trúc** |
| PDF ingestion, dataset identity | Các module đọc/OCR/phân trang/idempotence, test unit, isolated E2E 7/7 theo báo cáo 21/11 | **Đã triển khai; chưa nghiệm thu fresh-OCR đầy đủ toàn bộ 16 nguồn trong một run** |
| OCR & phân loại | Auto triage 25.487 khối rủi ro qua 306 batch, 7.562 khối needs_review, 20.724 cảnh báo chất lượng OCR (nhóm có giao nhau) | **Chưa nghiệm thu dữ liệu** |
| P2 Gold source | 95 nguồn CQ có chỉ mục SHA/trang/Block, 0/95 xác nhận độc lập | **Đang chặn nghiệm thu** |
| P4 OCR CER/WER | 192 mẫu từ 16 PDF, 0/192 bản chép chuẩn đã duyệt, CER/WER=null; mục tiêu CER≤1%, WER≤2% chỉ là mục tiêu | **Chưa đo được** |
| NLP entity/coreference/relation | Có `src/mapping`, `src/structure` và test cho coreference, relation extraction, scope | **Triển khai code; độ chính xác thực tế cần Gold độc lập** |
| Canonical Assertions, SHACL, RDF/Fuseki | Isolated E2E theo báo cáo PASS; Fuseki thật HTTP200, 34 named graphs, trong đó 16 source graph | **Nền tảng hoạt động; publish overlay đã duyệt chưa hoàn tất** |
| Ontology/rule reasoning | Có ontology/SHACL, nhiều test ontology; 384 competency Gold candidates, 0 được duyệt; Gold freeze gate BLOCKED | **Code có; Gold-based validation và before/after ontology chưa đủ điều kiện** |
| E5 RAG | Báo cáo 20/11 ghi 16 indices, 2.148 chunks, 170 Units, 8 retrieval probes: Hit@1=75%, Hit@3=100% | **Chạy được; đánh giá retrieval còn quá nhỏ để kết luận chất lượng toàn hệ thống** |
| KB+RAG QA | 110 Silver thực thi; báo cáo 24/11: grounded/provenance 98/110 (89,09%), strict anchored 58/61 (95,08%), không tương đương semantic Gold | **Chức năng có; 12 ca chưa đạt theo rubric grounded Silver và chưa có Gold độc lập** |
| QA song ngữ | Audit render 170 Units; 1.008 mục từ được chọn hiển thị, 280 mục có nghĩa, 728 mục chỉ có tiếng Anh; 501 mẫu câu, 9 bản dịch có cơ sở | **Chưa đầy đủ song ngữ** |
| Bổ sung nghĩa Ollama | 774 occurrences cần xử lý: 564 OCR, 210 thiếu nghĩa, tất cả được đưa vào pipeline thử; human-approved=0 | **Bản dịch AI có shadow; chưa promotion chính thức** |
| Cơ chế phê duyệt từ | Có CSV 774 mục và pipeline SHACL→staging→Fuseki/Dataset/Canonical với rollback; production gate chặn khi 0 approved | **Code có; dữ liệu phê duyệt chưa có** |
| Web UI Upload/Chat/Mapping | Mã route và tests có mặt, Web health HTTP200, RAG status HTTP200, Fuseki ping HTTP200, Ollama API HTTP200 ngày 25/11 | **Hoạt động; chưa có chứng cứ hoàn chỉnh mọi thao tác UI qua trình duyệt ở phiên bản cuối** |
| Robot AlphaMini | Có `src/rag/engine/robot_speech.py`, chưa thấy bằng chứng nghiệm thu end-to-end trên phần cứng trong lần kiểm toán | **Chưa xác nhận tích hợp robot thực tế** |
| Release/Git | HEAD cũ ngày 17/10; 26 file Git theo dõi; 3.088 untracked, 13 modified, 6 deleted; Workboard hiện 0 task mở; 2 file tracking Hermes cũ biến mất khỏi working tree | **Chưa quản trị phiên bản bàn giao đạt chuẩn** |

## 3. Những task còn phải làm (backlog audit đề xuất)

Lưu ý: Các ID dưới đây do **lượt kiểm toán này đề xuất**, không giả mạo ID task Hermes/Workboard cũ.

| Task | Ưu tiên | Việc cụ thể | Điều kiện đóng task |
|---|---|---|---|
| AUD-P0-01 | P0 | Chặn kiểm thử tích hợp ghi trực tiếp vào production Fuseki: `tests/test_kb_sync_pipeline.py::TestFusekiIntegration` khai báo `AlphaminiEnglishAi`, chạy `sync_dataset_to_kb` và `drop_named_graph` trên graph thử. Tách sang dataset disposable cùng server hoặc skip rõ khi chưa cấu hình. | 3 ca integration chạy an toàn trên dataset thử, không đụng `/AlphaminiEnglishAi`, có báo cáo nguyên nhân ba lần fail |
| AUD-P0-02 | P0 | Lập hồ sơ phê duyệt độc lập cho P2 95 SourceBlocks và P4 192 mẫu; kiểm tra đủ SHA/trang/khối; xuất CER/WER có mẫu số từ bản chép độc lập. | Gold P2/P4 freeze hợp lệ, chỉ số CER/WER thật; trường hợp chưa đạt có sửa OCR/version và test lại |
| AUD-P0-03 | P0 | Xử lý P3 theo ưu tiên 25.487 rủi ro đã triage; tách lỗi OCR thực, lỗi phân loại, lỗi cấu trúc; các shadow P0 được chấp thuận qua chat phải qua gate cross-graph lexical rekey và publish an toàn. | Danh mục rủi ro Gold-critical được giải quyết và các correction version rõ; không gán Gold giả |
| AUD-P0-04 | P0 | Kiểm duyệt 774 nghĩa từ (564 OCR, 210 không có nghĩa), đối chiếu PDF/Wordlist và từ điển phù hợp; duyệt độc lập trước khi promotion. | 774 dòng có quyết định chấp nhận/từ chối rõ, bản được duyệt đồng bộ Canonical/Dataset/Fuseki có SHA + SourceBlock + SHACL + rollback; giảm English-only |
| AUD-P0-05 | P0 | Khôi phục task inventory/changelog/README chuẩn; loại secret/cache/output tự sinh ra khỏi Git, phân lớp untracked, commit phiên bản đầy đủ với tag release. | Mã nguồn thiết yếu được track, CI và release manifest tái lập, Git clean theo chính sách, không commit PDF/model/cache/credential ngoài ý muốn |
| AUD-P1-01 | P1 | Chạy lại full 110 Silver trên phiên bản sau các thay đổi 24–25/11, làm rõ 12 ca grounded chưa đạt, 3 ca anchor thiếu và 49 ca open annotation; bổ sung Gold QA 384 câu do người duyệt. | Có báo cáo mới ba chế độ KB-only/RAG-only/KB+RAG, cả tiếng Việt/Anh, Gold freeze; không dùng Silver giả làm Gold |
| AUD-P1-02 | P1 | Tăng độ phủ nghĩa và câu dịch có cơ sở: audit 728 English-only và 492 mẫu câu chưa có bản dịch; phải ưu tiên chất lượng hơn tỷ lệ hiển thị. | Bộ kiểm thử giáo viên review mẫu phân tầng theo lớp, Unit, loại câu; không còn nghĩa/câu dịch OCR lỗi hiển thị |
| AUD-P1-03 | P1 | Chạy end-to-end ingestion mới trên file/mẫu cách ly, re-upload trùng trang và partial update, đồng bộ SHACL+staging+Fuseki+RAG; kiểm tra metadata trang/dataset idempotence và rollback. | Biên bản E2E đầu-cuối với hash trước/sau, không tạo duplicate graph/dataset, lỗi được fail-closed |
| AUD-P1-04 | P1 | Nghiệm thu thực tế 170 Unit và ba màn hình Web Upload PDF/Chat NLP/Mapping, thay vì chỉ renderer tests. | Tạo báo cáo coverage/E2E, screenshot hoặc HTTP trace, không có vỡ UI, sai lớp/tập/Unit và không mất nguồn |
| AUD-P1-05 | P1 | RAG retrieval/grounding evaluation rộng hơn 8 probe; đo precision, recall, MRR, phạm vi grade/volume, revision drift và tốc độ, RAM khi Ollama chạy. | Benchmark nhiều nguồn nhiều lớp + so sánh KB-only, RAG-only, hợp nhất có số liệu và ngưỡng |
| AUD-P2-01 | P2 | Nếu robot vật lý là yêu cầu nghiệm thu, thử microphone/STT → QA → TTS/robot tương tác ngoài môi trường test. | Biên bản demo trên AlphaMini thật, đo latency và tỷ lệ thất bại |
| AUD-P2-02 | P2 | Hợp nhất tài liệu SRS/architecture/deploy/ops/backup/restore/logging và checklist bàn giao. | Một bộ release docs có người phụ trách, phiên bản và bước khôi phục nhất quán |

## 4. Các kiểm thử và mức chắc chắn

- Báo cáo cũ `data/reports/acceptance/acceptance_release_summary.json`: config PASS, isolated E2E PASS, `full_product_release_approved=false`. Isolated E2E **không chạy OCR mới toàn bộ 16 PDF**, mà tái sử dụng dữ liệu OCR đã có.
- Báo cáo 110 Silver từ 24/11 được giữ làm **baseline lịch sử**, **chưa chứng minh lại sau các bản sửa trình bày QA ngày 24/11**.
- Live services trên máy Windows ngày 25/11: Web health, RAG, Fuseki ping, Ollama tags đều HTTP 200; một GET tới Fuseki dataset trả HTTP 200 nhưng mất khoảng 15,7 giây.
- Tập 142 tests đã chọn kiểm tra chéo được kích hoạt; **3 test fail tập trung tại `tests/test_kb_sync_pipeline.py::TestFusekiIntegration` (ca #91–93)**. Do một bài tích hợp kéo dài, job đã **hủy** sau khoảng 4 phút, chưa có traceback cuối nên không được kết luận nguyên nhân ba fail là regression hay guard production. Các tests này có mã ghi/xóa graph trên dataset production, phải cô lập trước khi chạy lại.
- Sau khi dừng job, xác minh Fuseki **34 graph, 16 source graph, 0 graph tên test khả nghi**. Không suy ra rằng mọi dữ liệu production đã được hash lại.
- Không chạy toàn bộ 284 file Python test, không đo Gold mới và không chủ động bật production publish.

## 5. Thứ tự thực hiện ưu tiên

**Ngay trước khi sửa thêm tính năng:** AUD-P0-01 (cô lập test ghi production) và AUD-P0-05 (quản trị Git/release). Sau đó cần tiến hành đồng thời quy trình review nguồn (AUD-P0-02/03/04) với benchmark QA (AUD-P1-01/02), rồi kết thúc bằng E2E và bàn giao (AUD-P1-03/04/05).

Không nên: giả lập chữ ký human Gold, suy ra CER/WER từ Canonical=Dataset, chạy `git add .` khi có 3.088 untracked, hay dùng bộ kiểm thử ghi graph trên dataset sản xuất.

## 6. Đường dẫn nguồn

- `README.md`
- `data/reports/acceptance/acceptance_release_summary.json`
- `data/reports/acceptance/e2e_isolated_v1.json`
- `docs/qa-silver-110-ollama-gold-review-20261124.md`
- `data/reports/qa/qa_full_110_and_ollama_gold_gap_v1.json`
- `data/reports/ocr_acceptance_v1/acceptance_gate.json`
- `data/reports/ocr_acceptance_v1/completion_status_20261124.json`
- `data/reports/qa/gold_freeze_gate_v2.json`
- `data/reports/qa/vi_vocab_774_qa_audit_v4.json`
- `data/reports/qa/student_unit_reader_cleanup_v5.json`
- `data/reports/rag/e5-release-audit.json`
- `tests/test_kb_sync_pipeline.py`


## 7. Bổ sung kiểm thử ngày 25/11

Lượt retry loại `TestFusekiIntegration` (tránh ghi/xóa graph trên production) tiếp tục chạy qua các unit test đầu, nhưng bị kẹt ở một test sau khi hiển thị `........................................................................ [64%]` và thêm `27` dấu chấm thành công. Người kiểm toán hủy lượt này sau 3 phút 4 giây để không treo môi trường. Vì không có pytest final summary, **không tuyên bố toàn bộ retry pass**. Cần tách theo file, dùng per-test timeout và logging `-vv` để xác định test nào treo. Kết quả hủy không được tính là test FAIL sản phẩm, nhưng chứng tỏ **release validation runner chưa bền vững**.

**Tiêu chí đóng nghiệm thu dự án:** thông qua checklist một phiên bản Git cố định + backup/recovery; test runtime và E2E không ghi production; Gold độc lập có nguồn; đạt ngưỡng OCR/QA chấp nhận do người dùng phê chuẩn; demo ba chức năng UI và robot nếu thuộc phạm vi chính thức.
