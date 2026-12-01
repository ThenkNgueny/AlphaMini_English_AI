from pathlib import Path
root=Path(r'D:\KB\english-robot-rag\alphamini-web')
# Move the restructure helper itself out of runtime after it has run.
p=root/'runtime'/'restructure_project.py'
if p.exists():
    dst=root/'tools'/'migrations'/'restructure_project.py'
    dst.write_bytes(p.read_bytes()); p.unlink()

readme='''# AlphaMini Web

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
'''
(root/'README.md').write_text(readme,encoding='utf-8')

tools='''# Developer tools

Thư mục này không nằm trên đường chạy production.

- `camera/`: probe và reverse camera/video.
- `diagnostics/`: kiểm tra trạng thái, đọc log, scan/probe.
- `benchmarks/`: benchmark và output liên quan.
- `migrations/`: script vá/chuyển đổi một lần; không được gọi từ runtime.
- `maintenance/`: tiện ích bảo trì khác.

Nếu một script trở thành dependency của hệ thống, hãy chuyển logic đó vào `backend/` thay vì gọi trực tiếp từ `tools/`.
'''
(root/'tools'/'README.md').write_text(tools,encoding='utf-8')

arch='''# Kiến trúc AlphaMini Web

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
'''
(root/'docs'/'architecture.md').write_text(arch,encoding='utf-8')

dev='''# Hướng dẫn phát triển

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
'''
(root/'docs'/'development.md').write_text(dev,encoding='utf-8')

policy='''# Manual Connection Policy

AlphaMini Web chỉ cho phép mở SDK session sau hành động rõ ràng của người dùng.

- Startup: không tự kết nối robot.
- LAN discovery: không gọi `sdk.connect()`.
- Health check: không gọi `sdk.connect()`.
- Robot từng kết nối: chỉ khôi phục identity ở trạng thái offline/discovered.
- Mất kết nối: không tự reconnect.
- BLE Wi-Fi provisioning thành công: chỉ tìm robot trên LAN; không tự mở SDK session.
- Connect/Connect selected/Connect by IP: đây là các đường hợp lệ để mở session.
'''
(root/'docs'/'connection-policy.md').write_text(policy,encoding='utf-8')

# Smoke test.
test=r'''from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]

class ProjectStructureSmokeTests(unittest.TestCase):
    def test_required_active_files_exist(self):
        required = [
            'backend/bridge.py',
            'backend/multilingual_asr_service.py',
            'backend/workers/windows_alpha_worker.py',
            'backend/workers/ble_bridge_windows.py',
            'frontend/index.html', 'frontend/control.html',
            'frontend/assistant.html', 'frontend/camera.html',
            'scripts/start.ps1',
        ]
        for rel in required:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_no_snapshots_in_active_source(self):
        for folder in ['backend','frontend','scripts','config','sdk']:
            for p in (ROOT/folder).rglob('*'):
                if not p.is_file():
                    continue
                name=p.name.lower()
                self.assertNotRegex(name, r'(^|[._-])pre([._-]|$)|\.bak$', str(p))

    def test_runtime_contains_no_source_scripts(self):
        forbidden={'.py','.js','.ps1'}
        offenders=[p.name for p in (ROOT/'runtime').glob('*') if p.is_file() and p.suffix.lower() in forbidden]
        self.assertEqual([], offenders)

    def test_manual_connection_defaults(self):
        start=(ROOT/'scripts/start.ps1').read_text(encoding='utf-8')
        self.assertNotIn("ALPHA_AUTO_CONNECT = 'true'", start)
        self.assertNotIn("ALPHA_AUTO_RECONNECT = 'true'", start)
        self.assertNotIn("ALPHA_MINI_AUTO_RECONNECT = 'true'", start)
        worker=(ROOT/'backend/workers/windows_alpha_worker.py').read_text(encoding='utf-8')
        self.assertIn('ALPHA_AUTO_CONNECT", "false"', worker)
        self.assertIn('ALPHA_AUTO_RECONNECT", "false"', worker)
        runtime_connects=[line for line in worker.splitlines() if 'sdk.connect(' in line and not line.lstrip().startswith('#')]
        self.assertEqual(1, len(runtime_connects), runtime_connects)

    def test_frontend_has_no_common_mojibake(self):
        markers=['HÃ','Ä','áº','á»','ðŸ','â€','â†','Æ°','\ufffd']
        for p in (ROOT/'frontend').glob('*.html'):
            text=p.read_text(encoding='utf-8')
            bad=[m for m in markers if m in text]
            self.assertFalse(bad, f'{p.name}: {bad}')

if __name__ == '__main__':
    unittest.main(verbosity=2)
'''
(root/'tests'/'smoke'/'test_project_structure.py').write_text(test,encoding='utf-8')

verify=r'''$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Missing .venv Python' }

Write-Host '[1/4] Python syntax'
& $Python -m py_compile `
    (Join-Path $Root 'backend\bridge.py') `
    (Join-Path $Root 'backend\multilingual_asr_service.py') `
    (Join-Path $Root 'backend\workers\windows_alpha_worker.py') `
    (Join-Path $Root 'backend\workers\ble_bridge_windows.py')

Write-Host '[2/4] Structure smoke tests'
& $Python -m unittest discover -s (Join-Path $Root 'tests\smoke') -p 'test_*.py' -v

Write-Host '[3/4] Frontend JavaScript syntax'
$Node = Get-Command node.exe -ErrorAction SilentlyContinue
if ($Node) {
    $Tmp = Join-Path $env:TEMP 'alphamini-jscheck'
    New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
    & $Python -c "from pathlib import Path; import re,sys; root=Path(sys.argv[1]); out=Path(sys.argv[2]); [(out/(p.stem+'.js')).write_text('\n'.join(re.findall(r'<script(?:[^>]*)>(.*?)</script>',p.read_text(encoding='utf-8'),re.S|re.I)),encoding='utf-8') for p in root.glob('*.html')]" (Join-Path $Root 'frontend') $Tmp
    Get-ChildItem $Tmp -Filter '*.js' | ForEach-Object { & $Node.Source --check $_.FullName }
} else {
    Write-Host 'node.exe not found; JS syntax check skipped.' -ForegroundColor Yellow
}

Write-Host '[4/4] Project structure manifest'
if (-not (Test-Path (Join-Path $Root 'project-structure.json'))) { throw 'Missing project-structure.json' }
Write-Host 'VERIFY OK' -ForegroundColor Green
'''
(root/'scripts'/'verify.ps1').write_text(verify,encoding='utf-8')
(root/'verify.bat').write_text('@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\\verify.ps1"\r\n',encoding='ascii')

# Extend gitignore for historical local artifacts.
gitignore=(root/'.gitignore').read_text(encoding='utf-8')
for line in ['archive/','*.pre-*','*.bak']:
    if line not in gitignore.splitlines(): gitignore += ('\n' if gitignore and not gitignore.endswith('\n') else '')+line+'\n'
(root/'.gitignore').write_text(gitignore,encoding='utf-8')
print('docs_tests_written')
