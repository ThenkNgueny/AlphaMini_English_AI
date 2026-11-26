# AlphaMini QA — Fix câu hỏi Unit có cả số Unit và tên bài (24/11/2026)

## Lỗi xác minh trên QA thật

Input: `Unit 1 – All about me! dạy học về cái gì`

**Trước:** `error=ambiguous_unit_title`, trả 12 lựa chọn Unit 1 của 12 lớp, mặc dù đã nêu tên bài duy nhất.

**Nguyên nhân gốc:** Trong `src/question_answering/source_unit_title_v3.py`, nhánh `request.unit_number is not None` chỉ lọc `number` và bỏ qua `title`. Trường hợp có tên bài trở thành quá rộng, và trả cảnh báo trùng Unit ngay trước bước dựng hồ sơ `Unit Understanding`. Một nguyên nhân phụ là bộ route `parse_multigrade_unit_titles` có thể hiểu nhầm từ tiếng Anh `name` trong tên/chỉ dẫn bài thành yêu cầu danh mục nhiều lớp.

## Phần sửa

- Trong `source_unit_title_v3.py`, thêm `_numbered_title_tail`, `_numbered_title_matches_tail`. Khi người dùng nêu `Unit N + title`, tập ứng viên phải khớp cả hai điều kiện **trên cùng bản ghi Unit của Fuseki**, bảo toàn scope `grade/volume`.
- Hỗ trợ `-`, `–`, `—`, dấu hai chấm, tên trong ngoặc kép, hoa/thường, dấu câu, cùng các cách diễn đạt `Unit 1 lớp 5 – All about me` và `Unit 1 của sách lớp 5 – All about me`.
- OCR đôi khi dính tiêu đề dạng `MYNEWSCHOOL`; so khớp chính xác dãy từ ghép với nhãn nguồn, không so trùng một phần gây false positive.
- Nếu có số Unit và tên bài **mâu thuẫn** với sách/lớp mà người dùng nêu, trả `unit_number_title_mismatch` thay vì trả lời sai hoặc liệt kê 12 mục.
- Nếu chỉ hỏi `Unit 1 dạy học về cái gì` và không nêu tên/lớp, vẫn phải yêu cầu làm rõ; hệ thống không tự đoán lớp.
- Trong `source_multigrade_unit_titles_v3.py`, ngăn từ `name/title` trong câu hỏi nội dung một Unit bị hijack bởi route danh mục nhiều lớp khi người dùng không thực sự yêu cầu đa lớp. Các câu hỏi nhiều lớp có scope thật vẫn giữ route cũ.

**Không hardcode tên bài/grade vào code production.** Tất cả tên Unit và đồ thị dùng để chọn phải đến từ danh mục PDF đã kiểm chứng. Không sửa Canonical, OCR, Fuseki, Ontology, RAG index hoặc production source.

## Kết quả kiểm thử thực tế

Sau sửa, chạy QA thật `create_web_qa(ConversationContext()).service.ask(...)`, `analysis_mode=kb_only`:
- Câu người dùng: `error=None`, `intent=GET_UNIT_INFO`, chính xác 1 graph của Global Success **lớp 5, tập 1**.
- Nội dung: **Unit 1 – All about me!**, chủ đề tất cả về bản thân, hỏi sở thích/khả năng/địa điểm, ví dụ dựa trên sách, **12 chứng cứ** với SourceBlock, trang PDF 12–17.
- Với `Unit 1 lớp 6 – All about me! dạy học về cái gì` -> `unit_number_title_mismatch` (không đưa nhầm câu trả lời lớp 6).
- Với `Unit 1 lớp 5 – All about me! ...` và `Unit 1 của sách lớp 5 – All about me! ...` -> trả lời đúng lớp 5.
- Qua HTTP thực với FastAPI TestClient `POST /api/chat`, `kb_enabled=true`, `rag_enabled=false`, `ollama_enabled=false`, dữ liệu trả chính xác tên bài, lớp, 1 graph, chứng cứ nguồn; **không** hỏi lại.

## Hồi quy

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_unit_number_and_title_compound_intent_v4.py tests/test_source_unit_title_v3.py tests/test_unit_title_multitask_choice_v1.py tests/test_source_multigrade_unit_titles_v3.py
```

Kết quả thực thi ngày 24/11/2026: **107 passed, 0 failed, 1 Starlette/anyio deprecation warning**. Các test bảo vệ câu đã đủ số+title, title OCR joined, tiêu đề trùng, Unit không có tên, câu hỏi đa lớp, scope lớp mâu thuẫn, và nguồn trả lời `GET_UNIT_INFO`.

## Vận hành

Nếu UI AlphaMini được chạy trong một Python server **đã import module trước khi chỉnh code**, cần khởi động lại ứng dụng/uvicorn để nạp thay đổi. Bộ test TestClient tạo tiến trình mới và đã lấy code mới; không thay đổi Fuseki server.

## Tệp thay đổi

- `src/question_answering/source_unit_title_v3.py`
- `src/question_answering/source_multigrade_unit_titles_v3.py`
- `tests/test_unit_number_and_title_compound_intent_v4.py`


## Triển khai Web thực tế (sau sửa)

- Trước khởi động lại, HTTP thật tại localhost:8000 trả ambiguous_unit_title, xác nhận server đã import code cũ.
- Khởi động lại riêng Web bằng entrypoint guard python -m scripts.start_web --restart. Guard xác minh đúng PID Web thuộc dự án (19556), không chạm Fuseki/Ollama; server mới trên 8000 đã báo startup complete.
- Kiểm tra HTTP trực tiếp POST /api/chat sau restart: cùng câu hỏi, intent=GET_UNIT_INFO, error=null, Grade5 Vol1 Unit1, 1 graph và 12 source evidence.
- Cả KB-only và KB+RAG (ollama_enabled=false) đều trả lời thành công. Các trang evidence là PDF 12, 14, 15, 16, 17 và nguồn Unit bắt đầu tại 12.
- Câu mâu thuẫn Unit 1 lớp 6 – All about me! trả unit_number_title_mismatch; câu thiếu tên/lớp Unit 1 dạy học về cái gì vẫn cần làm rõ (ambiguous_unit_title).
- Trọn bộ 4 module regression: 107 passed, 0 failed, 1 cảnh báo deprecation thư viện không ảnh hưởng.
- Báo cáo HTTP kiểm tra sau restart: data/reports/qa/unit_number_title_compound_live_20261124.json.

Không thay thế danh mục nguồn, Fuseki hay corpus OCR; đây là bản sửa phân giải ý định và danh tính Unit trong tầng QA.
