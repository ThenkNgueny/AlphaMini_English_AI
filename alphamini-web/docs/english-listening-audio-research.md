# Nghiên cứu phát bài nghe tiếng Anh bằng loa AlphaMini

Ngày khảo sát: 2026-10-08. Phạm vi: alphamini-web trên Windows; sử dụng AlphaMini Python SDK có sẵn, không cài thêm APK.

## Kết luận

**Khả thi về mặt API; chưa chứng minh phát thành công bằng loa của robot thực tế.**
SDK chính thức có `PlayAudio` với các kiểu `AudioStorageType.NET_PUBLIC`, `PRESET_LOCAL`, `CUSTOMIZE_LOCAL`, hỗ trợ MP3/WAV/AMR, âm lượng từ 0 đến 1; `StopAllAudio` để dừng. Link tham khảo: https://docs.ubtrobot.com/alphamini/python-sdk-en/mini.apis.api_sound.html và https://docs.ubtrobot.com/alphamini/python-sdk-en/guide.html.

## Chứng cứ trong dự án

- `sdk/mini/mini_sdk.py` dòng khoảng 718–762 có `play_online_audio(url)` dùng `NET_PUBLIC`, `play_local_audio(local_file)` dùng `PRESET_LOCAL`.
- `sdk/mini/apis/api_sound.py` dòng khoảng 226–300 định nghĩa `PlayAudio`.
- `backend/workers/windows_alpha_worker.py` dòng khoảng 1785–1808 đã gửi `PlayAudio(False, audio_name, PRESET_LOCAL, volume).execute()` để phát âm báo; khoảng 1828–1852 phát nhạc hành động theo kiểu không đợi kết thúc.
- `backend/workers/windows_alpha_worker.py` dòng khoảng 3781–3788 chỉ có route `/api/audio/play-local` cho âm có sẵn; **chưa có route phát HTTP tùy chỉnh**.
- `backend/bridge.py` có route chọn robot và `worker_request_at`, kiểm tra xác thực trước khi điều khiển.
- Khi khảo sát, `http://127.0.0.1:8765/api/status` không kết nối được, chưa thể kiểm thử loa thật; chưa có file đề nghe tiếng Anh được cung cấp. Những file MP3 tìm thấy là tài nguyên app/âm báo.

## Hướng A – Ưu tiên: trình duyệt tải MP3 -> HTTP trên PC -> robot kéo file về và phát

1. Người dùng chọn file (.mp3 ưu tiên; .wav/.amr tùy kiểm thử), giới hạn kích thước hợp lý, kiểm tra đuôi và chữ ký thực tế. Lưu file vào `runtime/listening_audio` với tên phát sinh ngẫu nhiên, không dùng tên người dùng làm đường dẫn.
2. Server tạo URL http://<IP_LAN_CUA_PC>:8765/media/listening/<TOKEN>.mp3 và chỉ cho robot nhận file trong thời hạn ngắn. Không dùng `127.0.0.1` / `localhost` vì từ robot đây là chính robot.
3. Kết nối robot thủ công theo chính sách hiện có; người dùng chọn robot và nhấn Phát.
4. Backend gửi cho đúng worker của robot: `PlayAudio(False, url, AudioStorageType.NET_PUBLIC, 0.7).execute()`. `False` tránh timeout với bài nghe dài; trả về trạng thái “đã gửi lệnh”, không khẳng định loa đã phát.
5. Endpoint phân phối media ghi nhận HTTP GET và số byte chuyển cho robot; GUI phân biệt ba tình huống: “lệnh đã gửi”, “robot đã truy cập file”, “đã xác minh nghe được bằng thực nghiệm”. Không gộp chúng thành “đang phát” khi chưa có bằng chứng.
6. Nút Dừng gửi `StopAllAudio`, nhưng API có thể làm dừng cả TTS/âm báo khác. Với bài thi, tạm tắt assistant/ASR hoặc sử dụng phối hợp tránh robot tự nghe lại âm thanh mình vừa phát.
7. URL riêng có token khó đoán và thời hạn; khóa mọi URL tự do do trình duyệt nhập để tránh SSRF. Hỗ trợ HEAD/GET, Range nếu trình phát cần seek. Không để media không kiểm soát trên LAN.
8. Nên kiểm tra trước truy cập HTTP từ cùng mạng với robot; firewall Windows phải cho phép inbound cổng 8765, và server phải lắng nghe IPv4 LAN, không chỉ loopback.

Ví dụ mức SDK (chỉ để tham chiếu, không tự kết nối robot):
```python
from mini.apis.api_sound import PlayAudio, AudioStorageType, StopAllAudio

async def play_exam(url: str):
    # Robot cần đã được kết nối bởi worker đang giữ SDK session.
    # False: chỉ gửi lệnh, không có nghĩa là đã phát hoặc phát xong.
    return await PlayAudio(
        is_serial=False,
        url=url,
        storage_type=AudioStorageType.NET_PUBLIC,
        volume=0.7
    ).execute()

async def stop_exam():
    return await StopAllAudio(is_serial=True).execute()
```

## Hướng B – Sao chép file vào robot, dùng CUSTOMIZE_LOCAL

Tài liệu API ghi âm thanh tùy chỉnh nằm trong `sdcard/customize/music`; cần xác minh firmware robot nhận tên file, đường dẫn, quyền ghi và cách chuyển file an toàn. Nếu cần offline ổn định, đây là hướng dự phòng tốt. Không nên tự sửa hệ thống Android/nhúng APK khi chưa chứng minh HTTP không hoạt động.

## Giao diện khuyến nghị

- Trang **Bài nghe tiếng Anh**: chọn file, thông tin file, chọn robot đã kết nối (không hiển thị robot offline), Phát, Dừng, chỉnh âm lượng **từng robot**.
- Danh sách bài theo mã đề / Part 1-4, tua hoặc phát đoạn A–B nếu backend tách file bằng công cụ media; không cam kết pause/resume trực tiếp cho `PlayAudio`, vì API pause được tài liệu mô tả cho playback ghi âm của robot chứ không phải HTTP/MP3 tùy ý.
- Thông báo rõ khi tập tin được lưu, khi lệnh đã gửi, khi robot truy cập file và khi có lỗi. Giữ kết nối thủ công thay vì tự chọn toàn bộ robot cùng mạng.

## Kịch bản xác minh trên robot thật

1. Khởi động hệ thống và kết nối một robot theo lựa chọn người dùng; kiểm tra IP/SSID.
2. Chuẩn bị MP3 giọng nói tiếng Anh 5 giây và 1 bài nghe dài, mở URL bằng thiết bị khác trong cùng mạng.
3. Phát test qua `PlayAudio(NET_PUBLIC)` và kiểm tra log HTTP GET, status SDK, thực tế có âm thanh từ loa hay không. Thử HTTP và HTTPS nếu firmware hỗ trợ.
4. Kiểm tra Dừng trong khi đang phát; phát lặp hai lần; chuyển volume; tạm ngắt internet nhưng vẫn LAN; Wi-Fi mất kết nối; robot reboot.
5. Thử 2 robot riêng biệt, bảo đảm chọn đúng ID và không thay đổi chế độ kết nối thủ công.
6. Nếu chỉ có SDK ACK mà không có HTTP GET, chưa được kết luận thành công; điều tra khả năng firmware không tải URL LAN hoặc cần URL public.
7. Nếu HTTP phát không được nhưng CUSTOMIZE_LOCAL hoạt động, chuyển sang thiết kế đồng bộ file qua một API upload được xác minh trên firmware.

## Trạng thái thực hiện

- Đã tra cứu tài liệu UBTECH và đối chiếu mã dự án tại ngày khảo sát.
- **Chưa thêm API upload/play URL vào web. Chưa thử nghe qua loa thực tế, vì web cục bộ không sẵn sàng và chưa có MP3 đề thi.**
