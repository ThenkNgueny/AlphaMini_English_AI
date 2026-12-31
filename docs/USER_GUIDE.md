# Hướng dẫn sử dụng AlphaMini English AI

Dành cho học sinh, giáo viên và thành viên demo. Cài đặt theo [SETUP_WINDOWS.md](SETUP_WINDOWS.md); mở http://127.0.0.1:8000/ khi Web đã chạy.

## 1. Học theo sách và Chat NLP

1. Mở /chat, chọn lớp, tập và Unit. Chọn KB, RAG hoặc kết hợp theo mục đích.
2. Hỏi Việt, Anh hoặc trộn hai ngôn ngữ. Có thể hỏi tiếp về đối tượng vừa học; nếu muốn đổi lớp thì xác nhận khi hệ thống hỏi.
3. Xem câu trả lời và trang PDF. Với bài tập, đọc yêu cầu, tự làm rồi xem đáp án. Câu ngoài phạm vi sách không được gắn nguồn giả.

Ví dụ để kiểm tra:
- “Unit 7 lớp 4 gồm những kiến thức nào? Cho chủ đề, từ vựng, mẫu câu, ngữ pháp và trang PDF.”
- “What does 'book' mean? Cho em nghĩa tiếng Việt, cách phát âm và ví dụ.”
- “Compare comparative adjectives and comparative adverbs in Unit 2 lớp 8. Give examples and Vietnamese explanations.”
- “Cho bài tập văn bản Looking Back Unit 10 lớp 10, trình bày đề, câu hỏi và đáp án cuối bài.”

## 2. Robot Chat và luyện phát âm

1. Mở /robot/chat. Chọn mô phỏng nếu không có robot thật. Robot vật lý cần SDK, Whisper và mạng đã cấu hình; thử BLE/Wi-Fi trước, LAN khi phù hợp.
2. Gõ câu hỏi hoặc bật mic. Cấp quyền micro. Chế độ wake word: nói Hello Mini một lần, sau đó hỏi tiếp. Nếu nhận dạng chưa chắc, kiểm tra bản nháp trước khi gửi.
3. Chọn biểu tượng loa cạnh từ vựng hoặc mục nghe để đọc đúng nội dung đó bằng TTS.
4. Dùng phần luyện phát âm trong khu vực mic khi khả dụng: nghe mẫu, nói lại, xem phản hồi. Chất lượng phụ thuộc tiếng ồn, ngôn ngữ và model; ASR không thay thế đánh giá từng âm vị.
5. Bấm Dừng nghe khi kết thúc. Cần nghiệm thu mic/loa và kết nối robot thật; mô phỏng không chứng minh âm thanh vật lý.

## 3. Các màn hình còn lại

| Màn hình | Đường dẫn | Cách dùng |
|---|---|---|
| Thư viện | /library | Chọn sách/lớp/Unit xem học liệu |
| Luyện nghe | /robot/listening | Chọn lớp, Unit/Review, Track; xem TXT và nghe TTS |
| Ôn tập | /review | Chọn phạm vi kiến thức |
| Trắc nghiệm | /review/quiz | Làm câu hỏi, kiểm tra đáp án |
| Trò chơi | /review/game | Ôn tập tương tác |
| Upload | /upload | Quản trị thêm PDF đúng lớp/tập, theo dõi ingest |
| Mapping | /mapping | Đối chiếu thực thể, quan hệ và nguồn |
| Trạng thái | /status | Kiểm tra dịch vụ, dữ liệu và RAG |
| API | /api/docs | Thành viên kỹ thuật xem OpenAPI |

Bài tập văn bản không yêu cầu hình/âm thanh không có sẵn; mục nghe riêng dùng TXT → TTS. Không tạo MP3 hay gán đáp án không có chứng cứ. Xem [Cài đặt](SETUP_WINDOWS.md) và [Kiến trúc](PROJECT_GUIDE.md).
