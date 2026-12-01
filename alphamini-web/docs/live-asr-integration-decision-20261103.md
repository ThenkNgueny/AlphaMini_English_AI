# Quyết định kiến trúc đề xuất — AlphaMini Live ASR (03/11/2026)

## Câu hỏi
Chọn repo tích hợp để AlphaMini Studio nhận diện tiếng Việt/tiếng Anh tốt hơn và hiển thị phụ đề tạm thời (partial) khi chính micro robot đang thu âm, như tính năng speech-to-text của Zalo.

## Thực trạng đã xác minh trong workspace
- `backend/multilingual_asr_service.py`: Whisper `small`, `int8`, CPU, 4 luồng, beam 3, tiếng Việt/Anh/auto, VAD Silero; endpoint `/ingest` nhận **clip ghi xong** và trả 202, job xử lý hậu kỳ.
- `backend/workers/windows_alpha_worker.py`: robot SDK ghi PCM ~32 kHz ra file, robot upload file sau đoạn thu; không có giao thức raw PCM live được xác minh.
- `frontend/assistant.html`: hiển thị `last_user_text` khi đã nhận diện, chưa có partial/final streaming.
- Máy Windows i5-1035G1, RAM16GB, CPU không có NVIDIA GPU được xác nhận.
- SDK AlphaMini có `ObserveSpeechRecognise` phát **text sau ASR** chứ không chứng minh phát raw PCM stream hay interim result.
- **Rào cản cốt lõi là nguồn audio robot live.** Không repo xử lý ASR bên PC nào tự tạo được tính năng live từ tệp chưa thu xong.

## Bảng đánh giá repo

| Repo | Ưu điểm kỹ thuật xác minh | Hạn chế trên máy này | Vai trò đề xuất |
| --- | --- | --- | --- |
| [QuentinFuxa/WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit) (Apache-2.0) | Native WebSocket `/asr`, PCM s16le `--pcm-input`, partial/final via incremental transcript/diff, VAD/VAC, faster-whisper backend, context terminology, language per session, UI tham khảo, transcription/speaker/translation mở rộng, API token | Nhiều phụ thuộc/tính năng, inference Whisper re-encode ngữ cảnh có thể khiến i5 CPU chậm; cần bench, chọn minimal CPU faster-whisper. | **Đích sản phẩm cao cấp, ưu tiên thử nghiệm sau khi có robot PCM stream** |
| [collabora/WhisperLive](https://github.com/collabora/WhisperLive) (MIT) | `StreamingTranscriptionClient` hỗ trợ `on_partial_transcript`/`on_committed_transcript`, raw PCM 16-bit, faster-whisper CPU, `--omp_num_threads`, OpenVINO Intel, hotwords, time stamps; tích hợp thẳng với custom audio source | Cần tự xây UI/bridge session, vẫn không lấy được PCM robot. Nặng nếu Whisper small decode lặp nhiều lần. | **POC streaming đơn giản nhất & phương án fallback khi WhisperLiveKit quá nặng** |
| [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) | True streaming ASR/online model, onnxruntime Windows CPU, WebSocket, VAD; có *offline* Zipformer Vietnamese | Cần chọn **đúng model cho ngôn ngữ**: Vietnamese model nổi bật trong tài liệu 2026 thuộc nhóm offline, không được đánh đồng online; nhiều model online là English/Chinese | **Nhánh thử nghiệm phụ nếu CPU cần tốc độ, mô hình EN streaming; VI final hybrid** |
| [ufal/SimulStreaming](https://github.com/ufal/SimulStreaming) | Chính sách streaming tiên tiến | Repo khuyến nghị GPU >=10GB, CPU không đủ real-time tốt | **Không chọn cho CPU hiện tại** |
| [marklogg/mini_demo](https://github.com/marklogg/mini_demo) + [williamtiu/Alpha-Mini-UBTECH-demo](https://github.com/williamtiu/Alpha-Mini-UBTECH-demo) | SDK event `ObserveSpeechRecognise`, asyncio callback | Chỉ trả sự kiện text, không audio live | **Nguồn tham khảo SDK/fallback text event, không dùng làm động cơ streaming chính** |
| [Apethor/android-micmini](https://github.com/Apethor/android-micmini) | Android AudioRecord -> PCM qua TCP | Chưa chứng minh chạy trên AlphaMini, va chạm mic/âm báo/TTS; mặc định thiếu xác thực đường truyền | **Chỉ nghiên cứu sau cùng; không flash/root/cài app khi chưa đánh giá rollback** |

## Quyết định đề xuất
**Chọn WhisperLiveKit dùng backend faster-whisper, model nhỏ theo khả năng CPU, tích hợp như sidecar qua adapter, không thay thế service đang chạy ngay.** Đây là lựa chọn hoàn thiện hơn về feature và UI transcript. Giữ `collabora/WhisperLive` làm POC kiểm soát hiệu năng/fallback, và tiếp tục giữ `multilingual_asr_service.py` để nhận diện file clip khi thiếu luồng live. Không cài 2 engine inference cùng một lúc mặc định trên CPU i5.

### Lộ trình theo cổng kiểm thử
1. **Gate A — micro thật:** lấy PCM đang phát sinh từ robot (độc lập mic PC), kiểm tra SDK/tail file/channels không can thiệp firmware. Trước khi có dữ liệu thì không hứa Zalo-like realtime.
2. **Gate B — thử nguồn âm giả lập từ file:** sidecar WLK/WhisperLive trên Windows tự kiểm thử PCM mono 16 kHz; đo throughput và độ trễ partial/final với i5. Tránh thay trực tiếp endpoint cũ.
3. **Gate C — streaming robot:** adapter robot 32 kHz -> 16 kHz; PCM chunks/sequence/timestamps, ring buffer và reconnect; 1 active mic session/robot; route session -> WLK WebSocket. Nếu chỉ SDK-event text thì giao diện phân biệt "cập nhật sau câu" chứ không quảng bá partial.
4. **Gate D — UI:** hiển thị partial (mờ/đang chỉnh) và final (cố định), timestamps, ngôn ngữ, nhãn "Nguồn: Micro AlphaMini". Streaming UI nhận kết quả qua SSE/WebSocket. Chỉ transcript final mới đẩy sang AI/robot hành động.
5. **Gate E — phân tích chất lượng:** kiểm thử câu mẫu Anh/Việt/trộn, DNTU/tên riêng/từ vựng lớp học, đo WER/CER, time-to-first-partial, final latency, p95, CPU/RAM và trường hợp TTS self-echo. So với service small/int8 hiện tại.
6. **Gate F — release:** timeout, silence suppression, backpressure, auth token và chỉ LAN, Stop cleanup, fallback khi network rớt; đóng gói sidecar/model riêng tương thích bản Windows portable.

### Mục tiêu thử nghiệm, KHÔNG phải cam kết
- partial bắt đầu xuất hiện **trước khi người nói kết thúc câu**, nếu có PCM live; ngưỡng trải nghiệm ban đầu < 1.5 giây p50 và < 3 giây p95 từ tiếng nói hữu ích tới partial, cần đo thực tế theo CPU.
- final sau endpoint VAD: cố gắng < 2 giây p50, còn tùy mô hình, tốc độ, độ dài lời nói.
- WER/CER thấp hơn phiên bản gốc trên bộ câu do người dùng ghi âm; không giả định repo streaming tự tăng độ chính xác.
- Không chồng lời TTS, không đánh thức sai robot, không gây mất camera/kết nối.

## Mức độ quyết định
Đây là **khuyến nghị kỹ thuật chưa triển khai**. Chưa chứng minh robot hỗ trợ PCM live, chưa benchmark WhisperLiveKit trên i5, và chưa thử đo tiếng nói thực tế. Nếu Gate A thất bại không nên cài repo bất kỳ chỉ để hiển thị chữ trễ.

## Nguồn (đã kiểm tra ngày 03/11/2026)
- https://github.com/QuentinFuxa/WhisperLiveKit (WebSocket /asr, --pcm-input, --backend faster-whisper, --asr-coalesce-min-s, token)
- https://github.com/collabora/WhisperLive (StreamingTranscriptionClient raw PCM, partial/committed, OpenVINO)
- https://github.com/k2-fsa/sherpa-onnx
- https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/index.html (Zipformer Vietnamese là nhóm offline)
- https://github.com/ufal/SimulStreaming (CPU quá chậm cho real-time ở cấu hình lớn)
