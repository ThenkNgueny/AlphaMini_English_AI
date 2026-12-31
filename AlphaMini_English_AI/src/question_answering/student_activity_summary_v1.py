"""Learner-friendly Vietnamese summaries of source-anchored lesson activities."""
import re

def activity_vi(instruction, topic=""):
    s=re.sub(r"[^a-z0-9]","",str(instruction).casefold())
    s=re.sub(r"^\d+","",s)
    if not s:return None
    about=f" về {topic}" if topic else ""
    if s.startswith("listenandread"):return "Nghe và đọc đoạn hội thoại"+about+"."
    if s.startswith("listenandrepeat"):return "Nghe mẫu và lặp lại các từ hoặc âm trong bài."
    if s.startswith("listenandpractise") or s.startswith("listenandpractice"):return "Nghe và luyện phát âm trong câu hoàn chỉnh."
    if s.startswith("listen"):
        if "opinion" in s or "people" in s:return "Nghe và nắm ý kiến của người nói"+about+"."
        return "Luyện nghe để nhận biết thông tin"+about+"."
    if "comparative" in s and "adverb" in s:
        if s.startswith("readthesituations"):return "Đọc tình huống và hoàn thành câu bằng dạng so sánh hơn của trạng từ."
        if s.startswith("write"):return "Viết dạng so sánh hơn của các trạng từ trong bảng."
        return "Điền dạng so sánh hơn của trạng từ phù hợp vào từng câu."
    if "comparative" in s and "adjective" in s:return "Thực hành dạng so sánh hơn của tính từ."
    if s.startswith("match") and "definition" in s:return "Nối các từ với định nghĩa tương ứng."
    if s.startswith("match") and "picture" in s:return "Nối hoạt động hoặc từ vựng với hình minh họa tương ứng."
    if s.startswith("match"):return "Nối các mục ở hai nhóm theo nghĩa hoặc nội dung phù hợp."
    if s.startswith("circle") or s.startswith("choose") or s.startswith("select"):
        if "conversation" in s or "dialogue" in s:return "Chọn từ đúng trong từng lựa chọn để hoàn thành đoạn hội thoại."
        if "opinion" in s and "speaker" in s:return "Xác định ý kiến tương ứng với từng người nói."
        if "sentence" in s:return "Chọn từ hoặc phương án đúng để hoàn thành từng câu."
        return "Chọn phương án đúng theo yêu cầu của bài."
    if s.startswith(("complete","fill")):
        if "conversation" in s or "dialogue" in s:return "Điền từ hoặc cụm từ thích hợp để hoàn thành đoạn hội thoại."
        if "sentence" in s and ("box" in s or "word" in s):return "Hoàn thành các câu bằng từ hoặc cụm từ cho sẵn."
        if "sentence" in s:return "Điền thông tin phù hợp để hoàn thành từng câu."
        if "table" in s:return "Điền thông tin còn thiếu vào bảng."
        return "Điền phần còn thiếu theo nội dung bài."
    if s.startswith("underline") and ("mistake" in s or "error" in s):return "Tìm lỗi sai trong câu và sửa lại cho đúng."
    if s.startswith(("read","lookandread")):
        if "highlighted" in s and "meaning" in s:return "Đọc văn bản"+about+" và nối từ được đánh dấu với nghĩa tương ứng."
        if "question" in s:return "Đọc hiểu văn bản"+about+" và trả lời câu hỏi."
        return "Đọc hiểu văn bản"+about+"."
    if s.startswith(("writeaparagraph","writeparagraph")):
        words=re.search(r"(\d{2,3})\s*[-–]\s*(\d{2,3})",str(instruction))
        length=f" ({words[1]}–{words[2]} từ)" if words else ""
        content=(" về điều em thích hoặc không thích"+about if "likeordislike" in s else about)
        return "Viết một đoạn văn"+length+content+"."
    if s.startswith("write") and "picture" in s:return "Viết từ hoặc cụm từ phù hợp dưới từng hình."
    if s.startswith(("write","rewrite")):return "Luyện viết hoặc viết lại theo yêu cầu"+about+"."
    if "similarities" in s and "differences" in s:return "Thảo luận điểm giống và khác giữa các đối tượng được giới thiệu trong bài."
    if "whichvillage" in s and "holiday" in s:return "Trao đổi và chọn ngôi làng em muốn đến trong kỳ nghỉ."
    if "likedislike" in s or "likeordislike" in s:return "Thảo luận điều em thích hoặc không thích"+about+"."
    if "villageortown" in s:return ("Ghi chú về" if s.startswith("makenotes") else "Trình bày về")+" làng hoặc thị trấn em sống hoặc biết đến."
    if "askandanswer" in s:return "Luyện hỏi và trả lời theo nội dung bài hoặc hình minh họa."
    if s.startswith("makenotes"):return "Ghi chú các ý chính để chuẩn bị trình bày."
    if s.startswith(("workingroups","workinpairs","discuss","talk","ask","present","give")):
        return "Trao đổi theo nhóm hoặc cặp"+about+"." if s.startswith(("workingroups","workinpairs")) else "Trao đổi và trình bày"+about+"."
    if (s.startswith("put") and "verbs" in s and "brackets" in s):return "Chia động từ trong ngoặc ở dạng đúng."
    if s.startswith(("sort","order","reorder","arrange")):return "Sắp xếp các mục theo thứ tự yêu cầu."
    if s.startswith(("look","find","put","make")):return "Quan sát và thực hiện hoạt động trong bài."
    return None


def project_vi(text,topic):
    s=re.sub(r"[^a-z0-9]","",text.casefold())
    lines=[]
    if "searchforavillage" in s:
        lines.append("Làm việc nhóm, tìm một ngôi làng ở Việt Nam hoặc nước ngoài muốn đến thăm." if "vietnam" in s and "foreigncountry" in s else "Tìm hiểu một ngôi làng muốn đến thăm.")
    elif "searchfor" in s or "research" in s:
        lines.append("Tìm kiếm thông tin về "+topic+".")
    if "designaposter" in s or "makeaposter" in s:
        fields=[]
        for en,vi in [("name","tên"),("location","vị trí"),("scenery","cảnh quan"),("peopleandtheiractivities","con người và các hoạt động")]:
            if en in s:fields.append(vi)
        lines.append("Thiết kế áp phích"+(" gồm "+", ".join(fields) if fields else " theo chủ đề của bài")+".")
    if "presentyourposter" in s:lines.append("Trình bày áp phích trước lớp.")
    return lines
