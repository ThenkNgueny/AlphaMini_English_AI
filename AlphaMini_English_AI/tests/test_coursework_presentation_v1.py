"""Formatting contract: source text remains visible without manufactured answers."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_presentation_v1 import body_lines,exercise_block,overview_blocks
from src.question_answering.curriculum_answer_v1 import name
from src.question_answering.coursework_answer_v1 import MISSING
def main():
    a=body_lines(["1.raise | a. a club","2.reduce | b.agreenerlifestyle"],"Match the verbs",[])
    assert "**Cột A**" in a and "**Cột B**" in a and "- 1.raise" in a and "- a. a club" in a
    assert not any("1.raise | a." in x for x in a)
    b=body_lines(["1.Mrs Lan usually does / is doing the","cooking in her family.","2. Choose this.","A. one","B. two"],"Choose",[])
    assert "**Câu 1.** Mrs Lan usually does / is doing the" in b and "cooking in her family." in b and "- A. one" in b
    c=body_lines(["1. A | x","2. B | y"],"Listen",["audio"])
    assert not any("**Câu " in x for x in c) and "- 1. A · x" in c
    d=exercise_block(dict(grade=2,volume=1,page=8,label="Listen and tick.",number=2,content_lines=[],missing=["audio","image"]),1,"Lớp 2 · Unit 1","Nghe và đánh dấu",MISSING)
    assert "### Bài 1 – Luyện nghe (PDF trang 8)" in d and "Cần nghe bài để trả lời." in d and "Cần xem hình trong sách." in d
    root=dict(graph="g",grade=10,volume=1,unit=1,curriculum_section="looking_back",section_number=None,page=16,end_page=16,label="LOOKINGBACK",activities=[],content_blocks=[])
    rows=[dict(root,curriculum_facet=None),dict(root,curriculum_facet="grammar",activities=["Choose the correct answer."],content_blocks=[{"text":"Present simple"}]),dict(root,curriculum_facet="vocabulary",activities=["Match the words."],content_blocks=[])]
    e=overview_blocks(rows,section_name=name,source_kind="RDF")
    assert sum(x.startswith("### Looking back") for x in e)==1
    assert "#### Ngữ pháp (Grammar)" in e and "#### Từ vựng (Vocabulary)" in e
    assert not any("16–16" in x for x in e)
    print("PRESENTATION PASS 5/5")
if __name__=="__main__":main()
