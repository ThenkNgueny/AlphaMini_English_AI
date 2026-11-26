# AlphaMini English AI — Knowledge Base + RAG

**Kiểm kê độ bao phủ nguồn và bộ CQ/Gold QA:** xem [docs/competency-gold-coverage-v1.md](docs/competency-gold-coverage-v1.md). Chạy `python -m scripts.audit_source_coverage_v1 --write` để tạo báo cáo từng lớp/tập, rồi `python -m scripts.competency_gold_v1 --build` để tạo bộ ứng viên song ngữ có SHA/page/SourceBlock. Các ứng viên **PENDING, không phải Gold** cho đến khi người phụ trách đối chiếu PDF gốc và duyệt từng ca. Giao diện QA hiển thị nguồn đã đăng ký và không coi thiếu tập sách là bằng chứng khẳng định từ/câu không tồn tại.


**Trạng thái cập nhật:** 21/11/2026 · **Ứng dụng chạy cục bộ trên Windows.**

AlphaMini English AI khai thác sách **Global Success lớp 1–12** qua hai pipeline độc lập về xử lý nhưng chung nguồn bằng chứng:

```text
PDF Global Success
   │
   └── KB ingestion (duy nhất): OCR / text → Canonical / Dataset JSON
                                 → phân loại / Mapping → RDF / SHACL → Fuseki
                                            │
                         ┌──────────────────┴────────────────┐
                         ▼                                   ▼
                  KB Retrieval                         RAG Retrieval
               (Ontology / SPARQL)           (KB Adapter → chunks → vector/FTS5)
                         └──────────────────┬────────────────┘
                                            ▼
                         Chat / grounded answer / Robot Speech
```



## Dataset-only runtime: không cần thư mục TaiLieu

**Đã chuyển Chat, QA, KB, Mapping và RAG sang danh mục Dataset-only.**
Danh mục xác thực chính thức ở `data/collections/official_sources.json`
chứa 16 bản sách Global Success thuộc 12 lớp, ghim theo SHA-256 Dataset
và không phụ thuộc một đường dẫn PDF. Những bản Dataset thử nghiệm (ví dụ
bản lớp 6 chỉ có 38 trang) không được nhận thành sách chính thức.

```powershell
cd D:\DuAn\AlphaMini_English_AI
.\.venv\Scripts\python.exe -m scripts.check_pdf_archive_ready
.\scripts\dev_web.ps1
```

Chỉ lưu trữ/xóa **`TaiLieu` sau khi script báo READY** và bạn đã
kiểm chứng một bản sao lưu PDF ngoài dự án. Tuyệt đối không xóa
`data/collections/official_sources.json`, `data/datasets`, `data/rdf`,
`data/rag`, `data/models` hay `data/working/unit_profiles_v1`.
OCR nhập lại PDF và đối chiếu hình ảnh vẫn cần bản gốc được lưu ngoài dự án.

**Ontology chỉ có hai Turtle chính thức:**
`ontology/education.ttl` (OWL/TBox, gồm cross-grade) và
`ontology/education_shapes.ttl` (SHACL). Không tạo phiên bản bổ sung
cho cùng một loại. Tệp XML catalog của Protégé phục vụ metadata, không
phải Ontology thứ ba. Mã nguồn không tự ghi lại Fuseki production trong
thay đổi này.

Hướng dẫn sao lưu/thử loại bỏ `TaiLieu` và kiểm thử đầy đủ:
`docs/dataset-only-ontology-consolidation.md`.

**Không có pipeline nhập PDF thứ hai trong RAG.** ZIP mã nguồn RAG bên ngoài dự án chỉ dùng tham khảo; code tích hợp thực tế nằm trong `src/rag/engine/` và các Adapter `src/rag/`.

## Phạm vi dữ liệu và giới hạn đã kiểm chứng

- **16 Dataset chính thức** cho Global Success lớp 1–12 được đăng ký theo SHA-256; `TaiLieu/` chứa 16 PDF nguồn. Có **một Dataset mẫu lớp 6, 38 trang**, còn trong lịch sử Web Upload nên không xóa.
- KB lưu `data/canonical/`, `data/datasets/`, `data/rdf/v3/` và các Unit profiles tại `data/working/unit_profiles_v1/`. Đây là dữ liệu có liên kết nguồn, **không phải cache được tự động xóa**.
- **RAG E5-small đã triển khai**: 16 index (mỗi Dataset chính thức một index), bao phủ 170 Unit và 2.148 SourceBlock chunks; model offline 384d đặt tại `data/models/semantic-e5/`, cấu hình mặc định đọc từ `config/rag.yaml`. Báo cáo: `data/reports/rag/e5-corpus-sync.json`. Không dùng HashBag làm backend Chat mặc định.
- Chat có **hai công tắc KB / RAG độc lập**: chỉ KB, chỉ RAG, kết hợp KB + RAG, hoặc tắt cả hai. Ollama là công tắc tùy chọn chỉ hỗ trợ hiểu câu hỏi bằng yêu cầu có kiểu và cách diễn đạt, không sinh dữ kiện/IPA/WordSense mới. Hai nguồn được truy xuất đồng thời khi bật cả hai.
- **Tra cứu Unit hai chiều (không hardcode đáp án):** có thể liệt kê Unit theo lớp, hoặc hỏi ngược “Tên bài X là Unit mấy, lớp nào?” bằng tiếng Việt/Anh, có/không dấu ngoặc kép. Hệ thống đối chiếu đầy đủ tiêu đề từ Fuseki, trả lớp/tập/trang và SourceBlock; nếu nhiều sách trùng tên sẽ liệt kê đầy đủ, không tự chọn. Kiểm thử tự động đối chiếu cả 170 tiêu đề Unit trên 16 sách; xem `tests/test_unit_title_reverse_e2e_v3.py` và `tests/test_source_unit_reverse_title_v3.py`.
- **QA nhiều yêu cầu và chọn nguồn trùng tiêu đề:** Với câu như `“OURTETHOLIDAY” là Unit mấy/lớp mấy, dạy học về gì?`, bộ hiểu câu hỏi giữ cả hai yêu cầu; nếu tên bài xuất hiện ở nhiều sách, Chat hiện các lựa chọn nguồn và nút **Xem tất cả**. Người dùng có thể trả lời `1`, `2`, `lớp 5`, `lớp 6`, `cả hai`, hoặc `tất cả`; lựa chọn nằm trong ngữ cảnh phiên Chat/SQLite, được xác minh lại bằng Fuseki rồi mới mô tả nội dung từng Unit bằng SourceBlock. Câu hỏi khác sẽ hủy lựa chọn đang chờ. Không ánh xạ cứng tên bài → lớp/Unit. Kiểm thử tại `tests/test_unit_title_multitask_choice_v1.py`.
- **Nhóm Unit trùng tên giữa nhiều lớp (nguồn thật):** câu `Đưa cho tui 2 nhóm Unit có tên giống trong 12 lớp` được hiểu là 2 **nhóm tiêu đề**, mỗi nhóm có ít nhất 2 lớp; không phải 2 Unit hay lớp 2. `LIST_DUPLICATE_UNIT_TITLES` lấy toàn bộ danh mục Unit từ Fuseki, so sánh tên đầy đủ sau chuẩn hóa chữ hoa, khoảng trắng và dấu câu OCR, lọc theo phạm vi lớp/tập, xếp theo số lớp trùng rồi theo tên và trả từng Unit kèm graph/SourceBlock/PDF page. Có thể yêu cầu 1, 2, 3 nhóm hoặc tất cả; **không ghi cứng nhóm tên**. Hồi quy: `tests/test_source_unit_duplicate_groups_v1.py`.
- **Từ vựng nhiều ý: phát âm + các Unit có chứa từ:** câu `japan phát âm và xuất hiện ở các unit nào` được hiểu thành hai yêu cầu độc lập, truy xuất IPA từ Wordlist và vị trí Unit từ các SourceBlock đã đối chiếu ranh giới bài học (không đếm nhầm mục lục/Wordlist thành Unit). Phát âm phải có bản ghi Wordlist gắn SHA và SourceBlock; nếu chưa kiểm tra OCR, trả nhãn `OCR chưa xác minh` thay vì giả định đúng. Ví dụ Japan lớp 4/tập 1/trang PDF 81 có hiệu đính ảnh nguồn `/dʒəˈpæn/` trong `data/reviewed/v3_glossary_source_checks.json`; 13 Unit có bằng chứng văn bản từ 8 lớp, không phải 32 Unit. Phân loại áp dụng cho mọi từ đơn đúng mẫu, không viết cứng tên từ. Hồi quy: `tests/test_source_word_pronunciation_units_v1.py`.
- **Danh mục từ vựng cả lớp + một câu ví dụ cho mỗi từ:** `Cho tui tất cả từ vựng có thể học ở lớp 3, mỗi từ lấy 1 câu có chứa nó` được phân tích đồng thời thành phạm vi lớp, *toàn bộ* Wordlist đủ điều kiện, số lượng một câu/từ và nguồn PDF. Module `src/question_answering/source_grade_vocabulary_examples_v1.py` truy vấn hai tập của lớp, chuẩn hóa/khử trùng từ trong Wordlist, lấy câu tiếng Anh hoàn chỉnh chứa nguyên dạng từ trong nội dung sách cùng lớp, rồi xác minh riêng mọi ô Wordlist và SourceBlock câu bằng Fuseki read-only. Trả 15 từ/trang; cùng `session_id` gõ `tiếp` để lấy các trang tiếp (có thể dùng cho mọi lớp 1–12 và tập được nêu), không lặp từ; câu chưa có chứng cứ được đánh dấu, **không tạo hoặc trộn một câu không liên quan**. Với snapshot hiện tại của lớp 3: 175 mục Wordlist đủ điều kiện, 120 có câu phù hợp, 55 chưa có câu đạt chuẩn; số liệu có thể đổi theo Dataset và bộ lọc. Đây không phải toàn bộ các từ xuất hiện trong sách và chưa phải bộ từ vựng đã được giáo viên duyệt. Kiểm thử `tests/test_source_grade_vocabulary_examples_v1.py`.
- **QA một từ nhiều yêu cầu, không hardcode:** `Từ “colour” phát âm/nghĩa thế nào, lấy 2 câu trong lớp 7; thiếu thì báo` nhận diện một headword cụ thể và ba yêu cầu riêng, không yêu cầu `lexical_batch` của lượt trước. `src/question_answering/source_word_multifacet_v1.py` tra Wordlist theo đúng SourceBlock qua Fuseki; **chỉ công bố nghĩa/IPA đã đối chiếu ảnh PDF gắn SHA, page và block**, Wordlist OCR thô chưa đủ làm nghĩa chuẩn. Câu tiếng Anh dùng exact token và giới hạn grade/volume (1–20 câu); thiếu câu thì báo đủ số thiếu, không lấy ví dụ của lớp khác hoặc tự sinh. Chỉ RAG xử lý bằng `src/rag/word_multifacet.py` từ Dataset nguồn đã đăng ký, không mạo danh đã truy vấn Fuseki; cả hai nguồn khi bật kết hợp vẫn ưu tiên kết quả KB được xác minh. Bản sửa điều tra nguồn: Wordlist *colour* ở sách lớp 3 tập 1 trang PDF 78 đã được đối chiếu hình ảnh, hiệu đính thành `màu sắc`, `/ˈkʌlə/` trong `data/reviewed/v3_glossary_source_checks.json` với SHA + ba SourceBlock nguồn; không sửa OCR hoặc viết từ này cứng vào parser. Với 2 câu ở lớp 7, bộ tìm câu vẫn truy vấn Fuseki độc lập và chỉ báo thiếu nếu không có câu đủ tiêu chí. `GET_WORD_MEANING_IPA_EXAMPLES` lưu **hai truy vấn SPARQL Wordlist/ví dụ đã thực thi** và số chứng cứ từng ý vào `kb_telemetry.source_queries`/`source_coverage`; giao diện `Truy vấn & nguồn dữ liệu` hiển thị truy vấn, cho phép sao chép và phân biệt KB đã thực thi với RAG chỉ đọc Dataset. Khi chạy KB+RAG, KB là nguồn câu trả lời, RAG không được điền nghĩa/IPA/câu ngoài sách. Kiểm thử `tests/test_source_word_multifacet_v1.py` bao phủ nhiều từ/lớp, các trường hợp đủ/thiếu dữ liệu và cả ba chế độ.
- **Nội dung OCR/WordSense vẫn cần người duyệt.** Kiểm thử source và trích dẫn không tương đương nghiệm thu sư phạm.

**Cấu hình duy nhất của E5/RAG:** xem `docs/embedding-e5-local.md`; cài/kiểm tra model bằng `scripts/setup_e5_local.ps1`, đồng bộ tất cả sách bằng `python -m scripts.sync_e5_corpus`. Các module từ ZIP RAG gốc đã được điều chỉnh vào `src/rag/`, không triển khai ứng dụng ZIP thứ hai.

## Chạy trên Windows

Tại thư mục dự án `D:\DuAn\AlphaMini_English_AI`:

```powershell
# Chạy E5 + Web 8000 với Auto Reload và log realtime trong terminal VS Code:
.\scripts\dev_web.ps1

# Hoặc dùng hai lệnh thủ công:
. .\scripts\activate_e5_local.ps1 -Backend e5
# Web (dùng môi trường Python .venv đã chuẩn bị):
.\.venv\Scripts\python.exe -m scripts.start_web --restart

# Hoặc Web cùng cấu hình Qwen3 local:
.\scripts\start_alpha_qwen3.ps1
```

**Auto Reload cho phát triển (mặc định của `dev_web.ps1`):** chạy script một lần lúc bắt đầu phiên làm việc, sau đó giữ terminal VS Code mở. Khi lưu thay đổi file Python trong `src/` hoặc `scripts/`, Uvicorn sẽ tự nạp lại tiến trình Web trên **cùng cổng `127.0.0.1:8000`**; chờ log `Application startup complete`, rồi nhấn **F5** để xem bản mới. Nếu sửa HTML/CSS/JS, có thể cần `Ctrl + F5` để bỏ cache trình duyệt. Auto Reload không theo dõi Dataset, model E5, config hoặc Fuseki; thay đổi những phần này có thể cần đồng bộ hoặc khởi động lại. Khi tắt terminal hoặc tắt máy, vẫn cần chạy script ở phiên làm việc tiếp theo. Các launcher khác không có `--reload` vẫn chạy bình thường, không mở server thứ hai hay cổng `8001`.

Cần cấu hình **Apache Jena Fuseki** với Dataset `AlphaminiEnglishAi` tại `127.0.0.1:3030`. Để dùng Qwen cần **Ollama** tại `127.0.0.1:11434` và model local phù hợp. Môi trường OCR chuyên biệt tại `.venv-ocr/` nếu chạy ingestion. Dự án **chưa có requirements/lock thống nhất cho môi trường mới**; đừng coi `requirements-ocr.txt` là đủ cho toàn bộ ứng dụng.

| Địa chỉ | Vai trò |
|---|---|
| `http://127.0.0.1:8000/` | Tổng quan |
| `/upload` | Nhập PDF **qua KB** |
| `/chat` | Chat KB/RAG |
| `/mapping` | Tra cứu dữ liệu nguồn / RDF |
| `/status` | Trạng thái hệ thống |
| `/api/rag/status` | Trạng thái model và retriever RAG |
| `/api/rag/query` | Pipeline RAG tích hợp, dùng chứng cứ KB |
| `/api/docs` | Swagger API |

Ví dụ hỏi RAG từ nguồn KB:

```json
{
  "question": "Lớp 6 tập 2 Unit 11 nói về Reduce, Reuse, Recycle?",
  "grade": 6,
  "volume": 2,
  "unit": 11,
  "generation_mode": "deterministic",
  "top_k": 5
}
```

Gửi JSON này tới `POST /api/rag/query`.

## Nghiệm thu cấu hình, E2E và QA lớp 1–12 (21/11/2026)

**Một hợp đồng cấu hình chính:** `config/app.yaml` điều khiển phiên bản Web `0.11.0`, cổng `8000` và Fuseki production `AlphaminiEnglishAi:3030`; `config/rag.yaml` xác định E5-small (384d). `src/runtime_contract.py` từ chối cấu hình sai/khác nguồn. Cả Web mặc định và launcher Qwen3 đều dùng `scripts.start_web --restart` khi cần mở trong terminal có log.

- Nghiệm thu tổng hợp một lệnh: `.\scripts\run_acceptance.ps1` (báo cáo `data/reports/acceptance/acceptance_release_summary.json`).\n- Kiểm tra cấu hình (chỉ đọc): `.\.venv\Scripts\python.exe -m scripts.check_runtime_contract`
- Nghiệm thu E2E với một Fuseki Java **hoàn toàn tạm và riêng biệt**: `.\.venv\Scripts\python.exe -m scripts.acceptance_e2e_isolated`
- Bộ câu hỏi cố định **110 câu, lớp 1–12, hai ngôn ngữ và 9 dạng + liên lớp**: `data/qa_eval/grade1_12_source_silver_v1.json`.
- Chạy đánh giá: `.\.venv\Scripts\python.exe -m scripts.qa_grade1_12_benchmark --evaluate`.
- Báo cáo: `data/reports/acceptance/e2e_isolated_v1.json` và `data/reports/qa/grade1_12_source_silver_report.json`.

Tập câu hỏi là **SILVER (nguồn thực, chưa giáo viên duyệt)**, không thay thế GOLD. **Kết quả sau sửa QA 21/11/2026:** Fuseki E2E thử nghiệm đạt 7/7 (chạy lại xác minh riêng), QA thực thi đủ 110/110 câu. **Có nguồn hợp lệ 96/110 (87,3%), đạt cả nguồn và mốc nội dung 58/61 (95,1%)**; 49 câu chưa có đáp án GOLD độc lập, nên không thể công bố hệ thống đạt 95% độ chính xác sư phạm toàn bộ. Truy vấn trang, ví dụ, đếm Unit và trang không tồn tại đã khắc phục lên 12/12 cho từng nhóm; vẫn còn 14 ca thiếu dẫn chứng và các nhãn cần giáo viên duyệt. Xem `docs/acceptance-e2e.md`, `data/reports/qa/grade1_12_remediation_queue.md`, và chạy `./.venv/Scripts/python.exe -m scripts.qa_remediation_backlog` để lập backlog. Không điều chỉnh câu chuẩn hay làm giả nghĩa/IPA để nâng điểm.

## Kiểm thử và an toàn dữ liệu

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_original_rag_kb_bridge_v1.py tests/test_original_rag_chat_mode_v1.py tests/test_rag_language_only_v1.py tests/test_chat_independent_sources_v1.py tests/test_rag_native_public_api_v1.py tests/test_original_rag_chat_ui_v1.py -q
```

**Không bật `ALPHAMINI_PRODUCTION_PUBLISH_APPROVED` để chạy test.** Bài kiểm thử ghi/xóa graph cần Fuseki thử nghiệm độc lập; Fuseki production chỉ nên được đọc khi chưa có phê duyệt phát hành RDF.

Các báo cáo lịch sử và bản backup cũ đã được chuyển khỏi source; phần cần phục hồi nằm ở `D:\AlphaMini_Archives\AlphaMini_English_AI_20261120_cleanup_v1`.

**Nghiệm thu tiếp theo:** kiểm tra toàn bộ luồng Web/Fuseki trên máy thực và duyệt thủ công WordSense, IPA/OCR; chỉ mục E5 170/170 Unit đã đồng bộ nhưng không tương đương 100% nội dung sư phạm đã duyệt.
