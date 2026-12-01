# AlphaMini Studio — WebPlus upgrade 03/11/2026

## Phạm vi đã triển khai
Nâng cấp source trong `alphamini-web`; không thay firmware, không thực hiện lệnh di chuyển, không chạy camera/ghi âm trên robot thật.

### Sửa lỗi trước phát hành
1. `backend/bridge.py::_load_assistant_config()` khôi phục `asr_language`, `asr_lesson_mode`, `asr_vocabulary` từ file, kiểm tra lựa chọn và giới hạn độ dài, không áp dụng giá trị không hợp lệ.
2. `tools/build_portable_release.py` đóng gói đúng **một** runtime helper `tools/camera/silent_preview.dex`. Vẫn cấm `TakePicture/CMD9` phát tiếng chụp và không đóng gói APK/reverse-engineering utilities. Camera chỉ báo LIVE khi nhận JPEG thực sự; helper sẵn có không khẳng định camera chạy trên mọi firmware.
3. Bản build dùng thư mục stage **riêng cho WebPlus**, tránh phá release 03/11 cũ hoặc gặp file model đang bị khóa. Mã SHA256 và manifest được build lại.

### Tính năng mới
4. Thêm trang thứ **sáu**: `/system.html` **System Health Center**, giao diện giám sát trạng thái Web Bridge, Windows SDK worker, BLE bridge, Whisper ASR, robot hiện có, module camera và Listening Lab. Chế độ ready/degraded/standby phân biệt robot chưa kết nối khỏi lỗi dịch vụ.
5. API bảo vệ bằng PIN: `GET /api/system/health`. Chỉ có 3 HTTP probe GET đến **127.0.0.1/localhost**, có timeout nhỏ, thực thi đồng thời, không scan robot, không vào micro/camera, không gửi lệnh di chuyển. Không trả key, PIN hoặc transcript. `/api/health` giữ nguyên nhẹ và public phục vụ launcher.
6. Màn Tổng quan có **status ribbon** Web/SDK/Whisper và liên kết sang System Health Center; cập nhật có giới hạn, chỉ khi tab đang hiển thị.
7. Trợ lý AI có **Micro & ASR Diagnostics**, đọc bản ghi thông số sau lần thu âm thực từ robot: nguồn Whisper hay SDK fallback, ngôn ngữ, VAD milliseconds, RMS/Peak, kích thước PCM, thời gian xử lý, lý do bị từ chối. Không bịa mức âm thanh real-time, không lộ transcript trong bản báo cáo xuất.
8. Các trang dùng cùng premium-navigation và CSS; hỗ trợ mobile/touch, focus-visible, reduced-motion, trạng thái trống và ARIA live regions.
9. Bổ sung `X-Frame-Options: DENY`, giữ nguyên PIN / HttpOnly / SameSite, không khuyến nghị mở dịch vụ trực tiếp ra Internet.

### Vận hành và kiểm thử
10. `CHECK-MINI.bat` kiểm tra file helper Camera và trỏ tới URL chẩn đoán.
11. Hướng dẫn Portable cập nhật 6 trang và cổng camera callback từ robot tới PC **động**, chỉ cho phép trên **Private LAN**; không mở public.
12. `tests/smoke/test_web_health_center.py`: 11 test bao gồm ASR config save/restart, mất worker, robot disconnected, camera thiếu, ASR disabled, SSRF guard localhost-only, sáu trang navigation, JS syntax theo Node và diagnostics thật.
13. Gói build mới: `releases/AlphaMini-Studio-Windows-x64-20261103-webplus.zip` (không ghi đè bản 20261103). Đóng gói Python 3.14 Windows x64, SDK, BLE, Whisper offline base/small CPU/int8.


## Kết quả xác minh đã hoàn tất
- 6 bộ smoke test offline, **44/44 test thành công**: System Health (11), Multilingual ASR (11), Smart ASR Config (6), Project Structure (6), Robot Volume (5), Volume Realtime (5).
- Đã khởi động thành công **bản WebPlus Portable** từ thư mục staging riêng; Whisper **small CPU/int8 offline** và Web/SDK/BLE sẵn sàng.
- Đã xác minh PIN guard: `GET /api/system/health` trả **401** khi chưa đăng nhập, đăng nhập PIN thành công; endpoint trả đủ **7 components**: bridge/worker/ble/asr đều ready, camera standby, robot standby (không có robot kết nối), Listening Lab ready với 5 bản MP3.
- **6/6 trang HTML** thực sự trả HTTP 200: Tổng quan, Control, Assistant, Camera, Listening, System; script inline đều qua `node --check`.
- CHECK-MINI xác nhận các cổng 8765/8766/8770 và Whisper 8798, đồng thời thấy camera helper trong bản Portable.
- **ZIP đạt kiểm tra integrity**, manifest yêu cầu đủ file, không đóng gói API key/cookie/PIN. SHA256 đối chiếu trùng file .sha256.
- Release: `releases/AlphaMini-Studio-Windows-x64-20261103-webplus.zip` (**706,250,841 bytes**, ~673.53 MiB, **4,896 file**), SHA256 `fac75c641f0deeab6c3d90e5a80f2e2e2c824fcd2c2e0ebd0b40edd846855e18`.
- Sau test đã **dừng 7 tiến trình Portable**. Các cổng 8765, 8766, 8770..8773, 8798 đều OFF.

**Chưa kiểm thử** 3 luồng phần cứng không thể xác nhận từ máy tính: camera thực tế từ AlphaMini, micro/vocal accuracy từ học sinh, tính ổn định khi dùng nhiều robot hoặc các cấu hình Windows khác nhau. Smoke test Listening HTTP đầy đủ yêu cầu môi trường bản source/PIN riêng; ở bản WebPlus đã kiểm tra endpoint catalog/5 tracks và các trang qua HTTP.

## Giới hạn cần tuân thủ
- Chưa có ASR partial word-by-word thực: robot đang dùng quy trình ghi xong PCM rồi gửi lên Whisper.
- Chưa có benchmark WER/CER với học sinh thật, chưa xác nhận camera/Mic trên robot thực, chưa thử đủ các loại máy Windows.
- Camera preview callback dùng port TCP ngẫu nhiên trên PC trong LAN; cần cho phép đường inbound phù hợp theo ứng dụng, tránh firewall Public.
- Trạng thái trang System là snapshot thời điểm, không phải mức độ sẵn sàng đảm bảo trên mọi phần cứng.
- Cấu hình ASR hiện là GLOBAL cho nhiều robot; cần profile riêng theo robot nếu triển khai nhiều lớp đồng thời.
- Giao tiếp HTTP trong LAN không thay thế TLS trên mạng trường học không tin cậy.
- Bản build phải kiểm tra ZIP integrity/SHA256, khởi động web/SDK/Whisper từ bản Portable, test route xác thực và JS trước khi phân phối.

## Cách khởi động sau khi giải nén bản WebPlus
```text
AlphaMini-Studio/START-MINI.bat
http://127.0.0.1:8765
http://127.0.0.1:8765/system.html
AlphaMini-Studio/CHECK-MINI.bat
AlphaMini-Studio/STOP-MINI.bat
```
PIN sẽ do ứng dụng hiển thị trên máy khởi động. Không chuyển PIN, cookie hay key từ máy gốc sang ZIP.
