# AlphaMini Web

Hệ thống web điều khiển nhiều robot UBTECH Alpha Mini trên Windows, hỗ trợ LAN/Wi-Fi, BLE provisioning, trợ lý giọng nói và nghiên cứu camera.

## Nguyên tắc kiến trúc

- **Kết nối robot là thủ công**: quét LAN chỉ phát hiện thiết bị; chỉ nút **Kết nối** mới được phép mở phiên SDK.
- **Một robot = một SDK worker**: mỗi robot được gán một worker độc lập trong dải `8770..8785`.
- **Active source tách khỏi lịch sử thử nghiệm**: code đang chạy không chứa `pre-*`, `.bak`, probe hay output benchmark.
- **Runtime là dữ liệu sinh khi chạy**: state và cache nằm trong `runtime/`; log nằm trong `logs/`.
- **Reverse engineering tách riêng**: APK/JADX/Ghidra và nghiên cứu firmware nằm ở `../alphamini-research/`.

## Cấu trúc dự án

```text
alphamini-web/
├─ backend/                  # Python runtime đang chạy
│  ├─ bridge.py              # HTTP API + web gateway :8765
│  ├─ multilingual_asr_service.py
│  └─ workers/
│     ├─ windows_alpha_worker.py  # SDK/LAN worker :8770..8785
│     └─ ble_bridge_windows.py    # BLE bridge :8766
├─ frontend/                 # Giao diện web active
│  ├─ index.html             # Kết nối / fleet
│  ├─ control.html           # Điều khiển robot
│  ├─ assistant.html         # Trợ lý AI
│  └─ camera.html            # Camera
├─ sdk/mini/                 # Alpha Mini Python SDK dùng bởi runtime
├─ config/                   # Cấu hình bền vững
├─ scripts/                  # start / stop / restart / verify
├─ tools/                    # Công cụ dành cho phát triển
│  ├─ camera/
│  ├─ diagnostics/
│  ├─ benchmarks/
│  ├─ migrations/
│  └─ maintenance/
├─ tests/smoke/              # Kiểm tra không cần robot
├─ docs/                     # Kiến trúc và tài liệu kỹ thuật
├─ runtime/                  # State/cache sinh khi chạy (gitignored)
├─ logs/                     # Log runtime (gitignored)
├─ archive/                  # Snapshot và experiment cũ (gitignored)
└─ project-structure.json    # Hợp đồng cấu trúc cho tooling
```

## Chạy hệ thống

```bat
start.bat
```

- Web local: `http://127.0.0.1:8765`
- Web LAN: script khởi động sẽ in địa chỉ IP hiện tại.
- BLE bridge: `127.0.0.1:8766`
- SDK workers: `127.0.0.1:8770..8785`
- Robot control endpoint: TCP `8800`

Dừng hoặc khởi động lại:

```bat
stop.bat
restart.bat
```

## Kiểm tra trước khi sửa / bàn giao

```bat
verify.bat
health-check.bat
```

`verify.bat` kiểm tra Python syntax, JavaScript syntax, UTF-8 frontend, cấu trúc thư mục và chính sách manual-connect mà không cần robot.

## Quy tắc phát triển

1. Không tạo file `*.pre-*` hoặc `*.bak` trong `backend/`, `frontend/`, `scripts/`, `config/`, `sdk/`. Nếu cần snapshot tạm, đặt trong `archive/snapshots/`.
2. Probe/debug dùng `tools/diagnostics/` hoặc `tools/camera/`; script migration một lần dùng `tools/migrations/`.
3. Không đặt script `.py/.js/.ps1` trong `runtime/`.
4. Mọi tính năng kết nối mới phải giữ nguyên nguyên tắc **scan ≠ connect**.
5. Sau thay đổi frontend/backend phải chạy `verify.bat` trước khi restart.
