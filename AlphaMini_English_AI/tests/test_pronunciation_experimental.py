import numpy as np
import pytest
from src.pronunciation.scoring import forced_alignment,assess_logits,edit_ops
from src.pronunciation.reference import reference,group_ids,ReferenceError

V={"<pad>":0,"<s>":1,"</s>":2,"<unk>":3,"θ":4,"t":5,"ɪ":6,"ŋ":7,"k":8,"ə":9,"i":10}
G=group_ids(V)
REF=["TH","IH","NG","K"]
def logits(ids):
    x=np.full((len(ids),len(V)),-9.)
    x[np.arange(len(ids)),ids]=9.
    return x
def test_correct():
    d=assess_logits(logits([0,4,4,0,6,0,7,0,8,8,0]),V,G,REF)
    assert d["phone_error_rate"]==0 and not d["candidate_errors"] and d["score_0_100"] is None
    assert d["mean_raw_gop_margin"]>-0.001
def test_substitution():
    d=assess_logits(logits([0,5,5,0,6,0,7,0,8,8,0]),V,G,REF)
    assert d["candidate_errors"][0]["type"]=="substitution"
    assert d["candidate_errors"][0]["expected"]=="TH" and d["candidate_errors"][0]["observed"]=="T"
    assert d["phone_alignment"][0]["raw_gop_margin"]<-1
def test_deletion_and_insertion():
    assert edit_ops(REF,REF[:-1])[1][-1]["type"]=="deletion"
    assert edit_ops(REF,REF+["AH0"])[1][-1]["type"]=="insertion"
def test_repeated_phone_requires_blank():
    x=np.log(np.full((2,3),1/3))
    with pytest.raises(ValueError):forced_alignment(x,[1,1])
    y=np.log(np.full((3,3),1/3))
    spans=forced_alignment(y,[1,1]);assert spans[0][0]==0 and spans[1][0]==2
def test_silence_and_bad_logits():
    with pytest.raises(ValueError):assess_logits(logits([0]*12),V,G,REF)
    with pytest.raises(ValueError):assess_logits(np.full((12,len(V)),np.nan),V,G,REF)
def test_dictionary_and_ambiguity():
    assert reference("think")["phones"]==REF
    with pytest.raises(ReferenceError):reference("read")
    assert reference("read",0)["ipa"]!=reference("read",1)["ipa"]
def test_audio_silence():
    import io,soundfile as sf
    from src.pronunciation.service import decode_wav,AudioError
    f=io.BytesIO();sf.write(f,np.zeros(16000,dtype=np.float32),16000,format="WAV")
    with pytest.raises(AudioError):decode_wav(f.getvalue())
def test_api_reference_and_host():
    from fastapi.testclient import TestClient
    from src.pronunciation.api import app
    with TestClient(app) as c:
        assert c.get("/api/reference",params={"word":"think"}).json()["phones"]==REF
        assert c.get("/api/reference",params={"word":"read"}).status_code==422
        assert c.get("/health",headers={"host":"not-local"}).status_code==403
        assert c.get("/").status_code==200

