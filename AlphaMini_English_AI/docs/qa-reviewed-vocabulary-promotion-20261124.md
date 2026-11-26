# AlphaMini English AI — Data Promotion cho nghĩa từ đã duyệt (24/11/2026)

## Kết luận

Đã triển khai cơ chế **review → Canonical Assertions → SHACL → staging → Dataset/Canonical + named graph Fuseki → QA** cho toàn bộ chương trình Global Success, không hardcode tên Unit hay từ tiếng Anh.

**Bản dịch AI chưa duyệt không được tự chuyển vào dữ liệu chính thức.** Hiện có 774 dòng cần kiểm duyệt; 8 dòng đã được AI kiểm tra từ ảnh PDF nhưng chưa có phê duyệt độc lập, nên số assertion đủ điều kiện đồng bộ hiện là 0. Đây là trạng thái dữ liệu đúng, không phải lỗi của pipeline.

## Các thành phần

- `data/reviewed/vocabulary_meanings_approval_v1.csv`: file mẫu 774 dòng để người duyệt độc lập nhập kết quả. Các ô phê duyệt **để trống**, tuyệt đối không sinh chữ ký/Gold giả.
- `src/ingestion/reviewed_vocab_promotion_v1.py`: kiểm tra quyền duyệt, chữ ký dạng tên + thời điểm UTC + ghi chú + xác nhận đã mở PDF, khóa identity của từng dòng so với CSV nguồn, xác minh SHA nguyên bản PDF, SourceBlock Unit và Wordlist, đối chiếu OCR với bản ghi trong Dataset, xây Canonical Assertion và RDF Graph.
- `ontology/reviewed_vocabulary_shapes_v1.ttl`: Shape riêng cho `ex:ReviewedVocabularyAssertion`; cũng kiểm tra theo ontology SHACL gốc. Tránh dùng `ex:sourceBlockId` trên assertion vì thuộc tính này được SHACL gốc dành riêng cho SourceBlock.
- `scripts/promote_reviewed_vocab_v1.py`: trình điều phối lập kế hoạch, ghi tài liệu staging, backup, SPARQL nguồn trước khi đồng bộ, ghi graph riêng theo SHA, kiểm tra sau khi ghi, cập nhật Canonical/Dataset bằng os.replace, tự rollback nếu ghi dở.
- `src/question_answering/unit_approved_meanings_v1.py`: QA chỉ đọc nghĩa đã nhập vào Dataset chính thức, kiểm tra nguyên SHA, Unit, lớp, tập, phiên bản profile, từ, SourceBlock và `independent_human_gold=True`.
- `src/question_answering/unit_understanding_v1.py`: ưu tiên nghĩa đã duyệt độc lập hơn Wordlist OCR hoặc dữ liệu AI, hiển thị nhãn *đã đối chiếu PDF và được duyệt độc lập*.

## Tiêu chuẩn phê duyệt 1 dòng

Trước khi ghi, người có trách nhiệm cần mở PDF gốc đúng SHA, kiểm tra trang và từ/câu, sau đó cập nhật trong file CSV mẫu:
- `approved_meaning_vi`: nghĩa tiếng Việt được đối chiếu.
- `reviewer`: họ tên người kiểm tra (không chấp nhận tên chỉ có AI/bot/Ollama).
- `reviewed_at_utc`: dấu thời gian UTC hợp lệ, ví dụ `2026-11-24T08:00:00Z`.
- `pdf_checked`: nhập chính xác `YES`.
- `independent_human_confirmation`: nhập chính xác `YES` sau khi thực sự kiểm tra độc lập.
- `decision`: nhập chính xác `APPROVED_INDEPENDENT_PDF_CHECK`.
- `review_note`: ghi chú kết quả kiểm tra ít nhất 10 ký tự.

**Không** sửa các cột nhận dạng gốc như SHA, lớp, tập, Unit, Wordlist, SourceBlock, OCR đầu vào. Nếu người duyệt không xác nhận được, để `decision` trống hoặc từ chối; không tự duyệt bằng LLM.

Quy trình không thể tự chứng minh người điền CSV là ai; nó yêu cầu khai báo và đối chiếu nguồn, không thay thế chữ ký số/quy trình nhân sự. Phê duyệt nghĩa từ cũng không đồng nghĩa đã có bản chép Gold OCR độc lập để tính CER/WER cho 192 mẫu P4.

## Lệnh vận hành

Chạy trong PowerShell tại `D:\DuAn\AlphaMini_English_AI`:

```powershell
.\.venv\Scripts\python.exe -m scripts.promote_reviewed_vocab_v1 --prepare-review
.\.venv\Scripts\python.exe -m scripts.promote_reviewed_vocab_v1 --plan
```

Lệnh `--prepare-review` KHÔNG ghi đè mẫu duyệt nếu đã có file. `--plan` chỉ lập kế hoạch; khi có nghĩa đã duyệt, nó tạo thư mục staging theo run_id với manifest/backup hai bản Canonical+Dataset, Turtle và báo cáo SHACL. **Không gọi Fuseki Update trong bước plan.**

Sau khi kết quả `--plan` đạt SHACL, người vận hành được phép áp dụng:

```powershell
.\.venv\Scripts\python.exe -m scripts.promote_reviewed_vocab_v1 --apply --confirm-production
```

Khi thực sự có ít nhất một assertion hợp lệ, pipeline sẽ:
1. Kiểm tra lại PDF SHA, block/thứ trang và từng bản ghi người duyệt.
2. Kiểm tra SourceBlock thực tồn tại trong source graph Fuseki qua SPARQL ASK. RDF SourceBlock URI sử dụng **SHA 16 ký tự đầu**, còn named graph sử dụng **SHA đầy đủ** theo schema dự án.
3. Kiểm tra xung đột với bản ghi đã duyệt trước; không sửa triple OCR nguồn.
4. Đẩy RDF vào graph riêng `urn:alphamini:kb-v3:reviewed-vocabulary:<sha>` qua POST merge, không dùng PUT thay thế source graph.
5. Kiểm tra triples đã ghi, bổ sung array `reviewed_vocabulary_assertions` vào **Dataset và Canonical chính thức**, không xóa hoặc sửa một `pages[].blocks` nào.
6. Nếu bất kỳ bước nào lỗi, sử dụng backup và đúng delta RDF để rollback, báo cáo lỗi nếu có can thiệp ngoài quy trình.

Có thể khôi phục thủ công một run *chưa commit*:

```powershell
.\.venv\Scripts\python.exe -m scripts.promote_reviewed_vocab_v1 --rollback-run RUN_ID
```

Committed run không được xóa âm thầm: muốn đổi nghĩa đã duyệt phải tạo luồng sửa đổi/supersede có kiểm toán riêng.

## Kiểm thử

- `tests/test_reviewed_vocab_promotion_v1.py`: kiểm thử synthetic/temp về mẫu duyệt trống, điều kiện ký duyệt, file PDF SHA, đối chiếu Wordlist, SHACL, staging chỉ đọc, cache/idempotence, giả lập ghi vào Fuseki + Canonical/Dataset, rollback partial failure, ngăn graph xung đột, QA đọc nghĩa đã duyệt.
- Mocked approvals chỉ nằm trong các thư mục tạm của pytest. **Không có chữ ký người duyệt nào được giả lập trong 774 dòng thật.**
- Đã kiểm tra SPARQL ASK SourceBlock **trực tiếp** trên Fuseki thật (read-only) với các bản ghi protect lớp 8, private lớp 7, plaster lớp 6; khớp 3/3.
- Các bài QA được chạy chung để chắc rằng khi chưa có dữ liệu được duyệt, overlay máy hiện tại vẫn hoạt động bình thường.

## Đường dẫn báo cáo

- `data/reports/qa/reviewed_vocab_promotion_v1.json` — trạng thái gate thật, số người đã duyệt, ghi production hay chưa.
- `data/working/reviewed_vocab_promotion_v1/<run_id>/manifest.json` — manifest chỉ có khi xuất hiện assertion đủ điều kiện.
- `data/reviewed/vocabulary_meanings_approval_v1.csv` — nơi người duyệt nhập kết quả.

## Rủi ro/giới hạn

- Nhiều nguồn vẫn có OCR sai: không được suy diễn nghĩa dựa trên model confidence.
- CSV là xác nhận vận hành nội bộ, không phải chữ ký số hoặc kiểm toán danh tính người duyệt.
- Fuseki và JSON filesystem không có transaction chung thật; hệ thống dùng journal, backup, delta và rollback bù trừ. Cần tránh cập nhật ngoài quy trình khi promotion đang chạy.
- Các bản Canonical/Dataset từng được ingestion cập nhật lại trong tương lai có thể cần một bước merge lại các assertions đã duyệt theo source SHA. Không được để reingestion tự xóa annotation mà không cảnh báo.
- Gold độc lập cho OCR P4 vẫn là luồng nghiệm thu khác.
