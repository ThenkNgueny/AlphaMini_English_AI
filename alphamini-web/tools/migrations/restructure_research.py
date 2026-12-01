from pathlib import Path
import shutil
root=Path(r'D:\KB\english-robot-rag')
r=root/'alphamini-research'
(r/'docs').mkdir(exist_ok=True)
(r/'artifacts').mkdir(exist_ok=True)
for name in ['alpha-mini-connection-master.md','ALPHAMINI_BLE_WIFI_RESEARCH_CHECKLIST.md','NGHIEN_CUU_KET_NOI_LAN_VA_DONG_BO_MULTI_ROBOT.md']:
    p=r/name
    if p.exists(): shutil.move(str(p),str(r/'docs'/name))
for name in ['mini.zip','pccodemao_classes_robot.dex']:
    p=r/name
    if p.exists(): shutil.move(str(p),str(r/'artifacts'/name))

research='''# AlphaMini Research

Khu vực reverse engineering và nghiên cứu kỹ thuật cho Alpha Mini. Không chứa source production của web.

## Cấu trúc

```text
alphamini-research/
├─ apk/          # APK đầu vào
├─ decoded/      # Kết quả decompile/JADX
├─ projects/     # Project Ghidra
├─ artifacts/    # ZIP/DEX/binary mẫu dùng cho nghiên cứu
├─ docs/         # Ghi chép và báo cáo nghiên cứu
├─ tests/        # Thử nghiệm nghiên cứu
├─ runtime/      # Output tạm của quá trình reverse/probe
├─ tools/        # JADX/Ghidra và công cụ hỗ trợ
├─ decode-apk.bat
├─ open-jadx.bat
└─ open-ghidra.bat
```

## Phạm vi

- LAN/Wi-Fi/BLE và Wi-Fi provisioning.
- WebSocket/TCP 8800 và Alpha Mini SDK.
- Reverse APK, DEX, JNI/native `.so`.
- VideoLive / MasterSkill / camera transport.
- Phân tích protocol và multi-robot behavior.

## Quy tắc

- Production code chỉ nằm trong `../alphamini-web/`.
- Decompile, binary và project reverse không được copy vào `alphamini-web/`.
- Tài liệu nghiên cứu đặt trong `docs/`; binary mẫu đặt trong `artifacts/`.
- Kết quả sinh tự động đặt trong `decoded/`, `runtime/` hoặc project tool tương ứng.
'''
(r/'README.md').write_text(research,encoding='utf-8')

project='''# AlphaMini Project

Workspace này được chia thành hai miền độc lập:

```text
english-robot-rag/
├─ alphamini-web/       # Ứng dụng production: web/API/SDK workers
└─ alphamini-research/  # Reverse engineering, APK, DEX, tài liệu nghiên cứu
```

## `alphamini-web`

Đây là phần chạy thực tế. Mọi thay đổi production phải qua `alphamini-web\\verify.bat` trước khi restart.

## `alphamini-research`

Đây là khu vực phân tích APK/firmware/protocol. Kết quả ở đây chỉ được đưa sang web sau khi đã được chuyển thành implementation rõ ràng, không import trực tiếp source decompile vào runtime.

## Nguyên tắc chung

- Không trộn file backup/probe vào source active.
- Kết nối robot ở production là **manual-only**.
- Camera R&D nằm trong research/tools cho đến khi có pipeline frame thật đã được xác minh.
'''
(root/'README.md').write_text(project,encoding='utf-8')
print('research_restructured')
