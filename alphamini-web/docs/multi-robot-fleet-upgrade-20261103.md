# AlphaMini Studio — Multi-Robot Fleet Manager V4 (03/11/2026)

## Vấn đề ban đầu đã xác minh

Trang **Tổng quan / Kết nối** trước đợt nâng cấp sử dụng một hàm `renderFleet()` dài trên một dòng và nút xử lý hàng loạt bằng `Promise.allSettled(tasks)` cho **toàn bộ** robot đã chọn.

Những hạn chế đáng kể:
- Giao diện mỗi robot giống một dòng đơn giản, không có tìm kiếm, phân nhóm kết nối, trạng thái tiến trình hay thông báo lỗi theo từng Mini.
- `Promise.allSettled()` chạy toàn bộ yêu cầu kết nối gần như cùng lúc, không giới hạn số tác vụ gọi Windows SDK Worker.
- Thống kê thành công dựa trên `status === fulfilled` dù API có thể trả HTTP 200 cùng `connected:false` hoặc `ok:false`, dẫn đến báo thành công sai.
- Sau thao tác hàng loạt, tất cả lựa chọn bị xóa kể cả robot lỗi, gây khó thử lại.
- Với thiết bị không có robot ID đã đăng ký, nút đơn lẻ gọi Connect-IP; trường hợp robot đã đăng ký cũng bị gọi Connect-IP thay vì URL robot riêng, có nguy cơ tạo bản ghi trùng.
- Trạng thái/lỗi riêng từng robot và tiến trình 2/5, 3/5… không được hiển thị.
- Danh sách chỉ có bộ lọc online chung; chưa có tab "Đã kết nối" / "Chưa kết nối" hay tìm theo tên/IP.

## Nâng cấp đã thực hiện

### 1. Giao diện kết nối nhiều AlphaMini

- Phân khu **Quản lý kết nối đồng thời** rõ ràng, cùng giao diện DNTU đỏ `#AB1F24`, xanh `#36348E`, không gradient.
- Nút **Kết nối nhiều AlphaMini** nổi bật ngay phần đầu Dashboard, cuộn tới `#fleetPanel`.
- Bộ đếm 3 nhóm: được phát hiện, đã kết nối SDK, chưa kết nối.
- Thanh tìm kiếm theo **tên hoặc IPv4**, ba bộ lọc **Tất cả / Đã kết nối / Chưa kết nối**, chọn tất cả chỉ chọn các robot trong bộ lọc hiện tại.
- Các thẻ robot độc lập: tên, IP, phương thức phát hiện, worker SDK được gán khi backend có dữ liệu, độ trễ khi backend có dữ liệu, trạng thái thật, nút Kết nối/Ngắt kết nối, checkbox.
- Trạng thái không có robot/không khớp bộ lọc, progress của thao tác hàng loạt, báo cáo thành công/thất bại và hướng thử lại.
- Bảo mật hiển thị: **không dùng `innerHTML` đối với tên/địa chỉ/lỗi robot**; hiển thị qua `textContent` để ngăn nội dung từ mạng LAN chèn HTML.
- Responsive: 2 cột trên desktop lớn, 1 cột ở màn hình nhỏ, bộ lọc/tìm kiếm dùng được trên điện thoại.

### 2. Kết nối nhiều SDK Worker có kiểm soát

- Giới hạn **2 yêu cầu kết nối/ngắt kết nối đồng thời** ở frontend cho mỗi tác vụ hàng loạt, không dồn tất cả robot cùng lúc vào SDK.
- Backend tiếp tục có `ALPHA_MINI_WORKER_POOL_SIZE` mặc định 16 và gán worker độc lập theo robot. Không thay đổi worker pool hay firmware.
- Với robot đã có `robot_id`, sử dụng `POST /api/robots/{id}/connect` hoặc `disconnect`; chỉ dùng `POST /api/robots/connect-ip` khi robot chưa có ID.
- Phân biệt rõ `connected===true` khi kết nối và `ok===true` khi ngắt; không đếm phản hồi `connected:false`/lỗi SDK là thành công.
- Kết quả theo robot xuất hiện ngay khi có phản hồi và trong nhật ký thao tác. Robot thất bại **vẫn giữ được lựa chọn để nhấn thử lại**.
- Với nhiều robot đang kết nối, thao tác ngắt yêu cầu người dùng xác nhận trước khi phát lệnh để tránh gián đoạn lớp học.
- Nút và checkbox tạm vô hiệu hóa trong thời gian có tác vụ hàng loạt để hạn chế đua lệnh/ghi đè trạng thái.
- Kết nối IP bằng tay được đưa chung vào cơ chế thao tác đơn lẻ, kiểm tra IPv4 và port TCP trước khi gửi.
- Vòng refresh định kỳ giữ báo cáo thao tác vừa chạy, không tự xóa lỗi ngay trong lần poll kế tiếp.

### 3. Chỉ hiển thị robot khả dụng

- Giữ bộ lọc tránh robot `OFFLINE`, `lost`, `stale` và `online:false` trừ khi phiên SDK vẫn xác nhận `connected:true`.
- Hợp nhất robot cùng IPv4 để một Mini không xuất hiện thành nhiều thẻ do thay đổi tên hoặc được phát hiện từ nhiều nguồn.
- Robot vừa được backend tìm thấy trong lượt quét LAN có thể được lưu tạm tối đa 75 giây trong giao diện, nếu vẫn thỏa điều kiện xác minh online; bản ghi offline từ backend có quyền ưu tiên loại bỏ cache.
- Giữ ID lựa chọn ổn định khi thứ tự kết nối/sắp xếp thay đổi.

### 4. Tính khả chuyển và khả năng bảo trì

- `frontend/fleet-template.html`: nguồn HTML cho thanh điều khiển nhiều Mini.
- `frontend/fleet-manager.js`: logic trạng thái/selection/scan/API/batch theo một source riêng, được inline vào **cùng scope** của script cũ để dùng chung đăng nhập và API.
- `frontend/fleet-manager.css`: UI cùng hệ DNTU, không dùng CDN, không chồng JS xử lý kết nối cũ.
- `tools/apply_premium_ui.py`: sinh lại HTML theo ba thành phần trên, xóa rồi tái chèn đúng một bản Fleet Manager; được kiểm tra idempotent.
- Bản JS cũ có 6 hàm legacy dài xử lý Fleet đã được thay thế, cùng hàm nhập IP, tránh handler cũ gây xung đột.
- Chỉ thay trang kết nối và thiết kế liên quan; giữ Control/AI/Camera/Listening/Web API.

## Kiểm thử

- `tests/smoke/test_multi_robot_fleet.py` — 8 bài kiểm tra gồm markup/unique ID, CSS responsive, logic phân nhóm, guard API, generator idempotent, kiểm tra JS syntax và chạy Node behavior harness.
- `tests/smoke/test_multi_robot_fleet_node.js` — mô phỏng 4 robot LAN, thêm 1 robot offline và 1 alias trùng IP; kiểm tra dedup, lọc offline, thao tác 4 Mini tối đa 2 concurrent, SDK thành công 2/thất bại 2, giữ 2 robot lỗi để thử lại, ngắt từng robot, xác nhận trước khi ngắt 2 robot, guard robot_id nguy hiểm, render tên chứa HTML dưới dạng text.
- Toàn bộ bộ smoke offline chạy **68/68 bài thành công** trong 9 bộ kiểm thử, không điều khiển robot thật.
- Kiểm tra HTTP 200 và giao diện live tại `http://127.0.0.1:8765`. Web/BLE/SDK/Whisper vẫn chạy.
- **Chưa có nhiều AlphaMini vật lý cùng lúc để kiểm chứng tốc độ và ổn định SDK thực tế**. Test giả lập **không chứng minh** kết nối 5–16 Mini ngoài thực địa.

## Hướng sử dụng

1. Mở `http://127.0.0.1:8765`, nhấn Ctrl+F5 để tải mã mới; đăng nhập PIN.
2. Tại Dashboard, nhấn **Kết nối nhiều AlphaMini**, hoặc cuộn xuống khung kết nối.
3. Nhấn **Quét lại LAN**. Robot offline không có trong danh sách; nếu không tìm thấy, kiểm tra mạng Wi-Fi robot/PC.
4. Sử dụng tab Tất cả/Đã kết nối/Chưa kết nối, tìm tên hoặc IP và chọn những Mini cần thiết.
5. Nhấn **Kết nối N robot**; tiến độ xuất hiện theo từng robot, tối đa 2 yêu cầu đang xử lý song song.
6. Nếu một robot lỗi, giữ checkbox của robot đó và chọn kết nối lần nữa; xem thông báo chính xác trong danh sách kết quả.
7. Chọn các robot đã kết nối và nhấn Ngắt N robot khi cần; thao tác nhiều robot phải xác nhận.


## Kết quả cuối — đã xác minh trên hệ thống đang chạy

- **68/68 bài kiểm thử thành công**, gồm 8 bài về Fleet Manager, 6 UI V3, 9 DNTU UI, 12 System Health, 11 Whisper/ASR, 6 cấu hình ASR, 6 cấu trúc và 10 bài volume.
- Node behavior test giả lập 4 robot online, 1 offline và 1 trùng IP; xác nhận 2 thành công + 2 thất bại được **đếm đúng**, tối đa **2 request đồng thời**, lỗi giữ lựa chọn, xác nhận ngắt hàng loạt, dùng đúng tuyến `/api/robots/{robot_id}/connect` và chống tên robot chứa HTML.
- Đã cập nhật trực tiếp **web đang chạy tại `http://127.0.0.1:8765`** (HTTP 200). Kiểm tra có `fleetFilterGroup`, tìm kiếm, progress, CTA Kết nối nhiều AlphaMini và mã batch bounded.
- Các cổng 8765 Web, 8766 BLE, 8770 Windows SDK Worker, 8798 Whisper tiếp tục LISTEN. Không khởi động lại hoặc ngắt kết nối robot.
- **Đã đóng gói bản mới** `D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103-multi-fleet.zip`.
- Dung lượng **706,413,609 bytes** (~673.7 MiB); **4.938 file**.
- SHA256 được kiểm tra và trùng file `.sha256`: `fc35347d688a9bf1a51c7cd7a045c133b6a0040bf6258ae7d42c09bc88c86d5b`.
- Xác minh các tệp trong ZIP: Fleet HTML/JS/CSS, Camera preview helper, Whisper base/small offline, Tabler MIT license. Không thấy PIN/cookie/danh sách robot cũ trong bản phát hành.
- **Giới hạn:** Chưa có test kết nối đồng thời 2–5 robot AlphaMini vật lý; các test Node kiểm chứng logic giao diện và API giả lập, không phải bằng chứng firmware/SDK hoạt động trên robot thật.

## Hạn chế

- Chưa test hình ảnh responsive trên Chrome vì workspace chưa gắn Chrome profile cho NEXORA Browser.
- Không chạy các lệnh robot vật lý, không sửa firmware và không tác động camera/micro hay âm lượng trong lượt nâng cấp.
- "Có mặt trên LAN" không đồng nghĩa đã kết nối SDK; giao diện phân biệt hai khái niệm.
- Giới hạn 2 ở đây là số kết nối **đang khởi tạo đồng thời trong một tab**, không phải trần số robot có thể kết nối; số phiên thực tế còn phụ thuộc worker pool, mạng, Windows và firmware.
