# AlphaMini Smart Speech Recognition — triển khai 03/11/2026

## Tổng quan
Đã nâng cấp trực tiếp AlphaMini Studio để nâng hiệu quả nhận diện tiếng Anh/tiếng Việt trong giờ học và chuẩn bị phiên bản Windows Portable offline. Không sửa firmware, không cài APK lên robot, không chuyển micro của PC thành nguồn micro robot.

## Các thay đổi đã triển khai

### 1. Các chế độ nhận diện theo buổi học
Trang **Trợ lý AI** có 3 cấu hình mới tại khu vực Cấu hình AI:
- **Ngôn ngữ nhận diện:** Auto (Việt/Anh), English, Tiếng Việt.
- **Chế độ:** Hội thoại, Luyện bảng chữ cái, Luyện từ vựng.
- **Từ gợi ý theo bài học** (tối đa 240 ký tự), chỉ kích hoạt trong chế độ bảng chữ cái hoặc từ vựng; không tự chèn chữ vào transcript.

Cấu hình được lưu qua endpoint hiện có `/api/assistant/config` và chuyển đúng theo đường `bridge.py → windows_alpha_worker.py → /prepare → faster-whisper`. Đây là **ngôn ngữ của PC ASR**, không phải thay đổi firmware robot.

### 2. Nhận diện chữ cái và câu ngắn
- Chế độ **Luyện bảng chữ cái** được phép trả kết quả một ký tự như A / I / B / 1 sau khi âm thanh vượt qua VAD; trong hội thoại bình thường vẫn từ chối kết quả một ký tự để hạn chế kích hoạt từ tiếng ồn.
- Với chế độ Alphabet, thời lượng giọng nói tối thiểu trong bộ lọc VAD giảm có kiểm soát từ 180ms về 85ms và ngưỡng tỷ lệ lời nói được nới. Cần đo false-positive thực tế với micro robot trước khi kết luận hiệu quả.
- Các cải tiến trước đây vẫn duy trì: giữ nguyên ngôn ngữ tên riêng, khoảng nghỉ giữa câu, bảo tồn phụ âm yếu, chống lặp bệnh lý nhưng không cấm học sinh lặp từ.

### 3. Khắc phục ghi âm có thể bị ngắt quá sớm
Trong `record_robot_audio_probe`, SDK có thể trả về xác nhận START trước khi hoàn thành thu âm, trong khi mã nguồn cũ lập tức gửi STOP. Mã mới chờ **phần thời gian còn lại của cửa sổ ghi âm** trước khi STOP; nếu SDK đã chờ đủ thì không chờ thêm. Mã cũng bỏ giới hạn 8 giây ở worker; tối đa 15 giây phù hợp cửa sổ chọn 5/8/12/15 trên UI.

Các đường này đã kiểm thử bằng mô phỏng SDK: ACK ngay và ACK sau đủ 5 giây. **Chưa đo bằng phần cứng robot thực tế**, nên chưa xác nhận thời điểm API trả kết quả trên mọi firmware.

### 4. Đánh giá độ chính xác
Công cụ `tools/asr_evaluate.py` tính WER, CER, sentence accuracy, empty prediction rate từ dữ liệu JSONL có transcript chuẩn và transcript Whisper cùng đoạn âm thanh. Cú pháp:
```
python tools/asr_evaluate.py path/to/transcripts.jsonl --output path/to/wer-results.json
```
Mỗi dòng đầu vào: `{"reference":"What color is it?", "prediction":"What colour is it?", "language":"en"}`. Không upload audio/transcript. Các số liệu mock test **không được tính là độ chính xác trên người nói thật**.

### 5. Đóng gói Windows Portable OFFLINE
Mã build `tools/build_portable_release.py` đã cập nhật để:
- Bao gồm embedded Python 3.14 x64, AlphaMini SDK, BLE/WinRT, các thư viện CPU Faster-Whisper/CTranslate2/ONNX Runtime/NumPy, và trọng số **Whisper small + base** đi kèm. Không yêu cầu Python, pip, GPU, hay tải model khi mở trên PC mới.
- Bản Portable tự chọn **base** khi RAM < 8GB, **small** khi >= 8GB (tùy chọn sơ bộ, cần benchmark CPU; không bảo đảm mọi CPU x64 đều chạy được).
- ASR phụ trợ khởi động riêng port 8798, chỉ bật trong worker khi có model và dịch vụ thành công, nếu không sẽ chuyển về nhận diện SDK robot. Nút CHECK báo trạng thái Whisper.
- Gói mới giữ nguyên cơ chế kết nối robot thủ công, không mang theo API key/PIN/cookie/log/robot history, manifest SHA256 và có hướng dẫn firewall riêng trên LAN.

Đường dẫn bản phát hành mới trên PC Windows:
`D:\KB\english-robot-rag\alphamini-web\releases\AlphaMini-Studio-Windows-x64-20261103.zip`

Kích thước: **706,225,370 bytes** (~673.51 MiB). SHA256:
`9eb6811c46791d50989f438824918eb16b8337987f9cb9b8c3d8dfba8423cc0a`

Tệp `AlphaMini-Studio-Windows-x64-20261103.sha256` đi kèm.

## Xác minh kỹ thuật

- `python -m py_compile`: thành công cho bridge, worker, ASR, bộ kiểm thử, build và evaluator.
- `tests/smoke/test_multilingual_asr.py`: **11/11** pass (ASR mocked, HTTP contract, VAD, ngôn ngữ per request, hotwords, alphabet).
- `tests/smoke/test_smart_asr_config.py`: **6/6** pass (SDK START/STOP clock mocks, UI config, Node inline JS syntax, WER evaluator, 15s cap).
- `tests/smoke/test_project_structure.py`: **6/6** pass.
- Embedded **portable** Python và NumPy/CTranslate2 đã thực sự load cả **Whisper base và small CPU/int8** hoàn toàn offline và load Silero VAD.
- ZIP đã được build thành công và **khởi động thật** trên máy Windows nguồn, bao gồm Web 8765, BLE 8766, SDK 8770, Whisper 8798. `check-portable.ps1` trả `Web HTTP 200` và `Whisper ASR ready ... small/int8`. Sau kiểm thử, **đã dừng 7 tiến trình** của bản portable và xác minh các port đều OFF.
- Chưa thực hiện bài test WER/CER từ giọng học sinh/người lớn; chưa xác minh recording thật của robot; chưa test trên Windows 10/11 máy khác có CPU cũ, GPU/driver khác.

## Giới hạn và những việc còn lại

1. **Không phải text streaming như Zalo:** robot hiện thu ra file PCM hoàn tất rồi chuyển sang PC. Để partial word-by-word cần xác minh cách lấy PCM micro đang thu liên tục; WhisperLiveKit chưa tích hợp vào bản này.
2. **Tương thích phần cứng**: bản phát hành nhắm Windows 10/11 **x64**; chưa chứng minh chạy trên tất cả phiên bản Windows/CPU, không hỗ trợ macOS/Linux trong bản này.
3. **ASR tiếng Việt/Anh thực tế**: cần robot thật + tập dữ liệu chuẩn, đo WER/CER/false reject VAD trước/sau. Chọn English trong lớp tiếng Anh nếu câu ngắn, nhưng nếu nói đan xen Việt-Anh nên chọn Auto.
4. **Kết nối**: robot và PC phải chung LAN/Wi-Fi, có quyền truy cập TCP 8798 trên Private Network, robot phải được kết nối thủ công; AI trả lời qua provider bên ngoài cần API key riêng.
5. **Chế độ Vocabulary**: hướng dẫn hotwords có thể thiên lệch nhận dạng, không bảo đảm chính xác hơn trên mọi lớp; bật/tắt A/B với dữ liệu thật.

## Lưu ý
Đừng nhầm smoke test thành độ chính xác giọng nói thực tế. Cấu hình portable mới được chứng minh hoạt động trên máy phát triển, không được coi là chứng nhận mọi máy Windows.
