# Kiến trúc AlphaMini Web

## Luồng chính

```text
Browser
  │
  ▼
Bridge :8765
  ├── BLE bridge :8766 ──> Windows Bluetooth ──> Wi-Fi provisioning
  └── Worker pool :8770..8785 ──> TCP/WebSocket :8800 ──> Alpha Mini
```

Bridge là lớp điều phối fleet, authentication, queue hành động, assistant và API web. Worker giữ SDK session của đúng một robot.

## Chính sách kết nối

Discovery và control phải tách biệt:

```text
Scan LAN ──> mDNS / ARP / TCP probe ──> discovered
                                         │
                                         │ người dùng bấm Kết nối
                                         ▼
                                  SDK connect / session
```

Không được gọi `sdk.connect()` trong scan, health-check hoặc startup. Auto-connect và auto-reconnect mặc định tắt.

## Dữ liệu bền vững và dữ liệu tạm

- `config/`: cấu hình do người dùng đặt.
- `runtime/`: queue/state/cache/PIN phát sinh khi chạy.
- `logs/`: stdout/stderr/service logs.
- `archive/`: snapshot lịch sử, không được import/call từ active runtime.

## Camera

Camera vẫn là nhánh R&D. Reverse hiện cho thấy VideoLive dùng local MasterSkill `/startavatar` và Tencent iLive; không nên đưa các thử nghiệm CMD109 cũ trở lại đường LAN SDK chính. Xem `camera-integration.md`.
