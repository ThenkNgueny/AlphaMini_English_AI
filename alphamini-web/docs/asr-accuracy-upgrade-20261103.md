# Nâng cấp chất lượng nhận diện AlphaMini — 03/11/2026

## Phạm vi

Đã chỉnh trực tiếp mã nguồn `backend/multilingual_asr_service.py` và bổ sung kiểm thử hợp đồng tại `tests/smoke/test_multilingual_asr.py`. **Không cài thêm APK, root, sửa firmware, tự kết nối robot hay tự khởi động web**. Chuỗi wake word `hello mini` trên robot giữ nguyên.

## Các vấn đề phát hiện và thay đổi

1. **Dịch sai ngôn ngữ trong hậu xử lý:** Trước đây hệ thống luôn biến `Dong Nai Technology University` thành tên trường tiếng Việt, dù học sinh nói tiếng Anh. Mã mới dựa vào mã ngôn ngữ Whisper trả về: tên tiếng Anh vẫn là `Dong Nai Technology University`, cách viết tiếng Việt không dấu có thể chuẩn hóa thành `Đại học Công nghệ Đồng Nai`. Giữ nguyên ngữ nghĩa, không dịch câu tiếng Anh.
2. **Làm biến dạng nhịp nói:** Silero VAD đã nhận các khoảng có giọng nói, nhưng phần trước ghép chúng lại và thay mọi khoảng ngừng bằng 80 ms. Mặc định mới chỉ cắt khoảng trống **đầu/cuối** và giữ nguyên tạm dừng **giữa các từ/câu**, giúp ngữ cảnh tự nhiên hơn; giữ tùy chọn phục hồi hành vi cũ.
3. **Tiếng nhỏ/phụ âm cuối:** Trước đây noise gate nhân giảm âm lượng ở từng frame bất kể môi trường. Mặc định mới **tắt frame-wise noise gate**, vẫn giữ khử DC, high-pass 75 Hz, kiểm tra mức tín hiệu và Silero VAD. Có thể bật trở lại tại phòng có ồn nền ổn định.
4. **Lặp lại khi luyện phát âm:** Cấu hình cũ `no_repeat_ngram_size=3` và `repetition_penalty=1.12` có thể cấm những cụm từ được học sinh thực sự lặp lại. Mặc định mới cho phép n-gram lặp, giảm penalty xuống 1.04, vẫn giữ bộ lọc **lặp bệnh lý** sau suy luận.
5. **Câu nói dài và nhiều token tiếng Việt:** Tăng giới hạn từ 64 lên 128 token/đoạn, có thể cấu hình tùy máy.
6. **Health endpoint:** `/health` công bố `noise_gate_enabled`, `pauses_preserved`, `repetition_penalty`, `no_repeat_ngram_size`, `max_new_tokens` để kiểm tra runtime.
7. **Giữ phương án fallback:** `small/int8/CPU`, beam 3, VAD Silero đơn lượt, upload HTTP 202 + worker timeout 55 s vẫn giữ; `base` fallback khi không tải được small. Không tự bật hotwords (mặc định false) do có nguy cơ hallucination trong nền ồn.

## Biến môi trường / rollback không phải sửa mã

- `ALPHA_ASR_LANGUAGE=auto` (mặc định); **en** cho buổi học hoàn toàn tiếng Anh, **vi** cho giờ học hoàn toàn tiếng Việt, tránh lỗi xác định ngôn ngữ với câu ngắn.
- `ALPHA_ASR_NOISE_GATE_ENABLED=false` (mặc định); `true` nếu thử nghiệm nền ồn cho kết quả tốt hơn.
- `ALPHA_ASR_PRESERVE_PAUSES=true` (mặc định); `false` phục hồi ghép các speech chunk theo cơ chế trước.
- `ALPHA_ASR_REPEAT_PENALTY=1.04` (mặc định); `1.12` phục hồi.
- `ALPHA_ASR_NO_REPEAT_NGRAM=0` (mặc định); `3` phục hồi.
- `ALPHA_ASR_MAX_NEW_TOKENS=128` (mặc định); `64` phục hồi.
- `ALPHA_ASR_MODEL=small` mặc định; `base` cho máy yếu (độ chính xác cần đo riêng).
- `ALPHA_ASR_HOTWORDS_ENABLED=false`; chỉ thử bật với bộ từ khóa tên riêng nếu có phép đo WER/CER thật.

Chỉnh biến trước khi bắt đầu ASR process. Nếu process cũ còn chạy, cần khởi động lại dịch vụ ASR mới nhận cấu hình. Không tự động khởi động dịch vụ trong bước nâng cấp này.

## Kiểm thử đã thực hiện

- `python -m py_compile` cho service và smoke test: thành công.
- `tests/smoke/test_multilingual_asr.py`: **7/7 pass**, gồm HTTP 202 không chờ decode, trả transcript, lỗi decoder, từ chối yên lặng, tên riêng đúng ngôn ngữ, giữ khoảng nghỉ, tắt noise gate, cấu hình health.
- `tests/smoke/test_project_structure.py`: **6/6 pass**.
- Đầu vào PCM giả lập/mô hình Whisper mock; không tính được mức tăng WER/CER thật, không phải end-to-end trên micro robot.

## Kế hoạch xác minh chất lượng bằng micro thật

Thu ít nhất 20–30 cặp âm thanh và câu chuẩn cho hai ngôn ngữ (có trẻ em, người lớn, câu ngắn, hội thoại, tên riêng DNTU, môi trường yên tĩnh/ồn). Đo WER/CER trước/sau và tỉ lệ câu hợp lệ bị VAD từ chối, thời gian xử lý p50/p95, CPU/RAM. Không lưu lại bản ghi giọng nói không được cho phép. Chạy thử 3 mức cấu hình máy Windows: thấp, trung bình, cao.

## Portability và giới hạn

Bản `releases/AlphaMini-Studio-Windows-x64-20261030.zip` hiện **không có thư viện faster-whisper và trọng số mô hình**, và `start-portable.ps1` cố định tắt enhanced ASR. Những thay đổi ở source **không tự xuất hiện trong bản ZIP này**. Trước khi phân phối cần đóng gói runtime/model CPU cho Windows x64 và thử trên máy sạch/offline. Nếu Whisper không sẵn sàng, robot dùng SDK ASR dự phòng; không quảng cáo Live Transcript khi chưa có luồng audio PCM liên tục.

Đối chiếu API giải mã: https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/transcribe.py
