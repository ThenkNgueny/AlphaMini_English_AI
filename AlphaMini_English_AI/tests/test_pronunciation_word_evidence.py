import numpy as np
import pytest
from src.pronunciation.reference import group_ids,reference,assessment_references,ReferenceError
from src.pronunciation.scoring import assess_logits,select_reference
from src.pronunciation.word_evidence import aligned_ops

V={"<pad>":0,"<s>":1,"</s>":2,"<unk>":3,"m":4,"eɪ":5,"k":6,"ɪ":7,"ŋ":8,"ɑ":9,"d":10,"ə":11,"l":12,"z":13,"əl":14,"θ":15,"t":16,"ʃ":17,"i":18,"p":19,"e":20,"ɾ":21}
G=group_ids(V)
def logits(tokens):
    ids=[0]
    for t in tokens:ids.extend([V[t],V[t],0])
    x=np.full((len(ids),len(V)),-12.)
    x[np.arange(len(ids)),ids]=12.
    return x

def test_composite_vocabulary_and_per_word_scope():
    ref=["M","EY","K","IH","NG","M","AA","D","AH0","L","Z"]
    spans=[dict(word="making",ipa="/meɪkɪŋ/",start_phone=0,end_phone_exclusive=5),
           dict(word="models",ipa="/mɑdəlz/",start_phone=5,end_phone_exclusive=11)]
    d=assess_logits(logits(["m","eɪ","k","ɪ","ŋ","m","ɑ","d","əl","z"]),V,G,ref,word_spans=spans)
    assert d["raw_observed_phones"][-2]=="token:əl"
    assert d["observed_phones"][-3:]==["AH0","L","Z"]
    assert d["edit_distance"]==d["unmapped_token_count"]==0
    assert [w["status"] for w in d["word_diagnostics"]]==["match","match"]
    # Same correct first word followed by unknown evidence, not a global failure.
    d=assess_logits(logits(["m","eɪ","k","ɪ","ŋ","m","ɑ","d","e","z"]),V,G,ref,word_spans=spans)
    assert d["word_diagnostics"][0]["status"]=="match"
    assert d["word_diagnostics"][1]["status"]=="uncertain"
    assert d["unmapped_token_count"]==1
    assert not d["word_diagnostics"][1]["suspect"]

def test_class_tie_aligns_vowel_not_missing_final_consonant():
    seg=[dict(phone=x,peak=.95,raw_token=x,compound=False) for x in ["SH","IY"]]
    ops=aligned_ops(["SH","IH","P"],seg)
    assert [(x["type"],x["expected"],x["observed"]) for x in ops]==[
       ("match","SH","SH"),("substitution","IH","IY"),("deletion","P",None)]

def test_clear_substitution_when_other_word_uncertain():
    ref=["TH","IH","NG","K","M","AA","D","AH0","L","Z"]
    spans=[dict(word="think",ipa="",start_phone=0,end_phone_exclusive=4),dict(word="models",ipa="",start_phone=4,end_phone_exclusive=10)]
    d=assess_logits(logits(["t","ɪ","ŋ","k","m","ɑ","d","e","z"]),V,G,ref,word_spans=spans)
    assert d["word_diagnostics"][0]["status"]=="suspect"
    assert d["word_diagnostics"][0]["suspect"][0]["expected"]=="TH"
    assert d["word_diagnostics"][1]["status"]=="uncertain"

def test_sentence_bounds_and_dictionary_variants():
    d=reference("I enjoy making models in my free time.")
    assert len(d["word_spans"])==8 and d["word_spans"][2]["word"]=="making"
    with pytest.raises(ReferenceError):reference("read")
    with pytest.raises(ReferenceError):reference(" ".join(["think"]*13))
    candidates=assessment_references("the fish")
    assert 1<=len(candidates)<=32
    assert all(c["word_spans"] for c in candidates)


def test_diphthong_model_variant():
    groups=group_ids({"<pad>":0,"<s>":1,"</s>":2,"<unk>":3,"ɔɪ":4,"oɪ":5})
    assert groups["OY"]==(4,5)
