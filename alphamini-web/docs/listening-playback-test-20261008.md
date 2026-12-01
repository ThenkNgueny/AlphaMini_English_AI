# AlphaMini Listening — triển khai và kiểm thử ngày 2026-10-08

## Đã triển khai

- Khởi động web: `http://127.0.0.1:8765`, truy cập máy cùng mạng: `http://192.168.52.15:8765`.
- Trang `/listening.html` được tích hợp liên kết từ `control.html`.
- Hiển thị 5 file MP3 mẫu Global Success theo lớp 1–5 (mỗi lớp 1 đề ôn HK2, **không phải toàn bộ SGK**).
- Trình phát audio của trình duyệt dùng `/api/listening/preview/<gradeN>` (yêu cầu đăng nhập).
- Nút Phát robot gửi `PlayAudio(False, url, NET_PUBLIC, volume)` tới đúng SDK worker của robot **đã được người dùng kết nối thủ công**.
- URL phát có token ngẫu nhiên, hạn 60 phút, nội dung `audio/mpeg`, đường dẫn `.mp3`, hỗ trợ Range/HEAD. `/media/listening/<token>.mp3` không cần cookie vì robot không có cookie của trình duyệt.
- Nút Dừng gửi `StopAllAudio(False)` (có thể dừng TTS và nhạc khác).
- Status phân biệt: lệnh đã gửi, số HTTP GET tới MP3, số byte máy chủ đã phục vụ. Không tự nhận là robot đã phát ra loa.

## Đã kiểm thử

- `health-check.bat`: Web 8765, BLE 8766, LAN worker 8770 đều HTTP 200.
- `http://192.168.52.15:8765/listening.html`: HTTP 200 từ máy host.
- Biên dịch Python và kiểm tra cú pháp JavaScript: PASS.
- `tests/smoke/test_listening_http.py` PASS:
  - Đăng nhập và xác thực truy cập danh mục/preview;
  - 5/5 file trả đủ `Content-Length`; GET toàn bộ theo từng file đạt 200;
  - 5/5 file tải qua HTTP trùng SHA-256 với file trên ổ đĩa;
  - 5/5 file hỗ trợ 206 `Range: bytes=0-127`;
  - HTTP 416 cho Range không hợp lệ; 404 cho token tùy tiện;
  - Robot ngắt kết nối trả 409, không tự động connect hay phát.
- **0 robot kết nối trực tiếp tại thời điểm kiểm thử**; 1 robot ở trạng thái có thể chọn kết nối. Chưa kiểm thử được SDK NET_PUBLIC nhận URL LAN và âm thanh thực ở loa.

## Hướng dẫn kiểm thử robot thật

1. Mở `http://192.168.52.15:8765/index.html`, đăng nhập bằng PIN điều khiển đang cấu hình, chọn robot online và bấm **Kết nối**; không tự động kết nối.
2. Mở `http://192.168.52.15:8765/listening.html`. Chọn lớp 1–5, robot đã kết nối, âm lượng và nhấn **Phát trên Mini**.
3. Quan sát status lệnh và số GET/byte đã phục vụ; đồng thời **nghe trực tiếp loa Mini**. Đối với lớp 3 (07:26) và lớp 5 (08:37), cần kiểm tra hết câu cuối và phát liên tục.
4. Nút **Dừng âm thanh** để phát lệnh StopAllAudio.
5. Nếu lệnh gửi được nhưng robot không GET MP3: kiểm tra IP/port/firewall LAN và sự tương thích firmware `NET_PUBLIC`. Nếu robot GET nhưng không có tiếng: kiểm tra âm lượng, codec, quyền phát URL nội bộ, và xung đột âm thanh/assistant.

## Chưa thực hiện

- Chưa tải/nhập toàn bộ SGK Global Success lớp 1–5, chưa có trình quản lý Unit.
- Chưa kiểm thử phát file thật ra loa robot; chưa có xác nhận phát hết bài.
- Chưa có nút Pause/Resume/seek trên robot; trình phát audio HTML dùng preview trên máy tính độc lập.
- Không mở trình duyệt từ công cụ vì workspace chưa gắn tài khoản Chrome; người dùng có thể tự mở URL như trên.
