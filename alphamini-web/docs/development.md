# Hướng dẫn phát triển

## Chu trình thay đổi

1. Sửa active source trong `backend/`, `frontend/`, `sdk/` hoặc `config/`.
2. Nếu cần thử nghiệm, tạo script trong nhóm phù hợp dưới `tools/`.
3. Chạy `verify.bat`.
4. Chạy `restart.bat`.
5. Chạy `health-check.bat` và kiểm tra UI.

## Snapshot

Không để snapshot cạnh source active. Snapshot thủ công đặt theo đường dẫn tương ứng trong `archive/snapshots/`.

## Encoding

Toàn bộ source text dùng UTF-8. Không lưu lại nội dung đã bị decode qua ANSI/Windows-1252. Smoke-test sẽ chặn các marker mojibake phổ biến.
