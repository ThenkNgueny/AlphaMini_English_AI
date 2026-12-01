# Nâng cấp nhận diện giọng nói AlphaMini — 03/11/2026

## Đường đi thực tế

1. **Wake:** robot SDK nhận "hello mini" (nhận dạng trên robot, không qua Whisper).
2. **Command:** SDK ghi PCM mono 32 kHz trên robot và gửi file về PC qua HTTP với token ngắn hạn. PC xử lý high-pass/noise gate + Silero VAD, chuyển 16 kHz, nhận dạng bằng faster-whisper, trả về chữ cho trợ lý.
3. Nếu PC ASR không khả dụng *trước khi ghi*, hệ thống chuyển sang ASR tiếng Anh của robot. Nếu đã ghi âm mà ASR PC lỗi hoặc lọc mất tiếng, hệ thống không ghi lại/không thực thi một lệnh đoán mò.

## Các thay đổi

- Mặc định **faster-whisper small / int8 / CPU**, nâng từ base; beam search mặc định 3 thay vì greedy beam 1. Tự động fallback base nếu không tải được small. Máy khảo sát: 16 GB RAM, CPU Intel i5-1035G1, không giả định GPU.
- Giảm ngưỡng Silero VAD từ 0.62 xuống 0.50, tăng thời gian đệm âm từ 100 lên 180 ms và giảm attenuation trên những khung yếu để tránh mất phụ âm đầu/cuối. Vẫn từ chối tiếng quá nhỏ/không có giọng nói.
- **Chạy Silero một lần**, không lọc VAD kép trong Whisper. Ngôn ngữ tự nhận dạng Việt/Anh (ALPHA_ASR_LANGUAGE=auto).
- API /ingest/{token} trả **202 ngay sau khi nhận PCM**; phiên nhận dạng chạy trong luồng nền có giới hạn (tối đa 8 tác vụ). Trước đây robot chờ model xử lý đồng bộ và có thể hết hạn upload 15 giây.
- Worker đợi kết quả đến tối đa 55 giây (có cấu hình), bridge tăng timeout tương ứng. Khi quá hạn hoặc giải mã lỗi sẽ trả trạng thái lỗi, không giả là đã nhận ra tiếng nói.
- Có thêm trường voice_stats và rejected_reason trong worker trả về để phân biệt âm quá bé / VAD từ chối / ASR ra chuỗi lặp / lỗi dịch vụ.
- Khởi động chỉ tự động tải model mới khi ASR service được khởi động; không tự kết nối hay chạy lệnh trên robot.

## Cấu hình

Các biến môi trường trước khi khởi động:
- ALPHA_ASR_MODEL=small (chậm nhưng thường chính xác hơn base; trên máy RAM thấp dùng base).
- ALPHA_ASR_BEAM_SIZE=3 (1–5; cao hơn tăng CPU/độ trễ).
- ALPHA_ASR_LANGUAGE=auto (hoặc vi nếu chỉ nhận tiếng Việt, en nếu chỉ tiếng Anh).
- ALPHA_ASR_RESULT_TIMEOUT=55 (giây, worker).
- ALPHA_ASR_VAD_THRESHOLD=0.50 và ALPHA_ASR_MIN_SPEECH_MS=180.
- ALPHA_ASR_HOTWORDS_ENABLED=false: mặc định tắt vì bias các danh từ riêng có thể làm Whisper tự sinh chữ trên nền ồn.

Kiểm tra riêng ASR (không cần robot, không download model):

D:\KB\tools\alphamini-asr-venv\Scripts\python.exe alphamini-web\tests\smoke\test_multilingual_asr.py

Kiểm tra dịch vụ sau khi chạy: http://127.0.0.1:8798/health từ PC trả về model / beam / language / VAD. Khi chạy thực tế thử mỗi câu Việt/Anh trong phòng yên tĩnh và có tiếng ồn, lấy transcript đúng/sai rồi tính WER/CER. Chưa có bộ ghi âm đã gán nhãn nên **chưa kết luận được mức tăng độ chính xác thực tế trên robot**.

## Giới hạn và an toàn

- Đầu vào PCM vẫn cần robot trong cùng mạng LAN với PC; mic robot/firmware có thể giới hạn chất lượng ban đầu.
- Model small cần thêm thời gian tải lần đầu, dung lượng RAM và CPU; thời gian thực phụ thuộc máy và độ dài câu.
- Với wake word "hello mini", đường nhận dạng gốc trên robot vẫn được dùng, muốn cải thiện riêng wake detection cần đánh giá độc lập; việc đổi model Whisper không cải thiện wake.
- Tùy chọn base / ngưỡng VAD có thể dùng để so sánh A/B và rollback cấu hình; bản thay đổi nguồn có transaction NEXORA để rollback nếu cần.
