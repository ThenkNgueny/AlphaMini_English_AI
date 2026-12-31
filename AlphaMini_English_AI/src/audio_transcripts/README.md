# Global Success audio transcripts (Git commit 21236b0)

**Nội dung nhập từ `origin/main` ngày 15/12/2026:** 1.419 tệp `.txt` (1.292 Unit, 112 Review, 15 Starter), lớp 1–12, ~607 KB dữ liệu văn bản. Commit không chứa tệp MP3 hoặc WAV.

- Các tệp nội dung nằm đúng trong `src/audio_transcripts/gs-XX/<Unit/Review/Starter>/Track ...txt`, giữ nguyên chữ hoa, cách ghi số và tên Track từ Git.
- `catalog.json` lưu **metadata và SHA-256**, không lưu nội dung transcript. Truy vấn lớp, Unit/Review và Track phải chọn đúng 1 tệp rồi mới được đọc; nếu có nhiều Track, hệ thống yêu cầu chọn.
- Kho Fuseki dùng graph tách biệt `urn:alphamini:audio-transcript-index:v1:21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3`, chỉ lưu tên, đường dẫn tương đối, lớp, loại bài, số Unit/Review, số Track, SHA, source commit và cờ `audioAvailable=false`. Tổng 21.592 triple; **không lưu nguyên văn TXT hoặc audio blob**.
- KB-only xác minh tham chiếu trong graph Fuseki trước khi mở tệp. RAG-only dùng catalog cục bộ có SHA. Hybrid ưu tiên KB và có thể sử dụng RAG-only khi metadata graph không hoạt động.
- Khi người dùng hỏi `Review 1 lớp 3 Track 55 có nội dung nghe gì?`, QA mở tệp và hiển thị nguyên văn. Khi họ bật loa robot hoặc nhấn nút nghe trên máy, hệ thống đọc bằng **TTS từ TXT**, không phát âm thanh gốc.
- Nguồn TXT được nhập nguyên trạng từ commit, **chưa đối chiếu độc lập với bản ghi âm/PDF, chưa đạt Gold của giáo viên**. Không sử dụng làm nguồn khẳng định sách PDF gốc đã được kiểm chứng.
- Không tự dịch, sinh câu tiếng Anh hoặc sửa lỗi từ dữ liệu TXT bằng LLM.
- Có 299 Track khớp nhãn Track trong PDF và 333 Track khớp đoạn bài tập/SourceBlock, tổng 632 mục được đối chiếu tập/trang/khối; 787 mục khác chưa xác định chính xác nguồn, không gán volume/page. Số Track của nhóm 333 và toàn bộ bản chép đều chưa được người duyệt xác nhận.
- Tái tạo có kiểm chứng: chạy script import TXT trước; tiếp đến build_audio_source_provenance_v1.py, enrich_audio_activity_provenance_v1.py, enrich_audio_track_number_provenance_v1.py, audit_audio_source_anchors_v1.py; sau đó mới chạy publish_audio_transcript_index_v1.py và tùy chọn --publish cho graph metadata riêng.

## Ví dụ truy vấn

- `Cho nội dung bài nghe Review 1 lớp 3 Track 55`
- `Đọc Review 1 lớp 3 Track 55`
- `Có những Track nào ở Review 1 lớp 3?`
- `Đọc Track 52 Unit 7 lớp 12`

Trang /robot/listening có lọc lớp/tập/Unit/Review/Track, xem TXT theo SHA-256, TTS máy tính và TTS robot có kiểm soát. Robot cần SDK kết nối và chỉ đọc tối đa 4.800 ký tự/lần. TXT không phải âm thanh MP3 gốc và chưa được phê duyệt Gold. Tài liệu chi tiết: docs/WORDLIST_AUDIO_COMPLETION_20261215.md.
