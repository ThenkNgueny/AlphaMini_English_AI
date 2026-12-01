# Khắc phục lỗi Cockpit UI và áp dụng bảng màu DNTU — 03/11/2026

## Nguồn màu sắc và phạm vi

Người dùng yêu cầu sửa lỗi giao diện và dùng màu chủ đạo theo website Trường Đại học Công nghệ Đồng Nai.
Đã trực tiếp đối chiếu trang **https://dntu.edu.vn** và CSS công khai `https://dntu.edu.vn/css/style.css?v=1791945442` (ngày 03/11/2026):
- Đỏ thương hiệu hiển thị nhiều lần trong CSS: **#AB1F24**.
- Đỏ đậm: **#911C24**.
- Xanh lam / tím than: **#36348E**.
- Nền trắng và xám rất nhạt. Đây là **giao diện lấy cảm hứng từ bảng màu website**, không sao chép logo hoặc tuyên bố giao diện là sản phẩm chính thức của DNTU. Bài viết từ trường ngày 03/12/2025 xác nhận hệ nhận diện **đỏ + xanh**: https://dntu.edu.vn/tin-tuc/ngam-nhin-hanh-trinh-hai-thap-ky-cua-dntu-qua-bo-nhan-dien-mang-dam-ban-sac-nha-truong

## Hai lỗi UI xác minh và đã sửa

### 1. Literal `\\n` hiển thị như chữ trên trang

Trong `tools/apply_premium_ui.py`, các chuỗi của `nav()` và `topbar()` bị **double-escape** dấu xuống dòng, tạo ra **19 chuỗi backslash-n** trong mỗi HTML (trong đó có sidebar hiển thị trực tiếp). Trình duyệt không xử lý đây là dấu xuống dòng HTML mà có thể render thành ký tự rác hoặc tạo khoảng trắng không mong đợi.

- Sửa formatter để phát dấu xuống dòng `\n` thực thay vì `\\n` dạng text.
- Bộ sinh xóa đúng các escape cũ trong phần markup **ngoài các khối `<script>`/`<style>`** để không sửa JS regex hay chuỗi dữ liệu.
- Kiểm tra trên **cả 6 trang**: `nav_escaped_newlines=0`, không còn raw text node sai.
- Re-run generator twice bảo đảm **idempotent**, không lặp style/nav/script.

### 2. Trạng thái robot thật biến mất khi thêm Cockpit

Cockpit UI bản trước ẩn header cũ `body > header` để hiện topbar mới. Nhưng header cũ chứa `#status`, `#dot` và với System chứa `#connectionStatus`, nên **trạng thái kết nối robot/phiên không còn nhìn thấy**.

- Tạo vùng `#studioRuntimeStatus` trên topbar mới.
- Shared JS di chuyển **chính DOM node `.status` hoặc `.status-mini`** từ header cũ sang topbar. Không clone ID, không reset event listener hoặc bỏ trạng thái.
- Áp dụng trên index/control/assistant/system; ở camera/listening nếu không có status native thì vùng trống không hiển thị.
- Mobile vẫn thấy badge trạng thái trên hàng thứ hai (không biến mất khi viewport nhỏ).
- Mobile drawer có `inert` khi đóng, tập trung vào link đầu khi mở, Escape trả focus về nút menu.
- Xác minh `#status` và `#dot` duy nhất ở các trang tương ứng và `#connectionStatus` duy nhất trên System.

## Thiết kế mới DNTU

`frontend/dntu-theme.css` là lớp ưu tiên cuối cùng sau `premium.css` và `cockpit.css`. Giao diện đồng bộ 6 trang:
- Sidebar chuyển từ xanh navy/purple sang **đỏ rượu + đỏ thương hiệu DNTU**. Active item nổi bật.
- Topbar trắng, vạch thương hiệu đỏ/xanh; hiển thị trạng thái Web Bridge **và** trạng thái robot/phiên thật khi trang có dữ liệu.
- Hero nền đỏ rượu, typography trắng; controls và nút primary `#AB1F24`, hover `#911C24`.
- Card trắng, viền xám mềm, input và bảng trạng thái trung tính; focus-visible tương phản.
- Giữ nút hành động nguy hiểm khác biệt bằng nhãn/kiểu nền đỏ nhạt; không đổi logic điều khiển.
- Desktop/tablet/mobile và prefers-reduced-motion.
- Các icon Tabler MIT vẫn hoạt động offline. Không yêu cầu CDN hay React.

## Quy trình chỉnh sửa giao diện

1. Sửa `frontend/dntu-theme.css` (màu/spacing) hoặc `frontend/cockpit.css` (bố cục).
2. Chạy `python tools/apply_premium_ui.py` để xây dựng HTML độc lập (thành phẩm có CSS và icon inline).
3. Các ID robot, nút Control, Camera, AI Assistant, Listening, PIN, `/api/health` giữ nguyên.
4. Khi cập nhật web đang chạy từ bản Portable staging, copy chính xác sáu HTML vào `staging-20261103-webplus/AlphaMini-Studio/frontend/`, **không restart** robot/SDK; người dùng dùng Ctrl+F5 để refresh.
5. Bản phát hành độc lập mới dự kiến `releases/AlphaMini-Studio-Windows-x64-20261103-dntu.zip`.

## Phạm vi kiểm thử

- `tests/smoke/test_dntu_ui.py`: kiểm tra màu DNTU, contrast >4.5 white/red/blue, text node sạch literal newline, chỉ 1 sidebar + topbar/status, JS parse với Node, trường control ID gốc còn nguyên, generator chạy lại không sửa file.
- Cộng các bộ test hiện hành `test_web_health_center.py`, `test_multilingual_asr.py`, `test_smart_asr_config.py`, `test_project_structure.py`, `test_robot_volume.py`, `test_volume_realtime.py`.
- Kiểm tra HTTP 200 của cả 6 trang trên web đang chạy.
- Kiểm tra ZIP chứa đủ theme, Tabler license, camera preview helper, Whisper models và manifest SHA256.


## Kết quả cuối cùng 03/11/2026

- Đã áp dụng trực tiếp cả 6 HTML vào **WebPlus đang chạy**, không restart web, SDK, Whisper và không tác động robot. Các URL `http://127.0.0.1:8765/{index,control,assistant,camera,listening,system}.html` đều trả HTTP 200 và chứa DNTU theme.
- **52/52 test pass:** DNTU UI (7), Web/System Health (12), ASR (11), Smart ASR (6), structure (6), volume (5), realtime volume (5).
- Kiểm thử nav không còn chuỗi ký tự `\\n` xuất hiện thành chữ, các ID điều khiển chỉ có một phiên bản, JavaScript inline hợp lệ theo Node, generator chạy lại không tạo thay đổi.
- Đã sửa bố cục **trạng thái robot trên mobile** thành flex item độc lập của topbar, không chen giữa những nút trạng thái web trong cùng một hàng. ZIP chứa **cả sáu trang phiên bản sửa cuối**.
- ZIP hoàn chỉnh: `D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103-dntu.zip` (**706,325,806 bytes**, **4,931 entries**).
- SHA256 xác minh: `2abb04da9aa0dfc05f02b39dd42c777cd59201a774307c7a02b2ee992c491e6a`, trùng file `.sha256`.
- Đã kiểm tra file thiết yếu trong archive: DNTU CSS, đủ 6 HTML có đúng thứ tự topbar, MIT icon license, `silent_preview.dex`, Whisper small model.
- Web vẫn đang chạy; `GET /api/health` trả HTTP 200.
- **Chưa làm visual regression qua browser Chrome** do workspace NEXORA Browser chưa liên kết Chrome profile; cần người dùng xác nhận hiển thị bằng Ctrl+F5 và chụp màn hình nếu còn bất thường.

## Giới hạn kiểm thử cần công bố

Browser profile chưa kết nối NEXORA Browser, không thể chụp ảnh màn hình trình duyệt AlphaMini để so sánh pixel-level trong lượt này. Kiểm thử HTML/CSS/JS/HTTP không thay thế được visual regression và kiểm tra tương tác thật bằng chuột trên màn hình 390/768/1440px. Chưa thử camera robot/micro thật hoặc điều khiển servo; không nên tuyên bố đã kiểm chứng hardware.
