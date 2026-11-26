# AlphaMini QA — Sửa lỗi câu hỏi nhiều ý theo tên Unit (24/11/2026)

## Tình trạng trước sửa

Input: `At the street market học về cái gì , và là unit mấy của lớp mấy`.

QA thực tế trả `reverse_unit_title_not_found`, tìm sai tên bài thành `at the street market hoc ve cai gi va` thay vì tìm `At the street market`.

Nguồn đã đối chiếu: Global Success lớp 1, tập 1, **Unit 3 – At the street market**, bắt đầu PDF trang 14.

## Nguyên nhân

1. Bộ tách tên Unit trong `src/question_answering/source_unit_reverse_title_v3.py` lấy toàn bộ từ đầu câu tới `là unit mấy`, khiến `học về cái gì và` bị ghép vào tiêu đề.
2. Bộ phát hiện yêu cầu nội dung chưa hiểu `học về cái gì` và `nói về cái gì`, nên có thể trả chỉ vị trí bài mà bỏ sót nội dung.
3. Bộ chuẩn hóa `_fold` có thể chuyển `điều` thành `ieu` thay vì `dieu`, cần xử lý câu hỏi đa biến thể.

## Nội dung đã sửa

- Phân biệt *tên Unit* và *cụm câu hỏi nội dung* qua các mẫu đầy đủ: `học về cái gì`, `học về điều gì`, `dạy học về cái gì`, `nói về cái gì`, `có nội dung gì`. Chỉ loại phần yêu cầu ra khỏi tên ứng viên; vẫn bắt buộc khớp **toàn bộ tiêu đề nguồn Fuseki**, không so trùng từng từ.
- Khi có cả yêu cầu số Unit/lớp và nội dung, đánh dấu `include_overview=True` rồi dùng nhánh tra cứu ngược để trả **đồng thời** danh tính và nội dung Unit với bằng chứng từ cùng một đồ thị.
- Không thay đổi dữ liệu PDF gốc, Dataset, Canonical, Fuseki, Ontology hay RAG index.

## Kiểm thử thực tế

Khởi động lại Web AlphaMini có guard bằng `python -m scripts.start_web --restart` (Web trên cổng 8000, không đụng Fuseki).

HTTP `POST /api/chat`, câu gốc:

- KB-only: HTTP 200; `FIND_UNIT_BY_TITLE`; error null; 1 source graph; **13 evidence rows**.
- KB+RAG: kết quả tương đương.
- Trả **Unit 3, lớp 1, tập 1, trang PDF 14–16**; chủ đề *Ở chợ đường phố*, từ `apple`, `bag`, `hat`, ví dụ từ sách: `This is my bag`, `This is my apple`, `This is my hat`.

Báo cáo API: `data/reports/qa/reverse_unit_title_compound_live_20261124.json`.

## Hồi quy mở rộng

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_reverse_unit_title_compound_content_v4.py tests/test_source_unit_reverse_title_v3.py tests/test_unit_number_and_title_compound_intent_v4.py tests/test_source_unit_title_v3.py tests/test_source_multigrade_unit_titles_v3.py
```

Kết quả: **138 passed, 0 failed**, 1 cảnh báo deprecation Starlette/anyio.

Tệp thay đổi:
- `src/question_answering/source_unit_reverse_title_v3.py`
- `tests/test_reverse_unit_title_compound_content_v4.py`
