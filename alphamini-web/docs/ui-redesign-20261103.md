# AlphaMini Studio Cockpit UI — 03/11/2026

## Mục tiêu
Thay thế phong cách navbar viên thuốc + gradient tím dày đặc bằng dashboard điều khiển robot hiện đại, chuẩn desktop/ tablet/mobile, phù hợp chạy offline trên máy Windows x64. Giữ nguyên SDK, API, form ID, endpoint gọi robot, microphone, camera và an toàn PIN.

## Open-source UI đã tích hợp

**Tabler Icons (MIT) — assets THỰC, không chỉ tham khảo**:
- Repository: https://github.com/tabler/tabler-icons
- Commit cố định của bộ asset hiện tại: `ed177a085b652fe04ec4f37ced867c94621e7840`.
- 31 SVG icon được vendor từ repo tại `frontend/vendor/tabler-icons/`.
- Giấy phép và bản quyền MIT có trong `frontend/vendor/tabler-icons/LICENSE`, tệp `SOURCE.md` mô tả nguồn.
- Icon được inline tự động khi build các trang bởi `tools/apply_premium_ui.py`, **không yêu cầu CDN**, không phát sinh request tới GitHub khi người dùng mở web.

**Thiết kế tham khảo**:
- Tabler UI (MIT): https://github.com/tabler/tabler — nhịp khoảng trắng, bố cục công cụ, card và điều hướng của dashboard.
- shadcn/ui (MIT): https://github.com/shadcn-ui/ui — tính nhất quán của control/form, accessibility, typography; **không tích hợp thư viện React shadcn/ui**, vì giao diện dự án là HTML/JS thuần và cần giữ offline SDK.
- Không bundle ApexCharts hoặc third-party chart runtime (tránh bloat/licensing, không tạo chart giả cho dữ liệu robot).

## Nâng cấp thực tế

1. **Sidebar cố định trên desktop** màu navy graphite, 6 mục rõ ràng với icon SVG thực; không còn thanh điều hướng pill ngang chiếm diện tích.
2. **Topbar thống nhất** trên sáu trang: breadcrumb, tiêu đề module, ngày hệ thống, trạng thái **Web Bridge** thật (lấy `GET /api/health`). Không mạo nhận robot đang online khi chỉ có Web Bridge.
3. **Mobile drawer** bên trái ở viewport <=860px, nút mở có ARIA expanded và aria-controls, overlay và Escape để đóng. Không còn thanh menu cuộn ngang gây khó thao tác.
4. **Design system Cockpit** thêm ở `frontend/cockpit.css`: dark rail + neutral main canvas, typography, semantic controls, hierarchy cards/forms/dialogs, focus-visible, status/feedback, responsive 1180/860/560px và prefers-reduced-motion.
5. **Hero banners** graphite/cobalt/cyan với grid tinh tế, độ tương phản tốt hơn; thống nhất toàn bộ 6 trang.
6. **Trang Control** vẫn có directional D-pad, queue, điều khiển đa robot thật; các điều khiển và DOM IDs giữ nguyên.
7. **AI Assistant** giữ ASR diagnostics, trạng thái hội thoại, lựa chọn ngôn ngữ; camera vẫn chỉ được báo LIVE khi có frame thật; Listening vẫn chỉ có 5 track mẫu (không làm giả thư viện).
8. **Không phụ thuộc mạng** cho UI runtime: tất cả icon/style/scripts được inline vào 6 HTML, không yêu cầu npm/pip/CDN khi chuyển máy. Các file SVG MIT và ghi công vẫn được đóng gói.
9. **Generator idempotent**: `tools/apply_premium_ui.py` nhận hai nguồn CSS (`premium.css` và `cockpit.css`), tập hợp sidebar/topbar/js và bỏ qua khi file không có thay đổi. Điều này giúp tránh ghi đè functionality/ID và cộng whitespace khi build lại.
10. Test bảo vệ: `tests/smoke/test_web_health_center.py` kiểm chứng đủ 6 trang, SVG/license/repo, viewport breakpoints, navbar/sidebar/menu, và Node syntax check cho mọi JS inline.

## Kiến trúc để bảo trì

- Edit `frontend/cockpit.css` để đổi giao diện trên cả sáu trang.
- Rerun `python tools/apply_premium_ui.py` để dựng 6 HTML standalone.
- `frontend/premium.css` chứa tương thích giao diện legacy, `cockpit.css` là lớp design cuối được ưu tiên.
- `tools/design/vendor_tabler_icons.py` có thể refresh nguồn icon theo một commit SHA tương ứng; kiểm tra commit/license trước khi phát hành lại.
- Không xóa hoặc thay đổi các JS gốc điều khiển robot; shared script mới dùng IIFE, không tạo biến JS toàn cục, và chỉ GET endpoint /api/health.

## Kiểm thử đã chạy

- Web UI hiện đang được serve tại `http://127.0.0.1:8765`; cả 6 trang được xác minh HTTP 200 và HTML có sidebar, topbar và inline Tabler SVG.
- `tests/smoke/test_web_health_center.py`: 12/12 pass, bao gồm tính hợp lệ của JS theo `node --check`, không kết nối robot thật.
- `tests/smoke/test_project_structure.py`: 6/6 pass; `tests/smoke/test_smart_asr_config.py`: 6/6 pass.
- Chưa có kết quả ảnh chụp browser/visual regression pixel-by-pixel. Browser Chrome của workspace hiện không được bind vào NEXORA Browser; không vượt qua cơ chế profile isolation.
- Chưa thử mouse/touch thực tế trên màn hình mobile và chưa đo Lighthouse/Core Web Vitals.

## Release

Nguồn và UI live đã nâng cấp. Bản ZIP mới giữ các thành phần offline Whisper base/small, SDK Windows, camera helper và thành phần WebPlus; tên dự kiến: `releases/AlphaMini-Studio-Windows-x64-20261103-cockpit.zip`.


## Kết quả build và vận hành đã xác minh

**Ngày 03/11/2026:** Bản Cockpit mới đã đóng gói xong.

- ZIP: `releases/AlphaMini-Studio-Windows-x64-20261103-cockpit.zip`
- Dung lượng: **706,307,872 bytes** (~673.6 MiB); **4,930 file**.
- SHA256: `881b7b71e831b885a33e28d9a01b33889d517da2304fea5854da43f0e9b3ac49`.
- Kiểm tra SHA256 từ file `.sha256`: **trùng khớp**.
- Kiểm tra trực tiếp nội dung ZIP: có `frontend/vendor/tabler-icons/LICENSE`, `SOURCE.md`, SVG, các trang HTML với sidebar+topbar và model Whisper offline + camera helper: **đạt**.
- **45/45 bài smoke test offline** đạt: Health Center (12), ASR (11), Smart Config (6), Project Structure (6), Robot Volume (5), Volume Realtime (5).
- Cả **6 URL giao diện hiện có** đã được cập nhật trực tiếp vào bản WebPlus đang chạy tại `http://127.0.0.1:8765`: mọi trang trả HTTP 200 với sidebar+topbar+Tabler SVG.
- **Không dừng hay kết nối lại robot**, không đổi PIN/AI provider, không khởi động lại dịch vụ. Chỉ cần browser **Ctrl+F5** trên trang đang mở để thấy giao diện mới.
- Không có screenshot Chrome của browser profile vì workspace chưa được bind vào NEXORA Browser; không tuyên bố đã làm visual QA pixel-by-pixel.

## Giới hạn

Đây là nâng cấp *giao diện*, không phải thay đổi model Whisper, robot firmware, khả năng camera stream hay chuẩn xác giọng nói. Camera và robot chỉ có trạng thái thực nếu thực sự kết nối; không tạo đồ thị/rating giả mạo.
