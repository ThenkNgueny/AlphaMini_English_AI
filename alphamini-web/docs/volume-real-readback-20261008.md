# Sửa đọc/đặt âm lượng AlphaMini — 2026-10-08

## Lỗi đã xác định

- `backend/bridge.py` lấy `volume` từ bản ghi robot / trạng thái worker mà bản thân trạng thái này chỉ lưu **giá trị đã gửi qua SDK**.
- `connect_robot` tự gọi `/api/volume` với mức lưu trước, làm thay đổi âm lượng Android khi kết nối và khiến nhầm giá trị lưu là giá trị đo.
- `frontend/control.html` gán ngay `robot.volume=v` trước ACK, rồi tiếp tục hiển thị số phần trăm yêu cầu sau khi API trả về, **không đọc lại robot**.
- `frontend/listening.html` dùng volume của `PlayAudio` để chỉnh biên độ bài nghe riêng, không phải một phép đọc mức STREAM_MUSIC toàn cục.

## Đã thay đổi

1. Tạo `backend/workers/robot_volume_probe.py`: script **chỉ đọc**, truy vấn `dumpsys audio` trên Android, phân tích STREAM_MUSIC, ưu tiên chỉ số loa `2 (speaker)`, lấy Min/Max/Current; gửi JSON callback về Windows qua server đang sử dụng cho battery. Callback có token ngẫu nhiên và xác thực IP robot.
2. `windows_alpha_worker.py`: `GET /api/volume` lấy trực tiếp Android bằng Python service 8801, cache 8 giây và trả `volume_source, raw_volume, min_volume, max_volume, volume_verified`; nếu không đọc được trả **503 volume:null**, tuyệt đối không đoán bằng giá trị web.
3. `POST /api/volume` vẫn dùng SDK ChangeRobotVolume với giá trị 0–1, sau ACK bắt buộc đọc lại; phần trăm hiển thị tính từ các bước âm lượng thực của Android, không coi request là giá trị thực. Nếu SDK gửi thành công nhưng readback thất bại, trả `volume_verified=false, volume=null` và lời cảnh báo rõ.
4. Xóa cơ chế tự áp lại âm lượng lưu cũ khi connect; reset cache âm lượng khi thay phiên robot.
5. `bridge.py`: `GET /api/robots/{id}/device-status` trả âm lượng thực có nguồn, mức raw và trạng thái verified, không fallback nhớ cũ; thêm `GET /api/robots/{id}/volume` để kiểm tra riêng; POST truyền kết quả đọc thực, không persist request như số đo.
6. `frontend/control.html`: thẻ âm lượng theo robot chỉ xem số khi `volume_verified=true`; hiển thị mức hệ thống như `7/15`, không tối ưu giả trên thanh trượt; sau khi đặt, dùng phần trăm trả lại từ robot, không dùng phần trăm gửi đi. Timeout đủ cho kiểm tra callback.
7. `frontend/listening.html`: hiện âm lượng Android thật của robot được chọn, và phân biệt với gain riêng của MP3 trong `PlayAudio`.

## Kiểm thử đã chạy

- Python `py_compile`: PASS.
- JS `node --check` (control.html, listening.html): PASS.
- `tests/smoke/test_robot_volume.py`: 5 phép thử PASS (probe compile, Android step mapping, muted, min-max, invalid).
- `tests/smoke/test_listening_http.py`: PASS tất cả các kịch bản HTTP; robot offline trả `volume:null, volume_verified:false` thay vì số ảo.
- Web, BLE, LAN worker đều trả HTTP 200 sau restart.
- Tại lúc kiểm thử cuối, robot worker **không kết nối**, GET /api/volume trả HTTP 503; **chưa có bằng chứng giá trị Android thật từ loa của robot**. Vui lòng kết nối robot thủ công từ trang web rồi kiểm tra raw STREAM_MUSIC. Nếu dumpsys không cho quyền, công cụ sẽ báo *không đọc được*, không hiển thị phần trăm tự nghĩ ra.

## Lưu ý sử dụng

- Android chia âm lượng theo mức rời rạc. Ví dụ mức 7/15 tương đương gần 47% thang chỉ số, không phải 47% áp suất âm thanh (dB).
- Giới hạn bước tối đa và STREAM_MUSIC thực tế phụ thuộc phiên bản firmware. Không đưa mức giả 100% khi không đọc được Android.
- `PlayAudio(...,volume=...)` của Listening là âm lượng của file phát và có thể khác với mức hệ thống.
- Chưa kiểm thử thực tế thao tác thay đổi âm lượng 0% / 50% / 100% trên robot vì chưa có robot kết nối thủ công trong phiên kiểm thử cuối.
