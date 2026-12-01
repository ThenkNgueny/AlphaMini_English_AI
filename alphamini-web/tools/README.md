# Developer tools

Thư mục này không nằm trên đường chạy production.

- `camera/`: probe và reverse camera/video.
- `diagnostics/`: kiểm tra trạng thái, đọc log, scan/probe.
- `benchmarks/`: benchmark và output liên quan.
- `migrations/`: script vá/chuyển đổi một lần; không được gọi từ runtime.
- `maintenance/`: tiện ích bảo trì khác.

Nếu một script trở thành dependency của hệ thống, hãy chuyển logic đó vào `backend/` thay vì gọi trực tiếp từ `tools/`.
