# AlphaMini Studio Enterprise UI — 03/11/2026

## Mục tiêu

Sau phản hồi rằng giao diện DNTU Solid vẫn chưa đủ chuyên nghiệp, bản Enterprise được thiết kế lại theo định hướng **phần mềm điều khiển thiết bị doanh nghiệp**, không phải landing page quảng cáo. Giữ màu đỏ `#AB1F24` và xanh `#36348E` tham khảo bảng màu CSS công khai của dntu.edu.vn nhưng sử dụng màu một cách có tiết chế; không dùng logo DNTU/không tự nhận là phần mềm của DNTU.

## Những vấn đề UX đã xử lý

1. **Mảng màu đỏ quá lớn:** sidebar đỏ full-height và banner đỏ ở mọi trang gây nặng thị giác, làm các trạng thái robot trở nên thứ yếu. Đã thay bằng sidebar **trắng**, các mục điều hướng xám trung tính, icon SVG Tabler MIT, chỉ mục active có đường đỏ và nền hồng rất nhẹ.
2. **Hero chiếm diện tích:** banner quá cao trên nhiều trang khiến người vận hành phải cuộn mới tới robot/hành động. Đã thay bằng **khối giới thiệu nền trắng thấp**, tiêu đề vừa, 1 đường đỏ mảnh và nút chức năng rõ ràng. Trên màn Tổng quan, hình robot SVG minh họa được ẩn để nhường chỗ cho **trạng thái và robot thật**.
3. **Quá nhiều chi tiết trang trí:** bỏ bóng đổ dày, nền 3D, hoạt cảnh không liên quan; thay bằng card chữ/viền nhẹ, khoảng trắng thống nhất và phân cấp hình ảnh theo công việc.
4. **Thứ bậc thông tin:** topbar trắng rõ tiêu đề trang, kết nối Web Bridge vẫn là trạng thái từ `/api/health`, trạng thái robot thật ở vùng riêng. Banner System Health sử dụng **màu xanh DNTU đơn sắc**, giúp phân biệt chẩn đoán với hành động điều khiển màu đỏ.
5. **Giao diện điều khiển:** D-pad, nút hành động, khung camera tối, khu vực Voice, bài nghe, thẻ trạng thái được thống nhất typography/bo góc/tương phản; không đổi ID/endpoint SDK/micro/Camera.
6. **Đồng nhất ngôn ngữ:** đổi nhãn navigation/topbar sang tiếng Việt: Điều khiển robot, Trợ lý giọng nói, Camera robot, Bài nghe tiếng Anh, Chẩn đoán hệ thống. Không dịch các từ kỹ thuật mà giáo viên cần nhận biết.
7. **Bố cục responsive:** sidebar cố định desktop 248 px, thu xuống 224 px ở màn hình trung bình; mobile dùng menu trượt từ phiên trước, không che điều khiển robot.
8. **Không màu chuyển sắc** trên CSS và trang HTML. Cả giao diện là màu solid; không dùng CDN hoặc build framework khi chạy Portable.

## Triển khai

- `frontend/enterprise.css` là nguồn theme Enterprise cuối cùng sau `premium.css`, `cockpit.css`, `dntu-theme.css`. Giữ các style nền tảng và JS nguyên vẹn để không phá chức năng điều khiển và hệ thống hoạt động.
- `tools/apply_premium_ui.py` đã thêm theme mới và cập nhật nhãn menu; chạy lại để xây dựng 6 trang standalone. Các file có CSS và SVG icon inline nên vận hành offline.
- Đã cập nhật trực tiếp sáu HTML trong bản WebPlus đang phục vụ tại `http://127.0.0.1:8765`; tất cả trả HTTP 200, trong khi Bridge, BLE, SDK và Whisper tiếp tục hoạt động. Không restart, không tự điều khiển robot.

## Kiểm thử

- 54/54 bài kiểm thử phần mềm thành công: UI DNTU & Enterprise (9), Web Health Center (12), Multilingual ASR (11), Smart ASR (6), Project Structure (6), Robot Volume (5), Volume Realtime Volume (5).
- Kiểm tra nav chỉ một instance, trạng thái robot giữ nguyên, generator idempotent, toàn bộ inline JS hợp lệ với Node.
- Bộ test Enterprise bổ sung xác nhận CSS cuối trên cả 6 HTML, màu DNTU vẫn giữ nguyên, breakpoint 860/560, không dùng gradient.
- **Chưa chạy visual screenshot automation** do NEXORA Browser chưa kết nối Chrome profile; bộ test DOM/CSS không thể khẳng định mức độ thẩm mỹ tuyệt đối hoặc layout pixel chính xác trên màn thực.

## Portable

- Phiên bản mới: `releases/AlphaMini-Studio-Windows-x64-20261103-enterprise.zip`
- Embedded Python + Whisper offline base/small + SDK/BLE + camera helper, tuân theo packaging release trước.
- Khi sang máy khác, giải nén và chạy START-MINI.bat; không chuyển PIN, cookie, API key hoặc lịch sử robot giữa các máy.


## Kết quả vận hành và phát hành đã xác minh

- Bản Enterprise đang phục vụ qua **http://127.0.0.1:8765**; 6/6 URL trả HTTP **200** với CSS Enterprise và sidebar mới. Không restart Web/robot; các dịch vụ `8765`, `8766`, `8770`, `8798` vẫn đang LISTEN.
- **54/54 tests pass**: DNTU/Enterprise UI (9), Web Health (12), Multilingual ASR (11), Smart ASR (6), Structure (6), Robot Volume (5), Volume Realtime (5). Kiểm tra JavaScript inline với Node và generator idempotent.
- Đã đóng gói `D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103-enterprise.zip`, **706,353,245 bytes** (~673.6 MiB), **4,932 files**. SHA256: `2360268aef03b19058f0daef00ef11e3f44aa66bded8a6ce6b7620076cec8adf`.
- Kiểm tra ZIP thực tế: tất cả 6 HTML có Enterprise CSS, SVG icon MIT + LICENSE, Whisper base/small, Camera silent-preview helper. Không thấy `control-pin.txt` hoặc `known_robots.json` trong ZIP. Đối chiếu SHA256 trùng file `.sha256`.
- Các bài kiểm thử chưa thay thế được visual review **trong trình duyệt thực**: ứng dụng Chrome của workspace chưa được kết nối với công cụ NEXORA Browser. Ảnh chụp desktop chỉ thấy ChatGPT, không phải UI AlphaMini nên không được dùng làm bằng chứng xác nhận layout.
- Để xem giao diện đang chạy, làm mới bắt buộc `Ctrl+F5` tại `http://127.0.0.1:8765/`.

## Giới hạn

- Đây là thay đổi giao diện/UI, không thay đổi firmware robot, kết quả thực của microphone, camera hoặc tăng độ chính xác giọng nói.
- Để đánh giá trực quan có cơ sở, cần screenshot trình duyệt máy Windows ở viewport 1440x900 và 390x844, với trạng thái robot online/offline. Nếu có màn hình lệch hoặc component bị tràn, kiểm tra screenshot sẽ giúp chỉnh trực tiếp thay vì chỉ suy đoán từ CSS.
