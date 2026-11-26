# AlphaMini — Sửa hệ thống trả lời song ngữ cho TOÀN BỘ Unit Global Success (2026-11-24)

## Yêu cầu và vấn đề gốc
Người dùng yêu cầu sửa tổng quát trên mọi lớp/Unit, KHÔNG hardcode Unit 3 My week hay chỉ chuẩn bị sẵn vài nghĩa/mẫu câu. Corpus QA đang có **170 Unit từ 16 PDF chính thức, lớp 1–12**. Trước khi sửa, QA thường bỏ qua cột nghĩa OCR của Wordlist vì chỉ chấp nhận từ vựng đã review, và không xử lý đúng Wordlist nằm ngoài trang bài học.

Lỗi nguy hiểm được phát hiện trên **lớp 7 Unit 1**: mô hình qwen3:0.6b dịch `this Sunday` thành `thứ Bảy sau`. Lỗi tương tự từng xảy ra với `Saturdays` của lớp 4 Unit 3. Không được tuyên bố bản dịch LLM là Gold.

## Kiến trúc chung đã sửa (không có if theo grade/Unit/tên bài)
1. **Source selection**: QA lấy Grade/Volume/Unit và các câu/facts từ đúng registered source graph của PDF, chính xác page/SourceBlock. Bộ lọc `_clean_teaching_word`/ `_unit_example_sentences` loại mảnh OCR và chỉ nhận từ/câu có chứng cứ trong Unit. Thêm loại các chỉ dẫn worksheet như `Fill in`.
2. **Wordlist**: `src/question_answering/unit_source_glossary_v2.py` kiểm chứng SHA PDF gốc và Dataset cùng SHA; ghép từ đã có trong Unit với headword cùng PDF; cho phép `source` nằm trong Wordlist ngoài Unit khi đó là chính headword block có ID trùng và không suy gán từ vựng khác. Tất cả 16 PDF dùng cùng thuật toán. Hỗ trợ các record machine visually checked có đủ page/ID/OCR gốc nhưng *không mặc nhiên coi là human Gold*.
3. **Nghĩa tiếng Việt**: ưu tiên ảnh Wordlist đã đối chiếu, nghĩa Wordlist đã review, **nghĩa OCR chưa kiểm chứng** được hiển thị và gắn nhãn, bộ từ điển giải thích tái sử dụng trong project nếu thiếu Wordlist (nhãn không phải nghĩa in trong sách), và LLM bổ sung/khôi phục dấu với ngưỡng đối chiếu OCR. Thiếu căn cứ hiển thị rõ `chưa xác minh được nghĩa tiếng Việt`, không bịa.
4. **LLM on-demand**: `src/question_answering/unit_language_auto_v3.py` nhận **từ/câu được phép** từ mọi profile Unit; gắn Unit index, source graph, content fingerprint, trang PDF và Block ID. Chỉ gọi model khi `ollama_enabled=true`; cache bằng chứng được tạo tự động cho bất kỳ Unit nào, không phải tập tin dịch viết sẵn. `src/question_answering/unit_ollama_language_v1.py` đưa nguồn OCR của cùng Wordlist vào prompt để phục hồi dấu; model chỉ đề xuất JSON từ/câu đã khóa.
5. **Semantic gate**: `src/question_answering/unit_language_validation_v1.py` kiểm tra nghĩa từ không được đổi quá xa nghĩa OCR, cấm trả lại từ tiếng Anh nguyên xi thành nghĩa Việt, kiểm tra ngày trong tuần **trên mọi lớp** (Monday...Sunday và các dạng số nhiều). Ví dụ Sunday→thứ Bảy bị loại. Khi đọc cache cũ, mô-đun tự chạy lại cổng này. Cache tách theo model ID và phiên bản validator, nên đổi model sẽ không dùng nhầm bản nháp của model cũ.
6. **Giải nghĩa câu**: dùng bản dịch đã giáo viên kiểm tra nếu có; bản dịch AI lưu theo source content được gắn nhãn `Dịch tham khảo (AI, chưa duyệt)`. Chỉ giữ câu tiếng Anh nguồn còn chứng cứ, không cho LLM tự viết thêm câu/hướng dẫn hoặc chứng cứ.
7. **Model configuration**: `ALPHAMINI_UNIT_LANGUAGE_MODEL` chọn model Ollama **đã cài** thay vì mặc định qwen3:0.6b; `ALPHAMINI_UNIT_LANGUAGE_TIMEOUT` (giới hạn 5–120 giây) có thể điều chỉnh. Hiện chỉ phát hiện model `qwen3:0.6b` nên không bảo đảm dịch tiếng Việt đạt chất lượng. Không tự tải/cài model mới.
8. **Cache semantics**: Lưu chỉ tại `data/working/unit_language_auto_v3` (dữ liệu suy diễn); không ghi/chỉnh Source PDF, Canonical, Dataset, Ontology/RDF, Fuseki hoặc bản Gold. Có thể lưu bản nháp model cho Unit chưa từng xử lý khi người dùng bật Ollama.

## Nghiệm thu & số liệu
- Báo cáo toàn bộ 170 Unit, 12 lớp: `data/reports/qa/unit_bilingual_corpus_coverage_v3.json` được sinh bằng `python -m scripts.audit_unit_bilingual_coverage_v3`.
- Kiểm thử nguồn và cache đa lớp trong `tests/test_unit_language_corpus_v3.py`, thêm vào hồi quy QA khác.
- Báo cáo API live nhiều lớp và chế độ KB/KB+RAG, Ollama bật/tắt: `data/reports/qa/systemic_bilingual_live_multigrade_v3.json`. Cần chạy lại khi thay đổi code cuối.
- Chú ý số lượng từ có nghĩa hiển thị không tương đương nghĩa chính xác/đã duyệt. Những nghĩa OCR không có dấu là bản đọc máy, chưa đạt chất lượng giáo dục.
- Mọi đề xuất tự động phải giữ nhãn máy, không được tự đưa vào `data/reviewed` hoặc tuyên bố CER/WER/Gold đạt yêu cầu.
- Các bản ghi gắn riêng một SHA/Unit từ bước phân tích cũ là **dữ liệu dẫn nguồn**, không phải điều kiện mã `if Unit3`; hệ thống tạo và dùng bản nháp/candidate tương tự cho mọi Unit.

## Vướng mắc khách quan / điều kiện nghiệm thu còn thiếu
- Chỉ cài Ollama **qwen3:0.6b**, mô hình dịch tiếng Việt thất thường; output không được kiểm chứng thì không được hiển thị như kiến thức chuẩn. Nên dùng model dịch/ngôn ngữ mạnh hơn đã cài, đặt biến môi trường `ALPHAMINI_UNIT_LANGUAGE_MODEL` trước khi chạy Web để tăng độ phủ.
- Một phần lớn Wordlist OCR lớp 6–12 mất dấu. Độ phủ nội dung chưa phải độ chính xác giáo dục. Cần Gold chép từ PDF nguồn do người độc lập xác nhận.
- Không được tuyên bố 170 Unit được dịch 100% khi thống kê còn mục thiếu; tăng độ phủ từng Unit khi sử dụng LLM hoặc khi nạp thêm bản review là đường đi *dữ liệu*, không thay đổi mã theo từng Unit.

## Lệnh kiểm tra
```powershell
Set-Location D:\DuAn\AlphaMini_English_AI
.\.venv\Scripts\python.exe -m scripts.audit_unit_bilingual_coverage_v3
.\.venv\Scripts\python.exe -m pytest -q tests/test_unit_language_corpus_v3.py tests/test_unit_bilingual_source_llm_v2.py
```
