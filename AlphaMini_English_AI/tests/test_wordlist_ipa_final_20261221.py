"""Final 133 IPA: provenance by exact registered book, row, and Unit."""
import json
import shutil
from pathlib import Path
import pytest

from src.rag.kb_adapter import KBDataReader
from src.question_answering import unit_wordlist_ipa_final_v1 as o
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_ipa
from src.question_answering.source_scoped_learning_v1 import LearningRequest,render
from src.web.chat_vocab_ordinal_memory import ordinal_answer

@pytest.fixture
def sample():
    r=KBDataReader()
    doc=json.loads((o.DIR/"reviews.json").read_text("utf8"))
    def row_for(g,v,u,w):
        source=r.registered_source(g,v)
        sha=source.source_sha256
        profile=json.loads((r.profiles_root/sha/f"unit-{u:02d}.json").read_text("utf8"))
        x=next(x for x in doc["units"][f"{sha}:{u}"]["entries"] if x["word"]==w)
        b={"word":w,"source":{"page":x["source_page"],"block":x["source_block"],"graph":o.GRAPH+sha},
           "meaning_vi":"nghĩa giữ nguyên","display_ipa_origin":"ai_suggested_not_verified","ipa":"/bad/"}
        return sha,profile,x,b
    return r, doc, row_for

def test_direct_original_and_reference_separate(sample):
    r,_,get=sample
    _,p,x,b=get(7,1,9,"cannes film")
    v=o.apply_final_ipa(p,[b],r)[0]
    assert v["word"]=="Cannes Film Festival" and v["wordlist_review_original_word"]==b["word"]
    assert learner_ipa(v)==("/kæn fɪlm ˈfestɪvl/","pdf_visual_not_gold")
    assert v["reviewed_ipa_source"]["page"]==140
    _,p,x,b=get(3,1,8,"schoolbag")
    v=o.apply_final_ipa(p,[b],r)[0]
    assert learner_ipa(v)==("/ˈskuːlbæɡ/","pronunciation_reference_not_gold")
    assert "reviewed_ipa_source" not in v
    assert v["pronunciation_reference"]==o.ENGINE
    assert v["meaning_vi"]==b["meaning_vi"]
    truth={**b,"ipa":"/skuːlbæɡ/","display_ipa_origin":o.PRINTED}
    assert o.apply_final_ipa(p,[truth],r)==[truth]
    excluded={**b,"ipa_required":False}
    assert o.apply_final_ipa(p,[excluded],r)==[excluded]

@pytest.mark.parametrize("bad",["word","unit","page","block","book","source_raw","engine","reuse_means_gold","two_targets"])
def test_reference_incorrect_binding_never_surfaces(sample,tmp_path,monkeypatch,bad):
    r,doc,get=sample
    _,p,x,b=get(3,1,8,"schoolbag")
    rows=[b]
    if bad=="word": b["word"]="school"
    if bad=="unit": p["unit"]=2
    if bad=="page": b["source"]["page"]+=1
    if bad=="block": b["source"]["block"]="the-next-row"
    if bad=="book": p["grade"]=4
    if bad=="source_raw": x["source_raw"]="wrong physical text"
    if bad=="engine": x["engine"]="invented by model"
    if bad=="reuse_means_gold": doc["human_gold"]=True
    if bad=="two_targets": rows=[b,dict(b)]
    (tmp_path/"reviews.json").write_text(json.dumps(doc,ensure_ascii=False),"utf8")
    monkeypatch.setattr(o,"DIR",tmp_path)
    assert o.apply_final_ipa(p,rows,r)==rows

@pytest.mark.parametrize("bad",["proof_raw","evidence_image"])
def test_book_ipa_rejects_wrong_printed_row(sample,tmp_path,monkeypatch,bad):
    r,doc,get=sample
    sha,p,x,b=get(11,1,7,"manage")
    image=f"{sha}-p{x['proof_page']:04d}.jpg"
    shutil.copyfile(o.DIR/image,tmp_path/image)
    if bad=="proof_raw": x["proof_raw"]="Rice cooker, not manage"
    else: (tmp_path/image).write_bytes(b"not the PDF page")
    (tmp_path/"reviews.json").write_text(json.dumps(doc,ensure_ascii=False),"utf8")
    monkeypatch.setattr(o,"DIR",tmp_path)
    assert o.apply_final_ipa(p,[b],r)==[b]

def test_reference_label_in_list_and_ordinal():
    row={"word":"schoolbag","meaning":"cặp sách","pronunciation":"/ˈskuːlbæɡ/",
         "pronunciation_status":"ipa_reference_en_gb_not_printed","grade":3,"volume":1,"page":5}
    assert "không phải IPA in trong sách" in render(LearningRequest("vocab",3,1,8,ipa=True),[row])
    assert "Phiên âm tham khảo Anh-Anh" in ordinal_answer(1,row,8)
