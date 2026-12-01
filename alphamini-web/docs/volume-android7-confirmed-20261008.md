# AlphaMini: đọc được âm lượng thật qua Android 7 AudioService (08/10/2026)

## Nguyên nhân gốc

Trước đây worker gọi `subprocess.run(['dumpsys', 'audio'])` bên trong môi trường Python Termux. `PATH` của robot chỉ chứa thư mục Termux, dẫn tới `No such file or directory: 'dumpsys'`.

Khi gọi đúng đường dẫn tuyệt đối `/system/bin/dumpsys audio`, firmware tiếp tục báo lỗi `android.permission.DUMP` do Termux chạy với UID 10025. `settings get system volume_music` cũng không đọc được vì thiếu `android.permission.ACCESS_CONTENT_PROVIDERS_EXTERNALLY`. Do đó chỉnh PATH hoặc gọi dumpsys tuyệt đối không đủ.

## Phương án đã được xác nhận trực tiếp trên phần cứng

Robot AlphaMini đang chạy **Android 7.0, API 24**. Gọi các getter của `IAudioService` qua `/system/bin/service`, không thay đổi trạng thái robot:

- `service call audio 8 i32 3`: `getStreamVolume(STREAM_MUSIC)`
- `service call audio 9 i32 3`: `getStreamMinVolume(STREAM_MUSIC)`
- `service call audio 10 i32 3`: `getStreamMaxVolume(STREAM_MUSIC)`

Trong lượt thử nghiệm với robot thật, ba câu lệnh lần lượt trả giá trị `15`, `0`, `15`. Script `make_probe_script()` phiên bản mới được tải lên robot rồi thực thi bằng Python service 8801, callback trả JSON:

```json
{"source":"android7-binder-iaudioservice","stream":"STREAM_MUSIC","ok":true,"min_step":0,"max_step":15,"step":15,"muted":false,"error":null}
```

Đây là **giá trị thực từ hệ thống Android**, không phải slider dự đoán. Trong trường hợp trên, mức hiển thị là 100% của thang volume Android (15/15). Nó không phải số đo âm áp SPL (dB).

## Thay đổi mã

- `backend/workers/robot_volume_probe.py`: Android API 24/25 ưu tiên ba getter Binder 8/9/10 (chỉ đọc); kiểm tra rõ Parcel exception/status; xác thực giới hạn `min < max` và `min <= step <= max`. Đối với các phiên bản Android khác, không đoán mã transaction, dùng phương án cũ `dumpsys` có kiểm soát quyền; nếu không đọc được thì trả trạng thái unverified.
- `tests/smoke/test_volume_realtime.py`: kiểm thử mock Android 7 thành công, khi muted, exception, fallback và permission denied.
- `tools/diag_volume_readonly.py`: công cụ chẩn đoán read-only khi robot đã online.

## Tình trạng cuối

- Bộ kiểm thử `verify.bat`: **16/16 PASS**, Web/BLE/SDK Worker trả HTTP 200 sau restart.
- Thử **trực tiếp trên robot**: có thành công qua dịch vụ 8801, đọc được `15/15` (nguồn Binder).
- Sau khi khởi động lại web, không còn phiên SDK điều khiển nào kết nối. Cần **người dùng nhấn Kết nối thủ công** từ web để thử lại đường `GET /api/robots/{id}/volume` và tự cập nhật ~3 giây/lần. Không tự kết nối robot.
- Không có thay đổi âm lượng robot trong các phép chẩn đoán / thử Binder getter.

## Đọc và giải thích

Khi robot kết nối và cho phép AudioService đọc, giao diện sẽ hiển thị **LIVE · Android 15/15** và **100%**. Khi không có kết nối hoặc bộ đọc thất bại, giao diện giữ trạng thái `Chưa đọc`, không hiển thị phần trăm giả.

Tham chiếu phương pháp: AOSP Android 7 `android.media.IAudioService.aidl` định nghĩa ba getter. Các mã giao dịch đã được xác nhận bằng lệnh chỉ đọc trên firmware robot thực tế; **không dùng lại mã 8/9/10 trên các phiên bản Android không phải API 24/25**.
