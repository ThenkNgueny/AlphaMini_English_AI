# AlphaMini English AI — Chỉnh lỗi thông báo IPA Unit 1 lớp 11 (24/11/2026)

## Kết luận

Câu hỏi nội dung Unit 1 – A long and healthy life (Global Success lớp 11, tập 1) từng trả danh sách 9 từ rồi ghi *Các phiên âm còn thiếu đang chờ đối chiếu nguồn PDF.* Vấn đề **không phải PDF không có phiên âm**.

Đối chiếu trực quan PDF gốc (SHA của sách lớp 11) tại:
`data/canonical/s-c5d6f203b865e84b180657af8f572b40/sources/original.pdf`, **PDF page 125, sách in trang 124**, có bảng Glossary ba cột từ tiếng Anh / IPA / nghĩa tiếng Việt.

- `data/datasets/.../dataset.json` chứa các IPA bị OCR nhận sai, ví dụ **organism** thành `/weziuebrc,/`, không đủ tin cậy để công bố như IPA gốc.
- `unit_lexical_facets_v1._verified_extra` chỉ công bố IPA đã đối chiếu ảnh PDF; trước sửa Grade11 p125 không có review ledger nên kết quả để IPA null.
- `cat giam` là chữ OCR của ô nghĩa tiếng Việt *cắt giảm*, bị ghép nhầm với ô IPA/meaning của **recipe**, không phải từ tiếng Anh. Hàng từ thật là **cut down on**.
- `unit_understanding_v1._clean_teaching_word` còn loại mọi cụm dài hơn hai token nên **cut down on** bị loại khỏi câu trả lời; mục *energy* chưa review lọt vào top 9 và tiếp tục kích hoạt thông báo IPA thiếu.

## Sửa đã thực hiện

1. Thêm review ledger theo SHA gốc, trang, SourceBlock ID, raw OCR chính xác vào `data/reviewed/unit_wordlist_image_checks/c5d6f203b865e84b180657af8f572b404bb05687af863f82c3316c38006d6b67.json` — 9 headwords có IPA/nghĩa phiên lại từ **ảnh trang PDF**, 1 ô nghĩa tiếng Việt được gắn `reject_as_headword`. File ghi rõ **MODEL_VISUAL_TRANSCRIPTION_FROM_EXACT_SHA_PDF**, không giả lập human Gold.
2. Mở rộng `src/question_answering/unit_lexical_facets_v1.py`: dữ liệu review từ chối chỉ khi toàn bộ SHA+trang+Block ID+raw headword+raw IPA+raw meaning đều khớp; không xóa SourceBlock nguồn.
3. Sửa `src/question_answering/unit_understanding_v1.py` cho phép cụm động từ ba token theo dạng hẹp verb + particle + preposition, để `cut down on` được hiện mà không chấp nhận chuỗi OCR vô nghĩa tùy tiện.
4. Viết `tests/test_grade11_unit1_wordlist_ipa_visual_v2.py` để kiểm tra SHA gốc, ledger, 9 từ, thiếu giả mạo, giữ nguyên OCR thô, và nội dung trả lời.

## Chín từ giờ hiển thị (theo ảnh PDF và chuẩn hóa ký hiệu trọng âm)

| Từ | Nghĩa | Phiên âm trong lớp hiệu chỉnh từ ảnh |
|---|---|---|
| organism | sinh vật, thực thể sống | /ˈɔːɡənɪzəm/ |
| antibiotic | thuốc kháng sinh | /ˌæntɪbaɪˈɒtɪk/ |
| press-up | động tác chống đẩy | /ˈpres ʌp/ |
| bacteria | vi khuẩn | /bækˈtɪəriə/ |
| balanced | cân đối, cân bằng | /ˈbælənst/ |
| cut down on | cắt giảm | /ˌkʌt ˈdaʊn ɒn/ |
| recipe | công thức nấu ăn | /ˈresəpi/ |
| regular | đều đặn, thường xuyên | /ˈreɡjələ/ |
| disease | bệnh | /dɪˈziːz/ |

Ảnh gốc ở `data/reports/qa/grade11_wordlist_ipa_audit/grade11_wordlist_p125_27.jpg`; các hình cắt lớn theo cột lưu cùng thư mục.

## Kiểm thử và triển khai

- `pytest -q tests/test_grade11_unit1_wordlist_ipa_visual_v2.py tests/test_unit_vocabulary_source_fallback_v1.py tests/test_source_unit_title_v3.py`: **30 passed, 0 failed**.
- Web port 8000 được khởi động lại có guard xác minh tiến trình dự án bằng `python -m scripts.start_web --restart`; không restart Fuseki/Ollama.
- Gọi HTTP thật `/api/chat` với **KB-only** và **KB+RAG**, `ollama_enabled=false`, truy vấn: `Unit 1 – A long and healthy life dạy học về cái gì`. Cả hai: HTTP 200, error null, chính xác 9 từ với IPA và nghĩa, không còn chú thích thiếu phiên âm, không có `cat giam`.
- Báo cáo API: `data/reports/qa/grade11_unit1_wordlist_ipa_live_20261124.json`.
- 16 PDF gốc, Canonical, Dataset, Fuseki, Ontology vẫn nguyên trạng. Đây là derived review layer, **không phải** 192 bản chép Gold/CER/WER đã duyệt độc lập.

## Gợi ý hệ thống

Tiếp tục rà soát các Glossary scan trang khác theo đường kiểm tra **SHA sách → PDF page → bảng ba cột → headword/IPA/meaning SourceBlocks**, ngăn OCR nhầm ô nghĩa tiếng Việt thành từ tiếng Anh; không đoán IPA bằng mô hình thay cho PDF.
