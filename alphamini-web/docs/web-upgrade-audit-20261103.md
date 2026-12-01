# Đánh giá nâng cấp AlphaMini Studio Web — 03/11/2026

## Phạm vi và trạng thái

Kiểm tra mã nguồn thực tế trên workspace `alphamini-web` (không phải phiên bản ngoài Internet): `frontend/{index,control,assistant,camera,listening}.html`, `frontend/premium.css`, `backend/bridge.py`, `backend/workers/windows_alpha_worker.py`, `backend/multilingual_asr_service.py`, bộ đóng gói `tools/build_portable_release.py`, `tools/portable/start-portable.ps1`, `tools/portable/check-portable.ps1` và `tests/smoke/*`. Web/SDK/ASR ở trạng thái **OFF** khi kiểm tra. Đây là **code audit**, chưa có bài benchmark tải đa robot hoặc kiểm thử toàn bộ UX bằng browser trên màn hình thật trong lượt này.

### Chức năng đã có

- 5 trang: Connection/Provisioning, Control + shared action queue + diagnostics, AI Assistant + provider + Smart ASR, Camera real-frame verification, Listening Lab.
- Có responsive CSS `premium.css` nhúng dưới id `alphamini-premium-ui`, phần tử điều hướng chung, vài chỗ dùng ARIA và `prefers-reduced-motion`. Không nên đánh giá rằng UI hoàn toàn chưa được thiết kế.
- Có xác thực PIN phiên, `HttpOnly` cookie `SameSite=Strict`, rate-limit đăng nhập, SSE cho một phần sự kiện, hiển thị robot online, điều khiển hàng đợi, kết quả camera có xác minh JPEG, âm lượng Android có nhãn xác minh.
- Bản Windows x64 portable mới đóng gói CPU Whisper base/small và đã load offline trong smoke test trên máy nguồn.

## Lỗi / thiếu sót xác minh cụ thể

### P0: cấu hình Smart ASR không được khôi phục khi khởi động lại
- `backend/bridge.py`: `_update_assistant_config` cho lưu `asr_language`, `asr_lesson_mode`, `asr_vocabulary` và `_save_assistant_config` ghi chúng vào JSON.
- Nhưng `_load_assistant_config` tại dòng khoảng 585 chỉ đọc `provider, wake_word, wake_mode, auto_listen, wake_window_ms, command_window_ms, max_reply_chars, system_prompt`; **không đọc** ba khóa ASR mới.
- Hậu quả: Khi web khởi động lại, người dùng có thể thấy cấu hình nhận diện chuyển về mặc định `auto/general/no vocabulary` dù đã Save.
- Sửa: cập nhật whitelist khi load, validate schema, round-trip test `save → restart/load → GET config`.

### P0: thiếu thành phần camera trong ZIP portable 03/11
- `backend/workers/windows_alpha_worker.py::_camera_stream_loop` mở `tools/camera/silent_preview.dex` và fail nếu thiếu; mã chính đã vô hiệu hóa TakePicture/CMD9 có tiếng màn trập, dùng Sauron template-preview.
- `tools/build_portable_release.py` chỉ copy `backend/`, `frontend/`, `sdk/`, portable scripts, mẫu MP3 và config; **không copy** `tools/camera/silent_preview.dex`.
- Đã kiểm tra trực tiếp: `alphamini-web/tools/camera/silent_preview.dex` **có** trên source, `alphamini-web/releases/AlphaMini-Studio/tools/camera/silent_preview.dex` **không có**.
- Hậu quả: Camera preview trong bản portable phát hành **không thể bắt đầu bằng đường Sauron hiện tại** (mặc dù preview trong source có thể chạy nếu robot hỗ trợ).
- Sửa: allowlist đúng **một** asset cần thiết theo đường dẫn, tránh mang theo tooling smali/dex nghiên cứu; kiểm tra hash, license/phân phối cho helper DEX, thêm acceptance test trên ZIP đã giải nén. Đừng bật lại CMD9/snapshot gây âm thanh.

### P1: chẩn đoán chưa theo từng thành phần
- `/api/health` của `bridge.py` chỉ trả bridge `ok`, SDK metadata và thông tin auth; giao diện Control có `diagnose()` nhưng chủ yếu đo HTTP/latency bridge.
- Web online không đồng nghĩa worker, Whisper, robot, camera, Wi-Fi/BLE và TTS đã sẵn sàng. Đề xuất `/api/system/health` tổng hợp health checks, readiness, last_error, age, bounded-timeout, không block UI; UI dashboard trạng thái phân biệt `online/degraded/offline`.

### P1: thiếu giám sát chất lượng micro/ASR thật trên UI
- ASR backend đã trả `voice_stats`, `rejected_reason`, `requested_language`, `language_probability` và `transcribe_seconds`, nhưng trợ lý UI chỉ hiển thị transcript cuối ở phase `thinking` và message cuối.
- Đề xuất panel chọn robot với file-duration, PCM bytes, RMS/peak, VAD seconds, reject reason, requested/detected language, ASR latency p95, hướng dẫn lỗi cụ thể. `language_probability` **không phải độ chắc chắn của toàn văn bản**. Không công bố waveform real-time khi chưa có raw audio stream.

### P1: dữ liệu hội thoại chưa có lịch sử bền vững / theo phiên
- `frontend/assistant.html`: `transcripts = new Map()` trong RAM browser, `arr.slice(-10)`. `backend/bridge.py` lưu `_assistant_sessions` trong RAM, `history[-12:]` và dùng vài lượt gần nhất cho câu trả lời; `/assistant/history/clear` xóa bộ nhớ.
- Đề xuất opt-in SQLite lưu theo robot/phiên/bài học, export JSON/CSV, xóa & retention dễ dùng, bảo vệ quyền riêng tư khi lưu dữ liệu học sinh. Tắt lưu mặc định trừ khi giáo viên đồng ý.

### P1: Smart ASR config hiện GLOBAL
- Trang Assistant và `_assistant_config` dùng cấu hình toàn cục: đổi `English/Alphabet` làm thay đổi cho mọi robot, không phù hợp khi mỗi Mini dạy lớp/môn khác nhau.
- Đề xuất profile theo `robot_id` hoặc session với fallback về global, hiển thị rõ cột đang chọn để tránh nhầm.

### P1: khả năng đa máy / firewall camera
- Sauron preview tạo socket callback `listener.bind(('0.0.0.0', 0))`: dùng cổng inbound ngẫu nhiên trên PC. Robot phải kết nối ngược về PC.
- Hướng dẫn portable hiện nhấn mạnh cổng 8765 và 8798 nhưng chưa giải thích quyền firewall cho TCP callback động của camera. Cần hướng dẫn inbound theo ứng dụng hoặc chọn/cấu hình port camera cố định, hạn chế phạm vi LAN; không mở port với public network.

### P1: kiểm thử và cấu trúc code
- `backend/bridge.py` khoảng 237 KiB/5030 dòng; Windows worker khoảng 4100 dòng; `control.html` ~112 KiB với nhiều style/script inline, `premium.css` ~21 KiB được nhúng vào 5 trang.
- Có 6 file test smoke chủ yếu tính năng; chưa thấy bộ test browser tương tác E2E, screenshot/visual regression và kiểm thử vận hành đa robot bền bỉ.
- Đề xuất tách module `auth/config/fleet/actions/assistant/asr/camera/listening`, thống nhất UI components/tokens, có test end-to-end (Playwright), accessibility, responsive 390/768/1440px và visual regression. Giữ API backwards compatible khi refactor.
- Các trang vừa nhận `EventSource('/api/events')` vừa gọi `setInterval` (Control 4 lần, Assistant 2), có thể hợp lý khi dùng polling dự phòng, nhưng nên chuẩn hóa event bus + request dedup + backoff/visibility pause để giảm tải khi nhiều tab mở.

### P2: nâng cấp sản phẩm và trải nghiệm
- **Unified Robot Command Center:** card robot trạng thái IP/SDK/Pin/Volume/Camera/ASR, một hành động chính, lịch sử thao tác, retry có giải thích; có chế độ Beginner/Advanced. Không thay thế shared action queue hiện hữu.
- **Voice Lab kiểu Zalo:** partial/final transcript, waveform, speaker turns, confidence đúng bản chất, hiệu chỉnh từ. **Phải xác minh live PCM stream từ micro robot**, không giả lập với mic PC.
- **Camera:** đo FPS, frame age, source, latency; ảnh offline/unsupported rõ ràng; benchmark trước khi thêm chụp/videoclip; giữ CMD9 disabled để tránh shutter action.
- **Listening Lab:** hiện 5 MP3 mẫu (mỗi lớp 1 bài), chưa phải toàn bộ Global Success 1–5. Nâng thư viện có bản quyền/được phép dùng, playlist bài nghe theo lớp/bài, phát lại, cue câu hỏi/trả lời, đánh dấu tiến độ, kiểm tra âm lượng phát thực.
- **Lớp học / quản trị:** mẫu bài học, chế độ kiểm tra phát âm, báo cáo kết quả lớp, phân quyền giáo viên/kỹ thuật, data retention.
- **Trải nghiệm thị giác:** 1 design system tách thành shared CSS/JS có cache/hash, bớt `!important` và inline overrides, trạng thái loading/empty/error đồng nhất, focus keyboard rõ, text contrast, dark mode tùy chọn, responsive mobile tablet, skeleton biểu đồ health thật (không hình minh họa dữ liệu giả).

### P1/P2: bảo mật lớp học / triển khai
- PIN + HttpOnly + SameSite đang có; tuy nhiên web thường chạy HTTP trong LAN, kết nối tới robot/Whisper cũng HTTP. Không nên tuyên bố an toàn ngoài mạng tin cậy. Khi triển khai trên mạng trường nhiều người, cần network isolation, firewall Private, HTTPS reverse proxy khi khả thi, CSP loại dần `unsafe-inline`, chính sách lưu/ẩn dữ liệu học sinh và giới hạn quyền điều khiển.
- ASR service phải nghe LAN từ robot để nhận PCM nhưng chỉ công bố `/prepare` và `/result` cho loopback, upload dùng expiring token + kiểm IP; khi mở ra mạng không tin cậy, cân nhắc bảo vệ transport. Không mở trực tiếp web ra public Internet.

## Thứ tự triển khai khuyến nghị

1. **Sửa 2 lỗi P0 trước khi phát hành lại ZIP** (cấu hình ASR reset, camera DEX thiếu) + test restart và giải nén/khởi động camera có robot thật. Không mặc nhiên ghi đè ZIP đã ký checksum: tạo version mới.
2. **Xây System Health Center và Micro/ASR diagnostics** để mọi thiết bị có thể tự kiểm tra nhanh, trả nguyên nhân cụ thể khi offline/degraded; tránh mọi dấu `LIVE` nếu chưa xác minh nguồn.
3. **Cải thiện hồ sơ theo robot và UI quản trị trạng thái**, có lưu cấu hình tương thích và cơ chế export/import không kèm key/cookie.
4. **QA E2E và ổn định multi-robot**, kiểm tra 3 kích thước màn hình, ít nhất hai máy Windows khác cấu hình, Wi-Fi chập chờn, 2–5 robot, TTS/Camera/ASR đồng thời.
5. **Tăng cường kho bài nghe và lớp học**, cuối cùng mới bổ sung live PCM streaming/WhisperLiveKit khi phần cứng thật hỗ trợ.

## Chưa làm trong lượt này

- Chưa thay đổi mã nguồn hay tạo bản ZIP mới.
- Chưa chạy web/chụp giao diện trên browser ở lượt audit này; port 8765, 8766, 8770, 8798 đều OFF khi kiểm tra.
- Chưa khẳng định camera Sauron chạy trên mọi robot/firmware. Kết luận thiếu DEX cho ZIP là xác minh **trực tiếp trên bản release staging**, không phải giả thuyết.
