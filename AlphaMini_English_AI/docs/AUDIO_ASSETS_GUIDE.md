# Hướng dẫn Quản lý & Bàn giao Tài nguyên Âm thanh (Audio Assets)

Tài liệu này quy định chuẩn lưu trữ và đồng bộ âm thanh của **`AlphaMini_English_AI`** để repository GitHub luôn nhẹ, sạch và vẫn tái lập đầy đủ khi chuyển sang máy khác.

## 1. Thành phần nào đẩy lên GitHub vs. lưu ngoài Git?

| Thành phần | Vị trí | Dung lượng / Số lượng | Lưu trên GitHub? |
| :--- | :--- | :--- | :--- |
| Lời thoại bài nghe (`.txt`) | `audio/gs-01..gs-12/` và `src/audio_transcripts/gs-01..gs-12/` | 1.419 file `.txt` (đủ 12 lớp) | **Có** (đã push) |
| Manifest nguồn & SHA-256 lời thoại | `src/audio_transcripts/provenance.json` | Text JSON | **Có** (đã push) |
| Manifest bản thu MP3 đã kiểm chứng | `src/audio_transcripts/verified_recordings.json` | ~672 KB (chỉ metadata + SHA-256) | **Có** (bản chuẩn) |
| File ghi âm MP3/WAV thực tế | `.runtime/audio_candidates/` | **1.078 MP3 (1,27 GB)** + 148 WAV | **Không** (bị chặn bởi `.gitignore` `.runtime/`) |

**Lý do không push 1,27 GB MP3 thẳng vào Git:**
- GitHub giới hạn 100 MB/file và khuyến nghị giữ repo < 1 GB để clone/push ổn định.
- Tách binary âm thanh sách giáo khoa khỏi lịch sử Git giúp tránh phình dung lượng và giảm rủi ro bản quyền nếu repo chuyển sang public.

## 2. Liên kết tải gói âm thanh (Google Drive)

Toàn bộ file âm thanh thực tế (`drive-source`, `gs-07`, `gs-11` và manifest `verified_recordings.json`) được lưu trữ ngoài Git tại thư mục Google Drive của dự án:

- **Thư mục Google Drive (`audio mini`):** https://drive.google.com/drive/folders/1tUKxh1n5127XqDXCZpzcIOqgjQU2BJDP?usp=sharing
- **Tên file nén:** `alphamini-audio-candidates-backup.zip`
- **Dung lượng & nội dung đã đóng gói:** **~2,04 GB** (`2.185.739.530 bytes`), gồm **1.284 mục** (`1.078` `.mp3`, `148` `.wav`, `44` `.json` trong đó có `verified_recordings.json`, cùng các script nguồn liên quan).
- **Trạng thái kiểm chứng file nén cục bộ:** Hoàn tất & toàn vẹn (`ZIP_STORED`, `BAD_FILE: None`). *(Chủ sở hữu thư mục Drive tải file `D:\alphamini-audio-candidates-backup.zip` lên link trên để chia sẻ cho nhóm).*

## 3. Cách đóng gói & lưu trữ MP3 chuẩn

Trên máy gốc (`AlphaMini_English_AI/AlphaMini_English_AI/`), nén các thư mục MP3 thực tế thành file lưu trữ rồi tải lên **Google Drive** ở mục 2 hoặc **GitHub Releases** (nếu repo private):

```powershell
# Đóng gói riêng các bản thu MP3 (drive-source, gs-07, gs-11) kèm manifest
Compress-Archive `
  -Path ".runtime\audio_candidates\drive-source", `
        ".runtime\audio_candidates\gs-07", `
        ".runtime\audio_candidates\gs-11", `
        ".runtime\audio_candidates\verified_recordings.json" `
  -DestinationPath "D:\alphamini-audio-candidates-backup.zip"
```

> Lưu ý: Tải file `alphamini-audio-candidates-backup.zip` lên **Google Drive** hoặc mục **Releases** trên GitHub (không copy vào nhánh Git).

## 4. Cách khôi phục trên máy mới

1. Clone repo `AlphaMini_English_AI` bình thường.
2. Tải gói `alphamini-audio-candidates-backup.zip` từ [thư mục Google Drive `audio mini`](https://drive.google.com/drive/folders/1tUKxh1n5127XqDXCZpzcIOqgjQU2BJDP?usp=sharing) về và giải nén vào đúng thư mục:
   ```text
   AlphaMini_English_AI/AlphaMini_English_AI/.runtime/audio_candidates/
   ```
3. Đảm bảo có file `.runtime/audio_candidates/verified_recordings.json` (có thể copy từ `src/audio_transcripts/verified_recordings.json` nếu chưa giải nén kèm).
4. `src/audio_transcripts/recording_catalog.py` sẽ tự đọc manifest, kiểm tra SHA-256 từng file MP3 và bật nút phát trên `/robot/listening` cũng như MCP.

## 5. Khi không có MP3 cục bộ

Hệ thống vẫn hoạt động đầy đủ: hiển thị lời thoại gốc của 1.419 bài nghe (`.txt`) và đọc lời thoại bằng giọng máy (TTS) trên trình duyệt hoặc robot Alpha Mini.
