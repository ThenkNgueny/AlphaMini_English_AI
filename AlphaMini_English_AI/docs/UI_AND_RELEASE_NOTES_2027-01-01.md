# Nhật ký Hoàn thiện Giao diện & Chuẩn hóa (01/01/2027)

Ghi nhận các cập nhật hoàn thiện hệ thống `AlphaMini_English_AI` phục vụ demo và bảo vệ luận văn tốt nghiệp.

## 1. Tích hợp thanh bên & nút Quay lại cho `/pronunciation`

- **Vấn đề trước đó:** Route `/pronunciation` trả thẳng file HTML độc lập `src/pronunciation/index.html`, không đi qua layout chung `base.html` nên thiếu thanh bên điều hướng và nút quay lại khi mở trực tiếp.
- **Giải pháp:**
  - Tạo `src/web/templates/pronunciation.html` có nút **Quay lại** (tự lùi về trang trước cùng origin, mặc định `/robot/chat`), các lối tắt (**Chat tri thức**, **Chat với Robot**, **Luyện nghe**), và tự đồng bộ chủ đề sáng/tối.
  - Cập nhật `src/web/routes_pronunciation.py`: khi mở trực tiếp sẽ render trong `base.html`; khi có `?embed=1` hoặc mở từ `<iframe>` vẫn giữ nguyên bản gọn cho Chat / Robot Chat.
  - Cập nhật `src/web/routes_pages.py` và `src/web/templates/workspace_sidebar_navigation.html` để đánh dấu `active` cho mục **Luyện phát âm**.
- **Kiểm chứng:** `py_compile` thành công; `pytest -q tests/test_pronunciation_web_sample.py` đạt **14/14 passed (0,94s)**.

## 2. Tinh gọn trang Luyện nghe (`/robot/listening`) theo sách Global Success

- **Thay đổi:** Gỡ khu vực MP3 mẫu (**Bài nghe bổ sung** — Đề ôn HK2 lớp 1–5) khỏi `src/web/templates/robot_listening.html`, chỉ giữ lại phần **Bài nghe Global Success lớp 1–12**.
- **An toàn JS:** Thêm kiểm tra null trong `renderTracks()` và `tracks()` tại `src/web/static/js/robot-native.js` để không phát sinh lỗi khi gỡ DOM, đồng thời cập nhật `?v=` tránh cache trình duyệt.
- **Kiểm chứng:** `node --check src/web/static/js/robot-native.js` trả mã `0`; không còn thẻ `#trackGrade` / `#trackRows` trong template.

## 3. Chuẩn hóa & vệ sinh kho mã nguồn

- Chuyển **26 file `*.before_*`** trong `src/` và **1 file `*.bak`** trong `scripts/` (`export_listening_inventory.py.before-supplement.bak`) vào `.runtime/archive/before_backups_20261231/` (đã nằm trong `.gitignore`).
- Xác nhận **0 file backup/tạm** còn sót trong `src/`, `scripts/`, `tests/`, `docs/`, `config/`.
- Xóa thư mục không còn sử dụng `nckh-bm01-working/`.
- Đối chiếu toàn bộ `docs/` với nhánh `origin/main` trên GitHub và hoàn thiện mục lục [`README.md`](README.md) cùng sơ đồ kiến trúc [`PROJECT_STRUCTURE.md`](PROJECT_STRUCTURE.md).
