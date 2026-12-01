# Manual Connection Policy

AlphaMini Web chỉ cho phép mở SDK session sau hành động rõ ràng của người dùng.

- Startup: không tự kết nối robot.
- LAN discovery: không gọi `sdk.connect()`.
- Health check: không gọi `sdk.connect()`.
- Robot từng kết nối: chỉ khôi phục identity ở trạng thái offline/discovered.
- Mất kết nối: không tự reconnect.
- BLE Wi-Fi provisioning thành công: chỉ tìm robot trên LAN; không tự mở SDK session.
- Connect/Connect selected/Connect by IP: đây là các đường hợp lệ để mở session.
