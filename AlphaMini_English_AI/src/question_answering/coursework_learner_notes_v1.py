"""Compact student exercise presentation, independent of grade and Unit."""
import re

def pdf_location(row):
    pages={int(row["page"])}
    for b in [*row.get("instruction_blocks",[]),*row.get("content_blocks",[]),*row.get("exercise_continuation_blocks",[])]:
        m=re.search(r"-p(\d+)-b\d+$",str(b.get("block") or ""))
        if m:pages.add(int(m[1]))
    return "PDF trang "+", ".join(str(p) for p in sorted(pages))

# Only generated notices, never source exercise text or answer options.
_REDUNDANT=("Hai cột là danh sách độc lập","Hai cột là các lựa chọn độc lập",
 "Dấu ____ là vị trí trống nhận diện","Dấu · phân cách các ô chữ cùng hàng",
 "Các ô trống là vị trí chưa có chữ OCR","Nếu bài có tranh hoặc biểu tượng",
 "Không gán đáp án dựa vào vị trí","Câu chữ lấy từ SourceBlock",
 "Nội dung từ sách (OCR)","Một số đoạn được hiệu chỉnh","Một số khoảng trắng được chuẩn hóa",
 "Đề bài và các lựa chọn đã đối chiếu","Có thể luyện bằng văn bản; bố cục PDF",
 "Bố cục/nội dung được AI đối chiếu","Không phải đáp án chính thức của nhà xuất bản",
 "Lời giải biên soạn từ câu hỏi và lựa chọn/cụm từ gợi ý của bài")

def compact_generated_lines(lines,has_audio=False):
    out=[]
    for line in lines:
        stripped=str(line).strip()
        if not stripped:out.append(line);continue
        note=stripped.strip("*").strip()
        if stripped.startswith("*") and not stripped.startswith("**") and note.startswith(_REDUNDANT):continue
        if note.startswith("Chưa nhận diện đủ lựa chọn của câu này từ OCR"):
            out.append("Câu này chưa đủ lựa chọn.");continue
        if note.startswith("Bố cục OCR chưa đủ để dựng bài tập này") or note.startswith("Có đoạn OCR rời"):
            out.append("Chưa đủ nội dung đề bài.");continue
        if note.startswith("Cần bản ghi âm để xác định phương án đúng"):
            if not has_audio:out.append("Cần nghe bài để chọn đáp án.")
            continue
        if stripped.startswith("- [Không rõ ký hiệu OCR]"):
            out.append(stripped.replace("[Không rõ ký hiệu OCR]","[Chưa rõ lựa chọn]",1));continue
        out.append(line)
    return out

def task_requirements(row):
    """Only actual missing inputs, not OCR/layout/admin footnotes."""
    codes=set(row.get("missing") or [])
    notes=" ".join(str(x) for x in row.get("missing_notes") or [])
    requirements=[]
    if not row.get("audio_links") and ("audio" in codes or re.search(r"Cần (?:âm thanh|bản ghi âm)",notes,re.I)):
        requirements.append("Cần nghe bài để trả lời.")
    if codes & {"image","possible_image"} or re.search(r"Cần hình|Có thể cần hình",notes,re.I):
        requirements.append("Cần xem hình trong sách.")
    if "referenced_context" in codes:requirements.append("Cần văn bản được đề bài dẫn chiếu.")
    if "formatting" in codes:requirements.append("Cần xem phần đánh dấu trong sách.")
    if codes & {"task_content","ocr_instruction","source_readback_gap"}:
        requirements.append("Chưa đủ nội dung đề bài.")
    # layout_unverified alone is internal review metadata, not a missing
    # prompt. Incomplete actual option sets are marked inline by renderer.
    return requirements
