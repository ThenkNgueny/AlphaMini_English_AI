# AlphaMini QA — Unit Understanding có nghĩa tiếng Việt và LLM nguồn-kiểm chứng (2026-11-24)

## Bản chất lỗi
Người dùng hỏi Unit 3 – My week lớp 4 tập 1. Câu trả lời thiếu phần lớn nghĩa tiếng Việt, chứa hai mảnh OCR `lam` và `Igo to school` trong trọng tâm, và sai trọng tâm khi nói chủ yếu về sở thích.

## Nguồn PDF trực tiếp
- Nguyên bản Global Success Grade4 Vol1 SHA256 `363b9c046091818d1b37cb20d058f6c68d963b0b5332182df8820f72c19f841d` đã đối chiếu.
- PDF p24: Unit3 My week, `What day is it today?` / `It’s Monday` / `It’s Friday` và từ Monday, Tuesday, Wednesday, Thursday. Tài liệu Unit tại p24–29.
- PDF p80: Wordlist `housework` -> **việc nhà**, bản OCR `vic nhà`.
- PDF p81: Wordlist `music` -> **môn Âm nhạc**, OCR `môn Âm nhc`; `Saturday` -> **thứ Bảy**, OCR `thú Báy`.
- PDF p82: Wordlist `Sunday` -> **Chủ Nhật**, OCR `Ch Nht`; `today` -> **hôm nay**.
- Các hàng Wordlist là danh sách từ toàn cuốn theo thứ tự ABC, không phải dấu hiệu rằng từ đó tự thân thuộc Unit3. QA **chỉ ghép nghĩa với từ đã tìm thấy trong SourceBlock của Unit3**.

## Sửa dùng chung, không hardcode câu hỏi hay tên Unit
1. `src/question_answering/unit_understanding_v1.py`: thêm các mẫu giao tiếp tái sử dụng hỏi thứ/ngày và hoạt động theo ngày, chọn các từ có bằng chứng trong câu hoàn chỉnh, loại mảnh rời OCR; ghép nghĩa từ Wordlist cùng sách và hiển thị dịch AI của câu nguồn; bỏ dấu chấm lặp.
2. `src/question_answering/unit_semantic_context_v2.py`: không gom các từ OCR rời thành trọng tâm; trọng tâm từ chức năng giao tiếp có chứng cứ. Bump `CONTEXT_SCHEMA` v5->v6 để tránh lấy lại cache văn bản cũ.
3. `src/question_answering/unit_source_glossary_v2.py` (mới): kiểm tra SHA PDF, graph, dataset SHA, Unit page bounds, từ thực trong SourceBlock, rồi mới ghép Wordlist cùng bản in. Mapping máy đối chiếu hình ảnh vẫn ở trạng thái chưa Gold. Khi có nhiều nghĩa/nghĩa không rõ, không tự quyết.
4. `data/working/unit_wordlist_visual_candidates_v2/<PDF-SHA>.json` (mới): 5 bản ghi đối chiếu ảnh PDF p80–82, gắn chính xác Wordlist row, headword block, OCR gốc và nghĩa được đọc trực tiếp; nhãn MODEL_VISUAL_SOURCE_CHECKED_NOT_GOLD.
5. `src/question_answering/unit_sentence_drafts_v2.py` (mới): chỉ nhận bản dịch có nguyên PDF SHA và SourceBlock + câu tiếng Anh còn tồn tại trong cùng Unit; không đụng RDF/Fuseki, không tạo câu tiếng Anh mới.
6. `data/working/unit_translation_drafts_v2/<PDF-SHA>.json` (mới): 3 bản dịch tiếng Việt tham khảo của các câu nguồn đúng Unit3, đều nhãn AI_TRANSLATION_DRAFT_UNREVIEWED. Không được đánh dấu là publisher/human Gold.
7. `src/web/routes_chat.py` và `src/question_answering/source_unit_title_v3.py`: đi dây `ollama_enabled` từ API đến bộ chú giải/ngôn ngữ Unit. Không cho Ollama sửa sách/Unit, bằng chứng hay SPARQL.
8. `src/question_answering/unit_language_validation_v1.py`: thêm kiểm tra ngữ nghĩa weekday từ **Wordlist cùng PDF**. Từ Saturdays không thể được hiển thị thành thứ Sáu như lỗi qwen3:0.6b trước đó.

## Kết quả đầu ra QA
Unit3 My week lớp4 tập1: Chủ đề Tuần của em; trọng tâm hỏi/trả lời thứ trong tuần, thói quen hoạt động thường ngày/cuối tuần. Từ vựng được hiển thị có nghĩa tiếng Việt: music—môn Âm nhạc, saturdays—thứ Bảy (dạng số nhiều), housework—việc nhà, today—hôm nay, school—trường học, football—bóng đá. Không có lam hay Igo to school.

3 câu tiếng Anh nguyên văn từ PDF + bản dịch tham khảo AI được gắn đúng nguồn:
- I listen to music on Saturdays. — Em nghe nhạc vào các ngày thứ Bảy.
- On Saturdays, I play football. — Vào các ngày thứ Bảy, em chơi bóng đá.
- I do housework on Saturdays. — Em làm việc nhà vào các ngày thứ Bảy.

Không gắn Gold cho nghĩa/IPA/dịch do AI. Không tạo IPA nếu chưa kiểm tra. `qwen3:0.6b` còn yếu nên chỉ hoạt động như bộ gợi ý bật riêng; khi thất bại, dữ liệu Wordlist same-SHA và bản dịch nguồn-gắn nhãn sẽ không bị nó ghi đè.

## Nghiệm thu kỹ thuật
- 129/129 pytest đạt, 0 thất bại, một warning Starlette/anyio không ảnh hưởng.
- Đã guarded restart Web port8000.
- POST /api/chat kiểm tra 4 trường hợp: KB-only Ollama off, KB+RAG Ollama off, KB-only Ollama on, KB+RAG Ollama on. 4/4 HTTP200, không error, graph nguồn đơn nhất, có ≥8 evidence rows, có đủ 6 nghĩa và 3 bản dịch tham khảo, không có OCR rác và không nhầm Saturdays thành Friday.
- Báo cáo `data/reports/qa/grade4_unit3_bilingual_live_20261124.json`.
- Không sửa PDF gốc, Dataset, Canonical, RDF/Ontology, Fuseki production.

## Cần tiếp tục để mở rộng chuẩn hóa
- Đối chiếu Wordlist ảnh gốc các cuốn còn lại và thêm bản chép chuẩn độc lập. Những câu/cụm có nhiều nghĩa hoặc OCR mất chữ phải giữ trạng thái chưa được xác minh, không nhờ LLM bịa.
- P4 OCR Gold 0/192 bản chép độc lập; CER/WER vẫn chưa đo được.
- Kiểm tra câu trả lời tiếng Việt và ngữ nghĩa Unit trên tập Gold có giáo viên duyệt trước khi tuyên bố hệ thống đạt 100%.