"""Written textbook communication patterns must be verified, never guessed."""
from copy import deepcopy
import json
import pytest
from src.rag.kb_adapter import KBDataReader
from src.question_answering import source_reviewed_pattern_v1 as pattern
from src.question_answering.source_sentence_quality_v3 import sentence_quality_score
from src.question_answering.source_sentence_fallback_v3 import verified_sentence_spans
import re

@pytest.fixture(scope="module")
def source():
    rec=pattern.records()[0]
    r=KBDataReader()
    b=r.registered_source(rec["grade"],rec["volume"])
    return r,b,rec

@pytest.mark.parametrize("s",["What are his/her achievements?","Did he/she visit the museum?","Can you help him/her?"])
def test_valid_written_pronoun_choice(s):assert pattern.is_pronoun_choice_pattern(s)

@pytest.mark.parametrize("s",["He is Australian / Chinese.","What are his/her ___?","He/she.","What are his/her achievements? Can you explain?","She likes apples/oranges.","They go/went there.","What are his/her achievements? / Where is he?"])
def test_reject_arbitrary_slash_template(s):assert not pattern.is_pronoun_choice_pattern(s)

def test_original_source(source):
    r,b,rec=source
    assert sentence_quality_score(rec["source_text"]) is None
    assert not verified_sentence_spans(rec["source_text"],re.compile(".+"))
    assert pattern.verified_pattern(r,b,rec["unit"],rec["page"],rec["block_id"],rec["source_text"])

@pytest.mark.parametrize("fault",["unit","page","block","text","wrong_book"])
def test_scope_and_source_fail_closed(source,fault):
    r,b,rec=source
    u,page,block,text=rec["unit"],rec["page"],rec["block_id"],rec["source_text"]
    if fault=="unit":u+=1
    elif fault=="page":page+=1
    elif fault=="block":block+="x"
    elif fault=="text":text=text.replace("achievements","hobbies")
    elif fault=="wrong_book":b=r.registered_source(11,1)
    assert pattern.verified_pattern(r,b,u,page,block,text) is None

@pytest.mark.parametrize("fault",["crop","human_approval","not_visual","no_source_hash","wrong_content"])
def test_proof_tamper(source,monkeypatch,tmp_path,fault):
    r,b,rec=source
    data={"schema_version":1,"human_gold_approved":False,"records":[dict(rec)]}
    if fault=="crop":data["records"][0]["crop_rgb_sha256"]="0"*64
    elif fault=="human_approval":data["human_gold_approved"]=True
    elif fault=="not_visual":data["records"][0]["visual_checked"]=False
    elif fault=="no_source_hash":data["records"][0]["source_text_sha256"]="0"*64
    elif fault=="wrong_content":data["records"][0]["provenance"]="UNVERIFIED"
    dest=tmp_path/"review.json";dest.write_text(json.dumps(data),"utf8")
    monkeypatch.setattr(pattern,"LEDGER",dest);pattern._read_records.cache_clear()
    assert pattern.verified_pattern(r,b,rec["unit"],rec["page"],rec["block_id"],rec["source_text"]) is None
    pattern._read_records.cache_clear()

