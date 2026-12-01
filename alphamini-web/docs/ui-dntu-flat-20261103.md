# AlphaMini Studio — DNTU Solid UI (03/11/2026)

## Yêu cầu và kết quả

Người dùng yêu cầu loại bỏ hiệu ứng chuyển màu/gradient và đưa giao diện về đúng bảng màu tham chiếu của https://dntu.edu.vn, đồng thời hoàn thiện các chi tiết thị giác theo hướng phần mềm điều khiển robot chuyên nghiệp.

Đã cập nhật trực tiếp **toàn bộ 6 trang** (`index`, `control`, `assistant`, `camera`, `listening`, `system`) trên source và hệ thống Windows đang chạy qua Alp. Không chạy lệnh robot, không cài app Android, không đổi mô hình Whisper hay API key.

## Quy chuẩn màu (nguồn CSS công khai DNTU kiểm chứng 03/11/2026)

- **Đỏ chủ đạo:** `#AB1F24`
- **Đỏ đậm/hover/sidebar:** `#911C24`
- **Xanh phụ trợ:** `#36348E`
- **Canvas:** `#f8f8fa`
- **Cards:** `#ffffff`

Đây là **thiết kế dựa theo bảng màu DNTU**, không phải giao diện/chứng nhận chính thức của trường; không sử dụng logo DNTU để tránh ngụ ý liên kết chính thức.

## Công việc thực tế

1. Xóa **toàn bộ** gradient khỏi `frontend/premium.css`, `frontend/cockpit.css`, `frontend/dntu-theme.css` và CSS nội bộ của cả sáu HTML. Không chỉ dùng một lớp CSS che gradient cũ: các tệp phát hành đều **0** biểu thức `linear-gradient(` / `radial-gradient(` / `conic-gradient(`.
2. Thay sidebar bằng **đỏ DNTU solid** (`#911C24`), mục đang chọn **đỏ chính** (`#AB1F24`), không hiệu ứng pha màu.
3. Topbar trắng với **hai dải màu tách biệt**: 80% đỏ và 20% xanh, dùng hai pseudo-elements với màu nền riêng chứ không dùng gradient.
4. Hero/trang giới thiệu/bảng sức khỏe dùng **đỏ DNTU đơn sắc**, có một thanh xanh ở mép phải và đường viền hình học nhẹ; không ảnh giả, không animation gây nhiễu.
5. Nút hành động chính đỏ, hover đỏ đậm; link chẩn đoán và badge thông tin dùng xanh DNTU; thẻ nội dung trắng/xám nhạt.
6. Thêm các chi tiết đồng nhất: đường đỏ trước heading, viền đỏ/xanh luân phiên ở ô chỉ số, logo robot nền đỏ với chấm xanh, active nav rõ ràng, form/badge/focus thống nhất, khoảng cách và bo góc tinh tế, dashboard cards nét hơn.
7. D-pad Control, ASR Voice, Camera, Listening và System Health giữ dữ liệu thật/ID gốc; hiệu ứng pulse/sóng âm không được thay thế bằng dữ liệu giả.
8. Vẫn sử dụng Tabler Icons MIT đã đóng gói offline; mobile drawer, di chuyển trạng thái robot thực về topbar và hỗ trợ `prefers-reduced-motion` được giữ lại.
9. Cập nhật hướng dẫn chuyển sang máy khác và đóng gói phiên bản **DNTU Solid** riêng, không ghi đè ZIP phát hành trước.

## Các điểm đã kiểm tra

- **53/53 smoke tests thành công**: DNTU UI 8, Web Health 12, Multilingual ASR 11, Smart ASR 6, project 6, volume 5, realtime volume 5.
- Bổ sung regression `test_strictly_solid_dntu_palette_no_css_gradients`: kiểm tra **3 CSS shared và cả 6 HTML** không chứa gradient, có màu chính, nút/hero/sidebar solid và topbar đỏ-xanh tách riêng.
- Bộ generator `tools/apply_premium_ui.py` chạy lại không làm thay đổi file (idempotent); JS của mọi trang parse thành công với Node.
- Đã copy 6 HTML đến thư mục frontend của WebPlus **đang chạy tại cổng 8765**; HTTP 200 với 0 gradient trên từng trang; Web Bridge/BLE/SDK/Whisper vẫn LISTEN (8765/8766/8770/8798).
- Bản Portable mới kiểm tra ZIP đủ 6 trang, Tabler MIT license, camera helper, Whisper base/small offline, không mang PIN/known robot state; SHA256 khớp.

## Bản phát hành

`D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103-dntu-solid.zip`

- Dung lượng **706,332,255 bytes** (~673.6 MiB).
- 4,931 file.
- SHA256: `bc4b46e35192515dbc35172faf38b4c3c3c8bb27272d608f2ce0d1f1cf225c6a`.
- File checksum: `AlphaMini-Studio-Windows-x64-20261103-dntu-solid.sha256`.

## Hướng dẫn

- Đang dùng phiên web: mở lại `http://127.0.0.1:8765` và **Ctrl+F5** để tải trang cập nhật.
- Mang sang PC khác: giải nén ZIP, chạy `START-MINI.bat`, mở `http://127.0.0.1:8765` và dùng PIN được in trên máy nhận.
- Chỉnh màu/spacing tại `frontend/dntu-theme.css`, build lại HTML qua `python tools/apply_premium_ui.py`.

## Chưa được xác minh

Không có trình duyệt Chrome gắn với tài khoản/profile của workspace NEXORA; gọi Chrome từ Windows execution bị chặn do chính sách browser-account isolation. Do đó chưa hoàn thành screenshot visual QA trên viewport 390/768/1440 hoặc thử tương tác thực bằng chuột/touch. HTTP/DOM/JS/CSS-contract tests **không thay thế** kiểm tra thị giác. Tính năng camera thật, độ chính xác nhận diện micro robot và điều khiển servo cũng chưa được thử lại trên hardware trong lượt nâng cấp giao diện này.
