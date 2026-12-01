# Nghiên cứu GitHub: Live Speech-to-Text từ micro AlphaMini (03/11/2026)

## Mục tiêu / điều kiện bắt buộc
Nhận âm thanh từ **micro thật của robot**, hiện văn bản tạm (partial) khi đang nói, chốt văn bản (final) khi hết câu, đẩy sang AI Assistant. Không được thay bằng micro trình duyệt khi nói tính năng của robot. Không tự cài APK/đụng firmware.

## Kết quả khảo sát mã nguồn AlphaMini Studio hiện tại
- Backend: `alphamini-web/backend/workers/windows_alpha_worker.py` dùng `RobotAudioStartRecord` rồi nhận file id PCM, chuyển file từ robot sang PC mới suy luận.
- SDK: `mini.apis.api_sound.RobotAudioStartRecord/RobotAudioStopRecord` trả về file id; tài liệu UBTECH không mô tả API PCM frame streaming cho PC: https://docs.ubtrobot.com/alphamini/python-sdk-en/mini.apis.api_sound.html
- SDK: `mini.apis.api_observe.ObserveSpeechRecognise` phát sự kiện `SpeechRecogniseResponse.text` sau khi robot nhận diện. Không xác nhận có partial transcript/sự kiện raw audio.
- UI `frontend/assistant.html` hiện trạng thái đang nghe và chỉ hiện `last_user_text` ở pha xử lý; chưa có partial-transcript stream.
- Máy nguồn CPU i5-1035G1/16 GB, đã có faster-whisper small/int8. Chưa kiểm thử đường PCM live trên robot.

## Repository đã xác thực

| Repo (link) | Thành phần dùng được | Hạn chế / kết luận |
| --- | --- | --- |
| [marklogg/mini_demo](https://github.com/marklogg/mini_demo) (file `test/demo_speech_recognize.py`) | Ví dụ Subscribe `ObserveSpeechRecognise`, nhận callback `msg.text` từ AlphaMini | **Cấp 1**: hiển thị kết quả sau từng sự kiện, không phải chữ từng từ khi đang nói; không cung cấp PCM stream |
| [williamtiu/Alpha-Mini-UBTECH-demo](https://github.com/williamtiu/Alpha-Mini-UBTECH-demo) | `robot_controller.py` listen callback của `ObserveSpeechRecognise`, chuyển vào asyncio / AI | **Cấp 1**: hợp ý tưởng gắn event vào UI/chat, vẫn là kết quả ASR firmware |
| [collabora/WhisperLive](https://github.com/collabora/WhisperLive) | **Đề xuất chính cho streaming STT trên PC:** `StreamingTranscriptionClient`, đẩy PCM từ nguồn tự quản lý; có on_partial_transcript / on_committed_transcript; server faster-whisper/CPU | **Cấp 2**: yêu cầu **luồng PCM liên tục** thật từ robot, mono 16 kHz; repo không tự mở micro AlphaMini. Ví dụ: `examples/manual_audio_chunking.py` |
| [ufal/whisper_streaming](https://github.com/ufal/whisper_streaming) | LocalAgreement để chốt transcript ổn định, backend faster-whisper | Repo thông báo đã lỗi thời từ 2025; dùng làm tham khảo thuật toán |
| [ufal/SimulStreaming](https://github.com/ufal/SimulStreaming) | Streaming STT AlignAtt, chính sách xác nhận đầu ra, TCP sample streaming | Tài liệu khuyên GPU >= 10 GB VRAM, chạy CPU quá chậm cho real-time; KHÔNG chọn mặc định trên i5 |
| [Apethor/android-micmini](https://github.com/Apethor/android-micmini) | Mẫu Android `AudioRecord` -> raw PCM s16le/mono/16 kHz qua TCP; minh họa lấy stream từ micro Android | **Phương án dự phòng** nếu cần app cài lên robot. Chỉ xác thực hoạt động trên **điện thoại Android**, chưa chứng minh tương thích firmware, mic routing, quyền cài app, tranh chấp microphone với AlphaMini; service TCP mặc định không mã hóa/không xác thực nên KHÔNG triển khai nguyên trạng |

## Đánh giá hai phương án

### A. Không cài APK — ít rủi ro, làm trước
Dùng `ObserveSpeechRecognise` -> callback chữ -> bridge trạng thái theo robot -> UI qua SSE/WebSocket. Chữ cập nhật theo **sự kiện nhận diện hoàn tất**, không cam kết hiển thị từng từ trong lúc nói. Cần thực nghiệm xem firmware phát nhiều kết quả theo từng câu hay chỉ một lần cuối câu; không gán nhãn `partial` nếu không có dữ liệu.

### B. Hiển thị văn bản khi người dùng **đang nói** — mục tiêu thực
1. **Ưu tiên xác minh không APK:** Khi SDK bắt đầu ghi âm, có thể stream/tail file PCM đang tăng kích thước trên robot thông qua tiến trình Python/port 8801 sẵn có mà không làm gián đoạn audio? Đây là **giả thuyết phải đo bằng robot**, không coi là đã hỗ trợ.
2. Nếu không thể có PCM đang ghi, đánh giá app Android AudioRecord riêng dựa trên android-micmini **sau khi đánh giá tương thích firmware, khả năng rollback và quyền riêng tư**. Không flash, không root, không auto-install.
3. PC nhận chunks PCM chuẩn hóa/resample 32k->16k nếu cần, chạy WhisperLive `StreamingTranscriptionClient`, callback partial/final; bridge SSE/WebSocket chỉ xuất session đã xác thực, UI tô chữ tạm và cố định chữ chốt.
4. Sau khi có final/endpointing VAD mới gửi câu sang AI, bảo vệ khỏi self-echo của TTS.

## Tiêu chí chấp nhận và rủi ro
- Xác minh âm đầu vào là micro robot, không phải mic PC; ký hiệu nguồn rõ trong UI.
- Bắt đầu hiện partial ngay trong lúc câu chưa kết thúc (mục tiêu độ trễ cần đo, không cam kết 100–300 ms với CPU hiện tại).
- Tiếng Việt, tiếng Anh và trộn ngôn ngữ; không nhân bản từ/câu, không gửi hypothesis chưa chốt cho lệnh điều khiển.
- Không ảnh hưởng camera, Wi-Fi, TTS, SDK và chính sách kết nối robot thủ công.
- Audio stream phải giới hạn LAN, ràng buộc robot ID/session, token và có Stop, timeout, cleanup; không mở port raw PCM không xác thực.
- Kiểm tra WER/CER trên giọng thật sau khi có dữ liệu gán nhãn; so sánh CPU load và độ trễ.
- Chưa có repo tìm thấy trong khảo sát này cung cấp sẵn **AlphaMini native microphone raw PCM streaming qua Python SDK**; không khẳng định không tồn tại.

## Kết luận
**Ghép marklogg/UBTECH SDK event (quick win) + WhisperLive (partial/final)** là hướng hợp lý nhất. Bài toán chặn là lấy **audio chunks đang phát sinh từ micro thật của AlphaMini**. Chưa tiến hành cài đặt hoặc thay đổi runtime robot.
