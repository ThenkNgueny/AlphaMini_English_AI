# AlphaMini Studio — Action Hotkey Manager (03/11/2026)

## Sửa lỗi lần 2 — phím đã gán nhưng không chạy (04/11/2026)

- **Nguyên nhân ở luồng UI**: việc lưu phím không tự kích hoạt chế độ phím tắt (trạng thái mặc định là OFF), trong khi nhấn trực tiếp nút hành động vẫn dùng `playAction()` và không phụ thuộc vào công tắc. Người dùng tưởng phím đã gán sẽ hoạt động ngay. Ngoài ra, trình nghe `keydown` chạy giai đoạn bubbling có thể không nhận sự kiện nếu một thành phần giao diện chặn bubbling.
- **Sửa**: sau khi người vận hành chủ động bấm nút gán và ghi phím hợp lệ, `state.enabled=true` và lưu ngay. Trạng thái **ĐANG BẬT / ĐANG TẮT** hiện trên tiêu đề, công tắc và vùng thông báo. Không gửi hành động tại thời điểm gán; chỉ gửi khi có lần nhấn phím mới, trên Control và với robot đang chọn.
- **Cải thiện sự kiện**: nghe `keydown` ở capture phase để tránh bị widget khác nuốt sự kiện; vẫn chặn nhập văn bản, hộp thoại PIN, IME, phím lặp, tổ hợp hệ thống, và WASD để giữ an toàn điều khiển.
- **Chẩn đoán trực tiếp**: bấm phím đã gán khi đang TẮT sẽ hiện thông báo bật công tắc; khi ô tìm kiếm đang giữ focus sẽ hiện lý do không kích hoạt. Các phím cũ đã lưu với trạng thái OFF **không** tự bật sau reload để tránh thay đổi an toàn bất ngờ; người dùng bật công tắc hoặc gán lại để kích hoạt.
- **Hồi quy**: Node runtime test bao gồm gán → tự bật → nhấn phím thực hiện action, bật/tắt thủ công, PIN/ô nhập không kích hoạt và widget chặn bubbling vẫn nhận bằng capture. Kiểm chứng robot thật cần thực hiện trực tiếp trên máy kết nối SDK; kiểm thử tự động không thực hiện chuyển động robot.

## Bản sửa lỗi ngày 04/11/2026

- **Lỗi thao tác:** dropdown chọn action giữ focus và nuốt phím chữ/số khi người dùng thử phím ngay sau khi chọn. Sau khi chọn action, focus được chuyển sang nút gán phím; trạng thái ghi phím cũng có class `capturing` rõ ràng.
- **Lỗi phản hồi:** `playAction()` bắt ngoại lệ nhưng không ném lại, và HTTP 200 từ `/api/robots/broadcast` có thể đi kèm `sent=0`. Nay hàm trả kết quả thực, từ chối trường hợp không robot nào nhận lệnh và truyền lỗi để hotkey hiển thị `thành công / một phần / thất bại`; nút action thông thường vẫn hiện lỗi mà không tạo unhandled rejection.
- **Tương thích bàn phím:** khi remote desktop / trình duyệt không cung cấp `event.code`, dùng `event.key` cho A–Z hoặc 0–9; không chiếm phím vật lý WASD, không can thiệp text input/PIN/hệ thống.
- **An toàn:** khi API xác nhận không gửi được action, cho phép thử lại; khi kết quả mơ hồ do mất mạng/timeout, giữ cooldown tránh gửi trùng lệnh chuyển động.
- **Kiểm thử:** bổ sung Node DOM test cho HTTP 200 `sent=0`, lỗi từ worker, gửi một phần, thử lại, phím thiếu `event.code`, và kiểm tra trực tiếp hàm `playAction` lấy từ trang Control (không gọi robot thật). Toàn bộ 76 smoke tests đạt; trang Control qua HTTP 200 có mã đã cập nhật. Chưa xác nhận qua robot vật lý hay trình duyệt E2E (workspace không gắn Chrome profile).


## Mục tiêu

Bổ sung tính năng **gán phím bàn phím cho từng hành động robot AlphaMini** tại trang `Control`. Người vận hành có thể gán phím, sửa/gỡ/xóa tất cả, bật/tắt chế độ, nhìn thấy phím được gán trên từng action card, và điều khiển **một hoặc nhiều robot đang chọn** bằng phím tắt.

Đây là tính năng kết nối UI với **hành động robot có sẵn trong SDK**, không tạo action mới trong firmware.

## Vị trí UI

Trang `http://127.0.0.1:8765/control.html`, khu **Thư viện hành động robot**:

- Khung thu gọn **Gán phím tắt cho hành động** có bộ đếm số phím đã gán.
- Công tắc **Cho phép điều khiển bằng phím tắt**. Mặc định tắt khi chưa cấu hình; tự bật khi người dùng chủ động gán một phím hợp lệ, có thể tắt thủ công bất kỳ lúc nào. Chỉ hoạt động trong trang Control.
- Ô tìm action và dropdown danh sách hành động từ `mergedActions()`. Nếu chưa kết nối, hiển thị những Quick Actions đã biết với nhãn **chưa xác minh**; hotkey của những action này không gửi lệnh nếu SDK chưa tải danh sách action tương ứng.
- Nút **Nhấn để gán phím**, chụp phím người dùng bấm thật, thông báo lỗi xung đột hoặc phím không được phép.
- Thẻ gán phím hiển thị **phím + tên action + mã command**, có nút × gỡ một phím; nút **Xóa tất cả** yêu cầu xác nhận.
- Mỗi nút action đã gán có badge `<kbd>` với phím tương ứng.
- Layout DNTU solid: đỏ `#AB1F24`, xanh `#36348E`, responsive (tablet/mobile), focus rõ, `aria-live` để người dùng nắm trạng thái.

## Quy tắc bàn phím

- Cho phép phím chữ `A–Z`, trừ `W/A/S/D` đã dùng cho D-pad; cho phép `0–9` (cả bàn phím số Numpad).
- Phím mũi tên, Escape, Tab, Space, Enter, Backspace, F1–F12 và các tổ hợp Ctrl/Alt/Shift/Windows không được gán.
- Phím một-một: **một phím = một action**, **một action = một phím**, phát hiện xung đột và không ghi đè âm thầm.
- Trong lúc ghi phím, **Escape hủy**, phím không hợp lệ bị từ chối. Không cướp tổ hợp phím tắt hệ thống; tự hủy chế độ ghi phím nếu đóng khung hoặc chuyển tab.
- Khi đang nhập text/search, chọn trong dropdown, có hộp thoại PIN hoặc tab bị ẩn, hệ thống **không phát action**. Các checkbox chọn robot không bị coi là ô nhập văn bản; người vận hành có thể chọn mục tiêu và dùng phím ngay.
- Ignore key auto-repeat/composition (IME). Chặn lặp action liên tiếp dưới 1000ms và không enqueue song song khi action trước đang gửi.
- Sửa bảo vệ cho handler WASD/phím mũi tên sẵn có: không nhận tổ hợp Ctrl/Alt/Shift/Meta, IME, khi modal PIN mở hoặc tab ẩn, hay event đã bị `preventDefault` trong capture.

## Kết nối robot thật và dữ liệu

- `frontend/action-hotkeys.js` sử dụng `selected()` để xác minh ít nhất một robot có trạng thái connected SDK được chọn.
- Chỉ action có tên lệnh khớp **catalog xác minh bởi `mergedActions()`** mới được kích hoạt. Không gửi tên command tự do từ `localStorage`.
- Action hợp lệ được gửi qua `playAction(command, display_name)`; sau đó `broadcast({action})` tới `/api/robots/broadcast` với `robot_ids=selected()` và vào **hàng chờ đồng bộ hiện có**. Không tạo SDK request riêng, không scan LAN, không gọi camera/micro.
- UI không giả định action đã thực thi thành công; nhắc xem **hàng chờ / phản hồi SDK** để xác minh.
- Storage: `localStorage['alphamini:action-hotkeys:v1']` chỉ gồm version, enabled, `[{command,key}]`. Không lưu PIN/cookie/ID robot/mic/camera. Gán phím được giữ trên trình duyệt PC hiện tại, **không đồng bộ sang máy khác**.

## Kiến trúc và tái tạo

- `frontend/action-hotkeys.html`: HTML UI quản lý phím tắt, sinh vào `actionBox` trước action catalog.
- `frontend/action-hotkeys.css`: CSS riêng theo scope Control, không thêm CSS vào năm trang còn lại.
- `frontend/action-hotkeys.js`: runtime IIFE độc lập, inject cuối Control HTML, tương thích với các hàm hiện có. Dùng `MutationObserver` để làm mới danh sách action và badge phím sau khi robot kết nối hoặc thay đổi bộ lọc.
- `tools/apply_premium_ui.py`: marker injection idempotent; source HTML/CSS/JS không nhân đôi khi chạy lại. Giữ nguyên endpoint, queue, nút STOP và lựa chọn nhiều robot.

## Hướng dẫn sử dụng

1. Mở `http://127.0.0.1:8765/control.html`; nhấn Ctrl+F5 khi web đang mở từ bản cũ và đăng nhập PIN nếu được hỏi.
2. Chọn AlphaMini cần điều khiển trong mục **Fleet targets**; có thể chọn nhiều robot cùng lúc. Nếu chưa kết nối, vào Tổng quan → Kết nối nhiều AlphaMini.
3. Cuộn xuống **Thư viện hành động robot**, mở **Gán phím tắt cho hành động**.
4. Trong ô tìm, nhập từ khóa hành động (ví dụ: `vẫy chào`, `bắt tay`, `cúi chào`), chọn đúng action.
5. Nhấn **Nhấn để gán phím**, rồi bấm phím mong muốn (ví dụ `Q` cho Vẫy chào, `E` cho Bắt tay, `R` cho Cúi chào). Nếu trùng, gỡ phím cũ trước. Sau khi gán thành công, công tắc phím tắt **tự bật**; không cần bật thêm lần nữa.
6. Nhấn phím đã gán trong trang Control khi không gõ ô văn bản để thêm action vào hàng chờ robot được chọn. Nếu đang sử dụng phím đã lưu từ bản cũ và công tắc ĐANG TẮT, bật lại công tắc.
7. Kiểm tra kết quả ở **hàng chờ đồng bộ** và trạng thái từng robot. Nhấn công tắc lần nữa để tắt toàn bộ phím tắt.

## Kiểm thử

- `tests/smoke/test_action_hotkeys.py` gồm 8 bài: HTML unique ID, phân vùng CSS, keyboard guard, data-flow to playAction, nhận diện catalog/action, generator idempotent, mô phỏng Node DOM, JS syntax.
- `tests/smoke/test_action_hotkeys_node.js` kiểm tra bằng fake DOM: gán Q, từ chối W, tắt mặc định, bật rồi gửi action cho 2 robot, ignore repeat, ngăn khi nhập text / PIN modal / Ctrl+key / không chọn robot, cho phép target checkbox, từ chối phím trùng Q, đổi R, Escape hủy, gỡ từng phím, xóa tất cả, persistence. **Không phát lệnh robot thật.**
- Bộ smoke regression gốc của Multi-Robot, ASR, System Health, UI V3, DNTU/Enterprise, volume được chạy cùng.
- Chưa có môi trường nhiều AlphaMini vật lý để test hotkey thực thi cùng lúc. NEXORA Browser đang không liên kết Chrome profile, nên **không có visual screenshot browser E2E**; không tuyên bố đã xác minh pixel layout.


## Kết quả triển khai cuối và giới hạn đã xác minh

- **76/76 smoke tests thành công** trong 10 nhóm gồm Action Hotkeys (8), Multi-Robot Fleet (8), UI V3 (6), DNTU/Enterprise UI (9), System Health (12), Multilingual ASR (11), Smart ASR Config (6), Project Structure (6), Robot Volume (5), Realtime Volume (5).
- Mô phỏng Node DOM hotkey xác minh: không phát action khi chưa bật, capture phím Q, không chiếm W/A/S/D, phát action được gán cho 2 robot đã chọn, không phát lặp khi giữ phím, chặn gõ vào ô tìm kiếm, chặn PIN modal, chặn Ctrl+key, chặn khi không có robot được chọn, báo phím trùng, gỡ từng phím và xóa hết, lưu vào localStorage. Bổ sung kiểm tra **PIN modal xuất hiện ngay khi đang capture**: chế độ ghi phím tự hủy, không ghi ký tự từ PIN.
- **Web thật đang chạy** tại `http://127.0.0.1:8765/control.html`, HTTP **200**; đã đối chiếu có `hkManager`, `hkEnabled`, `hkCapture`, `alphamini-hotkeys-js` và guard di chuyển không xử lý Ctrl/Alt/Shift/Meta. Các cổng Web 8765, BLE 8766, SDK 8770, Whisper 8798 vẫn LISTEN.
- **Bản Portable:** `D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103-action-hotkeys.zip`; **706,429,420 bytes**, **4.941 tệp**. Đối chiếu SHA256 thành công với `.sha256`: `e9cd6b2bf7b0ea8fe1447bc45a4693f5342cd8d8c51180dbae239bb732701ab3`.
- ZIP có đủ sáu trang HTML, Action Hotkeys HTML/JS/CSS, Fleet Manager, Whisper base/small offline, camera silent-preview helper và giấy phép Tabler icon. SHA256 nội dung `action-hotkeys.js` và `control.html` bên trong ZIP khớp chính xác với nguồn cuối; không thấy PIN/cookie/danh sách robot cũ trong ZIP.
- Workspace **chặn chạy Chrome profile trực tiếp** vì chính sách cách ly tài khoản trình duyệt; browser profile được kết nối qua NEXORA Browser mới có thể chạy visual E2E. Không tuyên bố đã có ảnh chụp UI thực hay thử action trên Mini vật lý.
- Khi dùng thiết bị thật, **phải chọn robot kết nối và xác nhận vùng hoạt động an toàn** trước khi bật phím tắt: lệnh action có thể làm robot chuyển động.

## Bản phát hành

`releases/AlphaMini-Studio-Windows-x64-20261103-action-hotkeys.zip` — Windows Portable, giữ SDK, BLE, Whisper base/small offline và camera helper từ bản trước. Không đóng gói PIN, cookie hay trạng thái robot.
