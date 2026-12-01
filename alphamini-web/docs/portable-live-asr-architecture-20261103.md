# AlphaMini Live ASR — yêu cầu kiến trúc chạy ổn định khi chuyển máy (03-11-2026)

## Mục tiêu
Phân phối AlphaMini Studio cho nhiều PC Windows x64, không phụ thuộc đường dẫn máy phát triển, không phải cài Python/ASR thủ công, khởi động minh bạch, không hỏng robot SDK khi AI/Whisper không đáp ứng. Không bảo đảm mọi hệ điều hành/CPU; tương thích phải test theo ma trận.

## Phát hiện thực tế từ workspace
- `scripts/start.ps1` hard-code `D:\KB\tools\alphamini-asr-venv\Scripts\python.exe` và `D:\KB\tools\gemini-web2api`, tạo venv bằng Python nếu thiếu. Đường dẫn này không portable.
- `tools/portable/start-portable.ps1` có interpreter/vendored dependencies đi theo `$Root`, **nhưng cố định `ALPHA_MULTILINGUAL_ASR_ENABLED=false`**; nếu chuyển zip 30/10 sang PC khác không có enhanced Whisper ASR.
- `releases/AlphaMini-Studio` không có `faster_whisper` hoặc Whisper model bundled; `requirements.txt` của root chỉ có `alphamini==1.2.0`, `bleak>=0.22,<2`.
- `backend/multilingual_asr_service.py` chạy CPU/int8 `small`, VAD Silero; mặc định 32 kHz nguồn PCM robot, encode/resample 16 kHz, truyền theo file hoàn thành.
- SDK Python AlphaMini hiện chưa xác minh audio chunks streaming trực tiếp. Kết quả text SDK event không phải partial transcript.

## Quyết định khuyến nghị (chưa thực hiện)
1. **Windows x64 portable là target phase 1**; Windows 10/11 64-bit theo ma trận QA, khả năng Bluetooth/WiFi/SDK và WebView/antivirus kiểm tra độc lập. Linux/macOS nếu muốn phải build/QA riêng (BLE, WinRT, vendor native).
2. **Một bản portable có cấu trúc cố định:** `app/`, `runtime/python/`, `runtime/asr/`, `models/`, `config/`, `logs/`, `data/`, `START.bat`, `CHECK.bat`, `STOP.bat`. Không path `D:\KB`, `C:\Python314`, venv ngoài bundle, Python từ PATH hoặc pip install lúc chạy.
3. **Bundle dependency chính xác** (faster-whisper, CTranslate2 CPU, numpy, Silero/ONNXruntime nếu dùng, tokenizer, SDK, WinRT) theo Windows x64; version pin + SHA256 manifest, code-sign optional; chỉ CPU baseline trước, GPU optional plugin riêng.
4. **Adaptive quality config:** chọn profile Lite: native SDK recognition / tiny hoặc base CPU for 4–8 GB; Standard: base/small int8 for >=8GB; Pro: small/medium GPU *chỉ khi backend GPU phù hợp*, không buộc CUDA/cuDNN. Không tự đánh giá chỉ bằng RAM; đo thời gian thực & CPU instruction compatibility. Auto-throttle partial decode dưới tải.
5. **Fallback ladder:** streaming backend only when (a) robot PCM live available, (b) sidecar healthy, (c) CPU benchmark satisfies thresholds; nếu không, clip Whisper (ASR service hiện có); nếu local ASR unavailable, event/on-robot ASR, hiển thị cảnh báo 'ASR chuẩn bị/đang dùng dự phòng' — không giả vờ text live.
6. **AudioSource abstraction:** `RobotPcmStream` (chưa chứng minh), `RobotRecordedClip` (hiện có), `RobotSdkTextEvent` (hiện có). Tuyệt đối không substitue mic máy tính cho mic robot trong chế độ robot.
7. **Engine abstraction:** `WhisperLiveKit` (ưu tiên feature-rich, opt-in sau benchmark), `WhisperLive` hoặc `faster-whisper service` local baseline, `RobotSdkASR` fallback. Không load nhiều Whisper engines đồng thời trên 4-core CPU.
8. **Service supervisor:** `/health`, readiness và model checksum, start/stop timeout, restart bounded/backoff, log rotation, graceful Stop, no orphan processes, liveness port, snapshot/rollback; không đóng web khi ASR không sẵn sàng.
9. **Khởi động offline:** bundled model + runtime, không tải pretrained weights/ffmpeg/Python từ internet lúc start, không yêu cầu admin; phát hiện firewall/BLE/WiFi rõ ràng, cho phép một số AI APIs tùy chọn cần Internet.
10. **Test gates:** ZIP giải nén đường dẫn Unicode/khoảng trắng và thư mục bất kỳ; máy sạch không Python, không GPU, không internet; PC 4GB/8GB/16GB, CPU không AVX2, Windows 10/11; lỗi model, thiếu USB BLE, rớt WiFi, cắm/rút robot, TTS/camera đồng thời; WER/CER English/Vietnamese, p50/p95 first partial/final, CPU/RAM, 2h soak; 0 audio/session/thread leak.

## Thứ tự triển khai
A. Sửa portable packaging + local ASR bằng runtime/model bundled và preflight, làm được trên nhiều PC trước.
B. Thêm adaptive model/backend selection + fallback + diagnostics; unit/integration/clean-PC acceptance tests.
C. Xác minh stream micro AlphaMini; chỉ sau đó optional WhisperLiveKit streaming; nếu stream không khả thi, dùng clip final stable.
D. Benchmark tối thiểu trên 2 loại PC và robot thật rồi phát hành zip mới. Dừng lại nếu lỗi thật khiến robot không kết nối được.

## Chưa hoàn thành
Đây là yêu cầu thiết kế và đánh giá code hiện tại. Chưa sửa/đóng gói portable ASR, chưa xác minh live robot streaming, chưa bench hệ máy khác; release hiện có chỉ native ASR.
