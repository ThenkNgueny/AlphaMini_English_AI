import copy
from src.pronunciation import calibration as c

def fixture():
    phones=["M","EY","K","IH","NG"]
    align=[{"index":i,"phone":p,"peak_expected_posterior":.70,"mean_expected_posterior":.35,
        "raw_gop_margin":-.12,"alternative_posterior":.10} for i,p in enumerate(phones)]
    return {"reference":{"phones":phones},"phone_alignment":align,"candidate_errors":[],
        "word_diagnostics":[{"word":"making","start_phone":0,"end_phone_exclusive":5,
            "matched_count":5,"edits":[],"suspect":[],"status":"match","missing":False}]}

def test_weak_phone_does_not_collapse_word():
    d=fixture();w=d["word_diagnostics"][0];w["matched_count"]=4;w["status"]="uncertain";w["uncertain_count"]=1
    d["phone_alignment"][3]["peak_expected_posterior"]=.24
    assert c.features(d)[0]==.9
    c.enrich(d)
    assert w["feedback_status"]=="mostly_match"
    assert w["score_0_100"] is None or 0<=w["score_0_100"]<=100

def test_real_contrast_remains_suspect():
    d=fixture();w=d["word_diagnostics"][0]
    e={"type":"substitution","expected":"IH","observed":"IY","reference_index":3,
        "observation_peak":.85,"evidence":"suspect"}
    w.update(matched_count=4,edits=[e],suspect=[e],status="suspect")
    d["candidate_errors"]=[e]
    assert c.features(d)[0]==.8
    assert c.features(d)[1]==.8
    c.enrich(d);assert w["feedback_status"]=="suspect"

def test_dialect_variant_narrow():
    e={"type":"substitution","expected":"AH0","observed":"token:ɐ","reference_index":1,"observation_peak":.55}
    assert c.supported_variant(e,["M","AH0","D"])
    assert not c.supported_variant({**e,"expected":"IH"},["M","IH","D"])
    glottal={**e,"expected":"T","observed":"token:ʔ"}
    assert c.supported_variant(glottal,["AE","T","M"])
    assert not c.supported_variant(glottal,["AE","T","AH0"])
    assert not c.supported_variant(glottal,["S","T","M"])
    assert not c.supported_variant({**e,"observation_peak":.1},["M","AH0","D"])

def test_missing_word_not_awarded_numeric_score(monkeypatch):
    d=fixture();w=d["word_diagnostics"][0];edits=[{"type":"deletion","reference_index":i,"expected":p,"observed":None} for i,p in enumerate(d["reference"]["phones"])]
    w.update(matched_count=0,edits=edits,missing=True,status="uncertain");d["candidate_errors"]=edits
    model={"intercept":20,"weights":[7]*len(c.FEATURES),"validated":True,"test":{"mae":8,"pearson":.6,"n":40}}
    monkeypatch.setattr(c,"load",lambda:{"word":model,"sentence":model})
    c.enrich(d)
    assert w["feedback_status"]=="missing" and w["score_0_100"] is None
    assert d["score_0_100"] is None and d["recognized_phone_coverage_0_100"]==0

def test_monotonic_bounded_model_and_real_validation_metadata(monkeypatch):
    model={"intercept":10,"weights":[9]*len(c.FEATURES),"validated":True,"test":{"mae":9.2,"pearson":.6,"n":48}}
    monkeypatch.setattr(c,"load",lambda:{"word":model,"sentence":model})
    good=fixture();d=c.enrich(good)
    poor=fixture();e={"type":"substitution","expected":"IH","observed":"IY","reference_index":3,"observation_peak":.9,"evidence":"suspect"}
    poor["candidate_errors"]=[e];poor["word_diagnostics"][0].update(matched_count=4,edits=[e],suspect=[e],status="suspect")
    c.enrich(poor)
    assert 0<=poor["score_0_100"]<good["score_0_100"]<=100
    assert d["score_validation"]["held_out_mae"]==9.2 and d["calibrated"]
    assert "not validated for Vietnamese" in d["score_validation"]["scope"]
