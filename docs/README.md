# Tài liệu dự án AlphaMini English AI

**Nếu mới tiếp nhận dự án, chỉ cần đọc 3 tài liệu sau, theo đúng thứ tự:**

| Tài liệu | Dành cho ai? | Nội dung |
| --- | --- | --- |
| [README gốc](../README.md) | Tất cả thành viên | Giới thiệu, tải dữ liệu, chạy nhanh và địa chỉ Web |
| [Cài đặt & vận hành Windows](SETUP_WINDOWS.md) | Người cài đặt/chuyển máy | Môi trường, model, backup Fuseki, chạy dịch vụ, lỗi thường gặp |
| [Kiến trúc & hướng dẫn phát triển](PROJECT_GUIDE.md) | Người đọc/sửa code, QA | Module, pipeline KB/RAG, quy tắc dữ liệu, Robot Chat, cách kiểm thử |

**Tải model và kho tri thức:** [Google Drive AlphaMini English AI](https://drive.google.com/drive/folders/1Cl9AUhzvFSEK4__fg04MELzdii9F5UIZ?usp=sharing). Sau khi tải, đối chiếu gói thực tế trước khi khôi phục theo SETUP_WINDOWS.md.

## Cấu trúc tài liệu

- **Tài liệu bàn giao hiện hành:** README gốc, SETUP_WINDOWS.md, PROJECT_GUIDE.md.
- **Tài liệu kỹ thuật chi tiết/lịch sử:** các tệp khác trong thư mục docs/ ghi nhận thiết kế, lần sửa lỗi, kết quả test và kế hoạch tại từng thời điểm. Chúng hữu ích để truy vết nhưng có thể đã lỗi thời.
- **Nguồn chính xác cuối cùng:** source code trong src/, config/, scripts/; phải kiểm tra thực tế trước khi thay đổi dữ liệu hoặc deploy.

- [Hướng dẫn người dùng: Chat, Robot, ôn tập và ví dụ QA](USER_GUIDE.md).

## Checklist bàn giao

- [ ] Tải đủ model và kho tri thức, xác minh danh mục 16 nguồn sách.
- [ ] Fuseki có đúng Dataset /AlphaminiEnglishAi với graph nguồn.
- [ ] E5 model/index đúng cấu hình; Ollama nhận model qwen3:1.7b khi sử dụng.
- [ ] Web 8000 hoạt động, các trang /chat, /robot/chat, /upload, /mapping truy cập được.
- [ ] Câu trả lời được đối chiếu theo lớp/Unit/trang PDF.
- [ ] Ghi rõ robot thật đã được kiểm tra trên phần cứng hay mới chỉ mô phỏng.
- [ ] Không chia sẻ PIN/token/model bản quyền hoặc database sản xuất qua Git.
