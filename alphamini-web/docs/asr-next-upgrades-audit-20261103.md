# Đánh giá nâng cấp tiếp theo cho nhận diện giọng nói AlphaMini — 03/11/2026

## Kết luận điều hành

Sau nâng cấp 03/11/2026, backend `faster-whisper small/int8 CPU` + VAD Silero đã có chức năng xử lý clip và test mô phỏng. **Điểm nghẽn chính để nâng độ chính xác trong thực tế không phải thêm WhisperLiveKit ngay**, mà là kiểm tra nguồn PCM robot thật, tối ưu nhận diện câu ngắn/tiếng Anh/tiếng Việt, thu dữ liệu WER/CER và đóng gói portable. Chưa có benchmark micro thật hay dữ liệu chuẩn nên mọi tuyên bố phần trăm tăng chất lượng đều không có cơ sở.

## Phát hiện có bằng chứng từ mã nguồn

1. **Từ chối chữ đơn dài một ký tự:** `backend/multilingual_asr_service.py::_transcript_quality_reason` từ chối kết quả gồm duy nhất một ký tự Latin. Đây là lỗi trong bài luyện phát âm chữ cái A, I, B hoặc câu tiếng Anh "I". Nên dùng trạng thái/độ tin cậy âm thanh + bài học, không blanket reject.
2. **Từ chối lệnh ngắn bằng VAD:** `_speech_only_preprocess` mặc định `min_speech_duration_ms=180`, reject raw peak <0.0015 và RMS <0.0008, có thể bỏ sót "yes", "no", âm yếu; cần bộ test có giọng thật để chọn ngưỡng, không hạ ồ ạt gây kích hoạt giả.
3. **Đầu vào PCM 32 kHz đang giả định cố định:** `_transcribe_pcm` xử lý `SAMPLE_RATE=32000` và resample 32→16 kHz bằng trung bình cặp mẫu. Cần xác minh độc lập sample rate/channel, số byte/duration, tốc độ mẫu thực tế từ robot và aliasing; so sánh resample chất lượng cao (soxr/polyphase) qua A/B trên giọng thật trước khi đổi.
4. **Auto-language có thể nhầm câu rất ngắn:** `ASR_LANGUAGE=auto` ở service, trong khi giao diện trợ lý chưa có profile theo giờ học/robot. Nên cho phép language per request `en`/`vi`/`auto`, mặc định profile lớp học, không bắt tất cả máy tự chọn.
5. **Chưa có lexical hints thực dụng cho Whisper:** bridge truyền `initial_prompt:""` cho worker; worker fallback prompt nhưng `ASR_HOTWORDS_ENABLED=false`, `initial_prompt=None` trong `model.transcribe`. Tên DNTU, địa danh, sách giáo khoa chưa được bias có kiểm soát. Nên chọn hotwords theo ngữ cảnh từng bài/giáo viên, kiểm tra hallucination.
6. **Hai câu được ghép bằng logic bất định:** robot ghi `RobotAudioStartRecord` clip, upload sau khi xong, wait result. `time_limit_ms` đã cap 2500–8000 ms, default windows assistant 4 s; không có endpointing linh động theo VAD. Đôi lúc người dùng bắt đầu chậm hoặc nói chưa hết câu.
7. **Wake và command là hai engine độc lập:** wake word "hello mini" do robot SDK, command PC Whisper. Nâng Whisper không làm wake tốt hơn. Audio notification và robot TTS cần thử self-echo.
8. **Giới hạn lọc output:** `_pathological_repetition_reason` ngăn trên 45 token/cửa sổ, n-gram repetition mặc định đã không chặn ở decoder. Nên làm A/B trên luyện phát âm lặp và speech tự nhiên.
9. **Tốc độ:** backend chạy một Whisper model `num_workers=1`, `_transcribe_lock`, CPU threads=4; 8 queue jobs chỉ xếp hàng, không song song. Với nhiều robot hay CPU yếu, 55 s timeout dễ xảy ra. Cần đo p50/p95, admission control và adaptive model / beam.
10. **Khả năng phân phối:** `tools/portable/start-portable.ps1` cố định `ALPHA_MULTILINGUAL_ASR_ENABLED=false`. Bản portable 30/10 chưa chứa faster-whisper và trọng số mô hình; start source còn hard-coded D:\\KB\\tools\\alphamini-asr-venv. Không đáp ứng mục tiêu chuyển máy.
11. **Live transcript:** không tìm thấy PCM micro streaming qua AlphaMini SDK; WhisperLiveKit chỉ xử lý partial/final khi có stream. Ưu tiên giải quyết nguồn âm thật trước khi mua thêm tài nguyên/kéo repo.

## Đề xuất xếp hạng

| Ưu tiên | Hạng mục | Mức ảnh hưởng mong đợi | Nỗ lực / rủi ro | Phép thử khóa |
|---|---|---|---|---|
| P0 | Bộ dữ liệu giọng thật + WER/CER, câu ngắn Anh/Việt, lớp 1–5, môi trường ồn | Cực cao cho chất lượng đo lường | Trung bình | Bản baseline công khai rõ |
| P0 | Chẩn đoán PCM robot và mic level/sample-rate/clip completeness | Cao nếu upstream sai | Trung bình, không sửa firmware | Dữ liệu 32k mono, thời lượng, audio đúng |
| P0 | Sửa từ chối 1 ký tự theo context bài học; thử ngưỡng VAD cho câu ngắn | Cao cho học sinh | Thấp–trung bình; false positive | "A", "I", "yes", "no", "hello" |
| P1 | Ngôn ngữ theo phiên/robot/giờ học en/vi/auto | Cao với câu rất ngắn | Thấp | Tỷ lệ nhận diện en/vi qua WER |
| P1 | Endpointing: tự dừng khi hết câu, gia hạn khi đang nói, ít cắt cuối | Cao cho hội thoại | Trung bình–cao | Không chặn cắt cuối câu, p95 latency |
| P1 | Hotwords có ngữ cảnh bài học DNTU/tên riêng + thử A/B | Trung bình–cao | Trung bình: hallucination | Đo lợi hại trên mẫu ồn/từ ngoài danh sách |
| P1 | ASR portable offline và auto-profile CPU/Memory; health/fallback | Cực cao cho chuyển máy | Cao | Máy sạch Win10/11 x64 không Python/GPU/internet |
| P2 | Benchmark resampler / echo cancellation / noise suppression | Tùy điều kiện âm | Trung bình | Không làm mất phụ âm hoặc tiếng nhỏ |
| P2 | Benchmark model `base.en`, `small.en`, `small`, turbo CPU ở máy đủ mạnh | Trung bình–cao, không chắc | Trung bình–cao (CPU/RAM) | WER/CER và p50/p95 trên cùng sample |
| P3 | WhisperLiveKit + PCM stream thật + partial/final WebSocket | Cao về UX, không đảm bảo WER | Cao do SDK hardware gap | Partial trước khi nói xong và không treo |
| P3 | Wake-word custom / far-field beamforming | Có thể cao nhưng phụ thuộc firmware/hardware | Rất cao | Đo false wake, missed wake trên robot thật |

## Nguyên tắc phát triển

- Không chọn model lớn chỉ vì tên model; baseline `small/int8 CPU` và chọn config theo dữ liệu và cấu hình máy.
- Không nhầm chất lượng phát hiện speech, độ đúng văn bản, tốc độ ASR và độ nhạy wake.
- Không thay micro PC cho micro robot khi công bố tính năng AlphaMini.
- Không cài APK hay can thiệp firmware nếu chưa có chứng cứ không thể dùng đường SDK không xâm lấn.
- Không khẳng định độ chính xác đã tăng nếu chỉ chạy mock unit tests.
- Giữ chế độ offline clip ASR stable làm fallback, kể cả khi triển khai streaming.

## Gợi ý KPI thí nghiệm (đặt mục tiêu, chưa đo)

- Số liệu: WER (English), CER + WER theo tokenizer tiếng Việt, utterance accuracy cho câu ngắn, false accept VAD và false reject VAD.
- Ít nhất 100 câu có transcript chuẩn, thu nhiều học sinh/người lớn, êm và ồn, không lưu audio khi chưa được đồng ý.
- Đánh giá từng phiên `en` vs `auto`, `vi` vs `auto`, và bật/tắt hotwords; đo tốc độ hoàn thành lệnh, p50/p95 và memory.
- Tự động lưu kết quả test máy sạch, CPU, RAM, model, file checksum, VAD/rejected_reason nhưng hạn chế lưu transcript cá nhân.

## Tình trạng

**Chỉ nghiên cứu/audit, chưa chỉnh mã trong lượt này.** Nâng cấp thực thi gần nhất 03/11 đã vượt 7/7 ASR smoke + 6/6 cấu trúc; chưa có đo live robot. Web và ASR không cần khởi động để audit.

## Tham khảo công nghệ

- https://github.com/SYSTRAN/faster-whisper
- https://github.com/openai/whisper/blob/main/README.md
- https://github.com/huggingface/distil-whisper (Distil-Whisper chỉ hỗ trợ tiếng Anh)
- https://github.com/QuentinFuxa/WhisperLiveKit/blob/main/docs/troubleshooting.md
