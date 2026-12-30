"""Original PDF IPA overlay must never leak across book or overwrite evidence."""
import json
from pathlib import Path
from shutil import copyfile

import pytest
from src.question_answering import unit_wordlist_physical_ipa_v1 as o
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_ipa
from src.rag.kb_adapter import KBDataReader

@pytest.fixture
def example():
    reader=KBDataReader()
    b=reader.registered_source(10,1)
    sha=b.source_sha256
    profile=json.loads((reader.profiles_root/sha/"unit-03.json").read_text("utf8"))
    doc=json.loads((o.DIR/"reviews.json").read_text("utf8"))
    batch=doc["units"][sha+":3"]
    rec=next(x for x in batch["entries"] if x["word"]=="concert")
    base={"word":"Concert","source":{"graph":profile["source_graph"],"page":rec["source_page"],"block":rec["source_block"]},
          "meaning_vi":"buổi hòa nhạc","ipa":"/fæk/","display_ipa_origin":"source_wordlist_ocr"}
    return reader,profile,sha,doc,rec,base

def test_exact_ipa_and_nonoverwrite(example):
    reader,p,sha,d,x,base=example
    v=o.apply_physical_ipa(p,[base],reader)[0]
    assert learner_ipa(v)==("/ˈkɒnsət/","pdf_visual_not_gold")
    assert v["meaning_vi"]==base["meaning_vi"]
    assert v["reviewed_ipa_source"]["page"]==125
    established={**base,"ipa":"/ˈkɒnsət/","display_ipa_origin":"pdf_context_visual_checked_not_gold"}
    exempt={**base,"ipa_required":False}
    assert o.apply_physical_ipa(p,[established],reader)==[established]
    assert o.apply_physical_ipa(p,[exempt],reader)==[exempt]

@pytest.mark.parametrize("reason",["wrong_grade","wrong_unit","wrong_anchor","duplicate","wrong_word",
                                  "tampered_proof_block","tampered_image","gold_masquerade"])
def test_fail_closed(example,tmp_path,monkeypatch,reason):
    reader,p,sha,d,x,base=example
    rows=[base]
    if reason=="wrong_grade": p["grade"]=11
    if reason=="wrong_unit": p["unit"]=6
    if reason=="wrong_anchor": base["source"]["block"]="bad-block"
    if reason=="duplicate": rows=[base,dict(base)]
    if reason=="wrong_word": base["word"]="concerted"
    if reason=="tampered_proof_block": x["proof_headword_block"]="bogus"
    if reason=="gold_masquerade": d["human_gold"]=True
    image=f"{sha}-p{x['proof_page']:04d}.jpg"
    copyfile(o.DIR/image,tmp_path/image)
    if reason=="tampered_image": (tmp_path/image).write_bytes(b"corrupt")
    (tmp_path/"reviews.json").write_text(json.dumps(d,ensure_ascii=False),"utf8")
    monkeypatch.setattr(o,"DIR",tmp_path)
    assert o.apply_physical_ipa(p,rows,reader)==rows
