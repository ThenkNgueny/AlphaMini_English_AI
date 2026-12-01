# Đánh giá khả năng phát đủ bài nghe Global Success lớp 1–5 trên AlphaMini

**Ngày:** 2026-10-08
**Phạm vi:** D:\KB\english-robot-rag\alphamini-web; SDK Python UBTECH 0.1.0 / bản sao đi kèm dự án.

## Kết luận

**Khả thi về mặt API, chưa được chứng minh phát trọn file qua loa AlphaMini thực.** SDK có `PlayAudio` với `NET_PUBLIC` (URL), `PRESET_LOCAL` và `CUSTOMIZE_LOCAL` (âm thanh có sẵn/tự thêm), hỗ trợ MP3/WAV/AMR. Tài liệu không công bố giới hạn độ dài tối đa. URL chính thức: https://docs.ubtrobot.com/alphamini/python-sdk-en/mini.apis.api_sound.html

## Các tệp kiểm tra đang có

Thư mục: `alphamini-web/runtime/listening_audio/global_success/`

| Lớp | Tệp | Byte | Thời lượng Windows nhận diện |
|---|---|---:|---:|
| 1 | lop_1_de_on_hk2_01.mp3 | 3,865,539 | 04:07 |
| 2 | lop_2_de_on_hk2_15.mp3 | 3,263,046 | 03:29 |
| 3 | lop_3_de_on_hk2_25.mp3 | 6,968,851 | 07:26 |
| 4 | lop_4_de_on_hk2_07.mp3 | 4,324,382 | 04:37 |
| 5 | lop_5_de_on_hk2_05.mp3 | 4,147,744 | 08:37 |

- ZIP `global_success_lop_1_den_5_mau_de_nghe.zip` có 5 tệp MP3 khớp byte-for-byte (SHA-256) với các tệp đã lưu ngoài ZIP; **đây chỉ là bộ mẫu 5 đề ôn tập, KHÔNG phải toàn bộ audio sách giáo khoa Global Success lớp 1–5**.
- README cùng thư mục ghi nguồn ở thuvienhoclieu.com (bên thứ ba); học liệu SGK chính thức: https://gs.hoclieu.vn/ và https://hoclieu.vn/ngoaingu/gs. Phải tuân thủ quyền truy cập, quyền sử dụng.

## Ràng buộc rút ra trực tiếp từ mã

- `sdk/mini/apis/api_sound.py:226–278`: `PlayAudio` phát theo URL/tên tài nguyên, `is_serial` quyết định có chờ phản hồi, `volume` float [0,1].
- `sdk/mini/apis/base_api.py:10, 63–78`: `DEFAULT_TIMEOUT=300`; không chờ trả về bool gửi lệnh, có chờ trả về kết quả/timeout.
- `sdk/mini/channels/websocket_client.py:327–354`: thời gian chờ thực sự được truyền vào `asyncio.wait_for` (giây).
- `backend/workers/windows_alpha_worker.py:1828–1852`: bình luận trong mã cho biết những bản nhạc MP3 có sẵn dài có thể chỉ phản hồi khi phát xong; chế độ không chờ được sử dụng để tránh timeout.
- **Không được suy diễn 300 giây là giới hạn phát của robot**: đây là timeout chờ ACK, không phải bộ hẹn giờ buộc dừng media. Bài lớp 3 dài 7:26 và lớp 5 dài 8:37 sẽ vượt timeout nếu ACK chỉ đến sau khi file kết thúc.
- `backend/workers/windows_alpha_worker.py:3781–3788` hiện có `/api/audio/play-local` cho nhạc/âm tích hợp; chưa có endpoint phát URL tùy chỉnh. `backend/bridge.py` chưa có route upload và phục vụ file kiểm tra qua HTTP. Vì vậy chưa thể bấm phát bộ MP3 chỉ bằng web hiện tại.
- Ngày khảo sát, `http://127.0.0.1:8765/api/health` không phản hồi; không thử phát qua loa thực.

## Đánh giá lựa chọn tích hợp

**Cách A – Robot đọc file qua URL HTTP (ưu tiên MVP):**
- Người dùng chọn file MP3; web/bridge xác thực và phục vụ qua HTTP địa chỉ IPv4 máy tính có thể truy cập từ robot.
- Worker của robot đang kết nối nhận đường dẫn file và gọi `PlayAudio(False, url, AudioStorageType.NET_PUBLIC, 0.75).execute()`.
- Cần kiểm chứng firmware cho phép URL LAN, xử lý HTTP Range/Content-Length, codec MP3, và server có thể phục vụ đủ byte. `NET_PUBLIC` trong SDK được mô tả là mạng công cộng, không bảo đảm chấp nhận địa chỉ LAN.
- `False` chỉ chứng minh lệnh đã gửi, **không chứng minh phát bắt đầu hoặc kết thúc**. Dữ liệu HTTP GET 200/206 cũng chỉ chứng minh tải, chưa chứng minh âm thanh thực phát.

**Cách B – Phát từ bộ nhớ robot (ưu tiên nếu độ ổn định thi cử cao):**
- Sử dụng `CUSTOMIZE_LOCAL` và tệp ở `sdcard/customize/music` sau khi xác minh được con đường truyền file hợp lệ đến firmware. Phát trực tiếp bộ nhớ tránh gián đoạn mạng trong giờ thi.
- Thiếu luồng đồng bộ MP3 vào thư mục này trong hệ thống hiện tại; không nên khẳng định đã làm được hay phải nhúng APK.

**Cách C – TTS:** không dùng cho đề thi gốc vì mất giọng, nhịp, hiệu ứng âm thanh gốc.

## Điều kiện để kết luận 'phát đầy đủ'

1. Xác nhận file đọc được qua thư viện giải mã, không chỉ header ID3.
2. Phát cả 5 mẫu trên robot thật **ít nhất 3 lần/file** (15 lượt), có bản ghi âm thu ngoài độc lập từ đầu đến cuối để kiểm chứng không mất tiếng/đứt đoạn/cắt cuối.
3. Thử lặp riêng lớp 3 (07:26) và lớp 5 (08:37) để phát hiện timeout giả.
4. Tắt AI assistant/ASR, TTS, nhạc nhảy và lệnh Stop có thể gây cắt ngang khi chế độ kiểm tra đang phát; robot không tự nghe lại tiếng mình.
5. Khi phát qua HTTP: ghi nhận IP robot, mã HTTP, lượng byte chuyển; kiểm tra kết nối LAN, firewall, HTTPS và phản ứng khi mạng mất.
6. Thử lệnh Dừng sau 30 giây; chỉ cho **một track đang hoạt động trên mỗi robot**.
7. Thử hai robot độc lập và kiểm tra chế độ 'kết nối thủ công' không bị thay đổi.
8. Chỉ báo **Đã phát xong** khi có chứng cứ hoàn thành (event đáng tin cậy hoặc phép thử độc lập); không suy luận hoàn tất từ việc gửi lệnh hoặc bộ đếm thời gian thuần túy.

## Kết quả đánh giá

- **Có cơ sở rõ về API và định dạng:** đạt.
- **Có file MP3 thật cho cả 5 lớp:** đạt mức bộ mẫu 1 đề/lớp, chưa phải đầy đủ SGK.
- **File mẫu đồng nhất ZIP:** đạt.
- **Đã kiểm chứng giải mã toàn bộ file:** chưa.
- **Có API web phát file custom:** chưa.
- **Robot phát đủ 5 file dài:** chưa thử, không thể kết luận.
- **Đạt chuẩn dùng làm đề kiểm tra chính thức:** chưa; cần hoàn thành thử nghiệm và quan sát thời điểm kết thúc âm thanh.

**Không gán tỉ lệ thành công 100% hay điểm phần trăm tin cậy khi chưa kiểm thử thực tế.**
