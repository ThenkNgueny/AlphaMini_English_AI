import unittest
from copy import deepcopy
from src.robot.chat_presentation import display_text,history_projection

def unit():
    return {"intent":"GET_UNIT_INFO","evidence":[{"subject":"b"}],"answer_text":"**Phạm vi tra cứu:** Tất cả các lớp\n\n**Unit 4 – MYHOBBIES** (Lớp 6, tập 1)\n**Từ vựng trong Unit:**\n- **my hobbies** — IPA: chưa đối chiếu PDF\n- **reading**\n*Nguồn: trang PDF 10–18.*"}

class RobotPresentationTests(unittest.TestCase):
    def test_complete_unit_display_preserves_title_and_source(self):
        v=unit()
        text=display_text(v,"Unit 4 lớp 6 học về cái gì?")
        self.assertEqual(text,v["answer_text"])
        self.assertIn("Unit 4 – MYHOBBIES",text)
        self.assertIn("reading",text)
    def test_complete_unit_keeps_source_patterns_and_examples(self):
        v=unit()
        v["answer_text"]=v["answer_text"].replace("*Nguồn:", "**Mẫu câu trong Unit:**\n- We visited our friends last week.\n- You can read a book.\n*Nguồn:")
        text=display_text(v,"Bài này học gì?")
        self.assertEqual(text,v["answer_text"])
        self.assertIn("You can read a book.",text)
        self.assertIn("Nguồn: trang PDF 10–18",text)
    def test_requested_detail_preserved(self):
        text=display_text(unit(),"Liệt kê đầy đủ từ vựng")
        self.assertIn("reading",text)
        self.assertIn("IPA: chưa đối chiếu PDF",text)
        self.assertIn("Nguồn: trang PDF",text)
    def test_no_fabricated_topic_on_error(self):
        v=unit();v["error"]="insufficient_evidence";v["answer_text"]="Chưa tìm được bài học."
        self.assertEqual(display_text(v),"Chưa tìm được bài học.")
    def test_word_meaning(self):
        v={"intent":"GET_WORD_MEANING","answer_text":"**Phạm vi tra cứu:** Lớp 3\nTừ “book” — nghĩa và cách đọc theo bảng từ vựng Global Success.\n• Lớp 3, tập 1, trang PDF 78:\n  Nghĩa tiếng Việt: quyển sách\n  Phiên âm IPA: /bʊk/"}
        text=display_text(v,"book nghĩa là gì")
        self.assertIn("quyển sách",text);self.assertNotIn("IPA",text);self.assertNotIn("trang PDF",text)
    def test_full_vocab_and_user_text_preserved(self):
        v={"intent":"GET_VOCAB","answer_text":"**Từ vựng Unit 1 — 2 từ có nguồn**\n1. **hello**\n   Nguồn: trang PDF 1.\n2. **hi**\n   Nguồn: trang PDF 2."}
        h={"session_id":"abc","messages":[{"role":"user","content":"Lấy từ vựng"},{"role":"assistant","content":v["answer_text"],"meta":v}]}
        original=deepcopy(h);out=history_projection(h)
        self.assertEqual(h,original);self.assertEqual(out["messages"][0],h["messages"][0])
        self.assertIn("2. hi",out["messages"][1]["content"]);self.assertNotIn("meta",out["messages"][1])
    def test_location_requested(self):
        self.assertIn("Nguồn:",display_text(unit(),"Bài ở trang nào?"))
if __name__=="__main__":unittest.main()
