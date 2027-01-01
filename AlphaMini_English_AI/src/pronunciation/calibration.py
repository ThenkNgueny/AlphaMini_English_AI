"""Transparent monotone pronunciation-accuracy calibration, using public expert ratings.

The scorer measures *accuracy*, not accent identity, intelligibility, prosody,
fluency or an exam grade. Model weights are empirically fit to a held-out
speaker-disjoint corpus. No learner audio is saved or sent by this module.
"""
from functools import lru_cache
from pathlib import Path
import json
import math

ROOT=Path(__file__).resolve().parents[2]
ARTIFACT=ROOT/"src/pronunciation/calibration/accuracy-v2.json"
FEATURES=("compatible","no_substitution","coverage","no_insertion","mapped",
          "peak","mean_posterior","gop_support","no_competitor","no_strong_mismatch")
VERSION="accuracy-monotone-v2"
MODEL_ID="OpenPronounce/wav2vec2-base-phones-en"
MODEL_REVISION="2e12ec2f203c8bf6019647add921482fa593da21"


def bounded(v):
    return min(1.,max(0.,float(v)))


VOWELS=frozenset("AA AE AH AH0 AO AW AY EH ER EY IH IY OW OY UH UW".split())

def supported_variant(edit,reference):
    """Narrow, documented dialect/allophone alternatives, never merge contrasts."""
    idx=edit.get("reference_index"); observed=edit.get("observed"); expected=edit.get("expected")
    if edit.get("type")!="substitution" or idx is None or not observed or edit.get("observation_peak",0)<.20:
        return False
    # STRUT/unstressed central realization and short-O dialect realizations.
    candidates={"token:ɐ":{"AH","AH0"},"token:ɒ":{"AA","AO"},
                "token:ɜ":{"ER"},"token:ɛɪ":{"EY"}}
    if expected in candidates.get(observed,set()):return True
    # Glottal replacement of post-vocalic /t/ before a consonant or a pause.
    if observed=="token:ʔ" and expected=="T" and 0<idx<len(reference):
        return reference[idx-1] in VOWELS and (idx+1==len(reference) or reference[idx+1] not in VOWELS)
    return False

def features(result, word=None):
    """Quality-oriented bounded features; no globally rigid binary verdict."""
    if word is None:
        phones=result.get("phone_alignment") or []
        edits=result.get("candidate_errors") or []
        words=result.get("word_diagnostics") or []
    else:
        start,end=word["start_phone"],word["end_phone_exclusive"]
        phones=[p for p in result.get("phone_alignment",[]) if start<=p["index"]<end]
        edits=word.get("edits") or []
        words=[word]
    n=len(phones)
    if not n: return None
    reference=(result.get("reference") or {}).get("phones") or []
    variants=[e for e in edits if supported_variant(e,reference)]
    edits=[e for e in edits if not supported_variant(e,reference)]
    count=lambda k:sum(e.get("type")==k for e in edits)
    unknown=sum(str(e.get("observed") or "").startswith("token:") for e in edits)
    suspect=sum(e.get("evidence")=="suspect" for e in edits)
    matched=sum(int(w.get("matched_count",0)) for w in words)+len(variants)
    # Weak exact observations are partial positive evidence, not errors.
    weak_exact=max(0,n-count("substitution")-count("deletion")-matched)
    def avg(k,convert=lambda x:x):
        return sum(convert(float(p.get(k,0))) for p in phones)/n
    return [bounded(x) for x in (
        (matched+.5*weak_exact)/n, 1-count("substitution")/n, 1-count("deletion")/n,
        1-count("insertion")/n, 1-unknown/n,
        avg("peak_expected_posterior"),avg("mean_expected_posterior"),
        avg("raw_gop_margin",lambda x:math.exp(min(0.,max(-30.,x))/2)),
        1-avg("alternative_posterior"), 1-suspect/n)]


@lru_cache(maxsize=1)
def load():
    try:
        d=json.loads(ARTIFACT.read_text(encoding="utf-8"))
        if (d.get("version")!=VERSION or tuple(d.get("features",[]))!=FEATURES
            or d.get("model")!=MODEL_ID or d.get("revision")!=MODEL_REVISION):
            return None
        for kind in ("word","sentence"):
            block=d[kind]
            if len(block["weights"])!=len(FEATURES) or any(
                not math.isfinite(w) or w<0 for w in block["weights"]
            ) or not math.isfinite(block["intercept"]):return None
        return d
    except (OSError,ValueError,KeyError,TypeError):return None


def score(vector,block):
    if vector is None:return None
    # A corroborated meaning-changing substitution should not outrank a
    # compatible weak emission just because the language-model posterior is
    # confident. Proportional contrast cap affects only strong evidence, not
    # uncertain/allophonic or missing phones.
    contrast_cap=100-70*(1-vector[-1])
    return max(0,min(100,round(min(contrast_cap,block["intercept"]+sum(x*w for x,w in zip(vector,block["weights"]))))))


def enrich(result):
    """Score the available acoustic evidence; no score for absent speech/word.
    A low-confidence estimate should not be turned into a definite error.
    """
    artifact=load()
    vector=features(result)
    if vector is None:return result
    def coverage(x):return round(100*x[2])
    def confidence(x):
        # Measured supporting evidence index, not a probability or grade.
        return round(100*bounded(.5*x[0]+.25*x[2]+.25*x[4]))
    result["recognized_phone_coverage_0_100"]=coverage(vector)
    result["evidence_index_0_100"]=confidence(vector)
    level="word" if len(result.get("word_diagnostics",[]))==1 else "sentence"
    if artifact and vector[2]>=(.50 if level=="word" else .45):
        block=artifact[level]
        result["score_0_100"]=score(vector,block)
        result["score_kind"]="expert_corpus_accuracy_pilot"
        result["calibrated"]=bool(block.get("validated"))
        result["score_validation"]={
            "dataset":"SpeechOcean762 (expert-rated; Mandarin L1)",
            "scope":"pilot; not validated for Vietnamese speakers",
            "level":level,
            "held_out_mae":block["test"]["mae"],
            "held_out_pearson":block["test"]["pearson"],
            "n":block["test"]["n"]}
    else:
        result["score_0_100"]=None
    for w in result.get("word_diagnostics",[]):
        v=features(result,w)
        if not v:continue
        w["recognized_phone_coverage_0_100"]=coverage(v)
        w["evidence_index_0_100"]=confidence(v)
        w["score_0_100"]=score(v,artifact["word"]) if artifact and not w.get("missing") and v[2]>=.50 else None
        # A word with a small uncertain phone should remain a mostly compatible
        # word when supported across the rest. Retain justified substitutions.
        # Keep original statuses as acoustic evidence, distinct from the score.
        w["accepted_variant_count"]=sum(supported_variant(e,(result.get("reference") or {}).get("phones") or []) for e in w.get("edits",[]))
        w["feedback_status"]=("suspect" if w.get("suspect") else
            "missing" if w.get("missing") else
            "match" if w.get("status")=="match" else
            "mostly_match" if v[0]>=.65 and v[2]>=.75 and v[4]>=.9 else "uncertain")
    return result
