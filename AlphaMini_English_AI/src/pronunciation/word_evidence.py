"""Conservative word-level evidence for the multilingual phone CTC decoder.

A decoder emission is not a teacher score. Preserve raw tokens and distinguish
matched acoustic evidence, corroborated mismatch, and uncertain/deleted phones.
"""
import numpy as np

# These model tokens represent a sequence, not an unknown single English phone.
# Keep the original emission and timing on every expanded phone.
COMPOUND = {
    "əl": ("AH0", "L"), "l̩": ("AH0", "L"), "n̩": ("AH0", "N"),
    "ɑːɹ": ("AA", "R"), "ɔːɹ": ("AO", "R"),
    "ɛɹ": ("EH", "R"), "ɪɹ": ("IH", "R"), "ʊɹ": ("UH", "R"),
    "aɪɚ": ("AY", "ER"), "ju": ("Y", "UW"),
}
VOWELS = frozenset("AA AE AH AH0 AO AW AY EH ER EY IH IY OW OY UH UW".split())
MATCH_PEAK = .30
SUSPECT_PEAK = .50
SUSPECT_MARGIN = -1.0


def decode_segments(p, labels):
    """Collapse CTC argmax paths, preserving the acoustic segment and peak."""
    path = np.argmax(p, axis=1)
    raw = []
    start = 0
    for end in range(1, len(path) + 1):
        if end < len(path) and path[end] == path[start]:
            continue
        i = int(path[start])
        if i:
            raw.append(dict(phone=labels[i], raw_token=labels[i],
                            start_frame=start, end_frame=end,
                            peak=float(p[start:end, i].max())))
        start = end
    expanded = []
    for seg in raw:
        label = seg["phone"]
        parts = COMPOUND.get(label.removeprefix("token:")) if label.startswith("token:") else None
        for phone in parts or (label,):
            expanded.append({**seg, "phone": phone, "compound": bool(parts)})
    return raw, expanded


def _acceptable_context(ref, i, observed):
    if observed == ref[i]:
        return True
    # American English intervocalic flap; do not merge /t/ and /d/ globally.
    if observed == "token:ɾ" and ref[i] in {"T", "D"}:
        before = i > 0 and ref[i-1] in VOWELS
        after = i + 1 < len(ref) and ref[i+1] in VOWELS
        return before and after
    return False


def aligned_ops(ref, segments, metrics=None):
    """Lexicographic edit alignment: on equal edit cost prefer same phone class.
    In particular SH IY vs SH IH P aligns IY to IH, not the missing P.
    """
    n, m = len(ref), len(segments)
    scores = [[None]*(m+1) for _ in range(n+1)]
    back = [[None]*(m+1) for _ in range(n+1)]
    scores[0][0] = (0, 0, 0, 0)
    def relax(i,j,pi,pj,op,cost,wrong_class=0,unknown=0,competitor=0):
        prev = scores[pi][pj]
        candidate = (prev[0]+cost, prev[1]+wrong_class, prev[2]+unknown, prev[3]+competitor)
        if scores[i][j] is None or candidate < scores[i][j]:
            scores[i][j]=candidate
            back[i][j]=(pi,pj,op)
    for i in range(n+1):
        for j in range(m+1):
            if not i and not j: continue
            if i and j:
                phone=segments[j-1]["phone"]
                accepted=_acceptable_context(ref,i-1,phone)
                unknown=phone.startswith("token:") and not accepted
                wrong=not accepted and not unknown and ((ref[i-1] in VOWELS)!=(phone in VOWELS))
                # Break equal-cost ambiguity using independent forced-local evidence;
                # e.g. observed T,L versus target TH should prefer T when T is
                # the acoustic competitor, not arbitrarily substitute L.
                competitor = int(bool(metrics and not accepted and not unknown and
                                      metrics[i-1].get("alternative_phone") != phone))
                relax(i,j,i-1,j-1,"match" if accepted else "substitution",int(not accepted),int(wrong),int(unknown),competitor)
            if i: relax(i,j,i-1,j,"deletion",1)
            if j: relax(i,j,i,j-1,"insertion",1,0,int(segments[j-1]["phone"].startswith("token:")))
    i,j=n,m
    ops=[]
    while i or j:
        pi,pj,kind=back[i][j]
        seg=segments[j-1] if j>pj else None
        ops.append(dict(type=kind, reference_index=i-1 if i>pi else None,
                        boundary=i if i==pi else None,
                        expected=ref[i-1] if i>pi else None,
                        observed=seg["phone"] if seg else None,
                        segment=seg))
        i,j=pi,pj
    return ops[::-1]


def assess_word_evidence(ref, spans, metrics, ops):
    """Each word receives only its own phone evidence; no phrase-wide weak flag."""
    words=[]
    edits=[]
    known_edits=0
    unknown_count=0
    for op in ops:
        seg=op["segment"]; idx=op["reference_index"]; kind=op["type"]
        observed=op["observed"]
        accepted=kind=="match"
        unknown=bool(observed and observed.startswith("token:") and not accepted)
        supporting=bool(seg and seg["peak"]>=MATCH_PEAK)
        metric=metrics[idx] if idx is not None else None
        # The independent greedy and forced-local competitor must agree.
        suspect=bool(kind=="substitution" and not unknown and supporting and
                     seg["peak"]>=SUSPECT_PEAK and metric and
                     metric["alternative_phone"]==observed and
                     metric["alternative_posterior"]>=SUSPECT_PEAK and
                     metric["raw_gop_margin"]<=SUSPECT_MARGIN and
                     ((op["expected"] in VOWELS)==(observed in VOWELS)))
        quality="match" if accepted and supporting else "suspect" if suspect else "uncertain"
        if unknown: unknown_count+=1
        elif not accepted: known_edits+=1
        # Never report an unknown decoder symbol as a confirmed learner error.
        item={k:v for k,v in op.items() if k!="segment"}
        item.update(evidence=quality, confirmed=False,
                    observation_peak=round(seg["peak"],5) if seg else None,
                    raw_token=seg["raw_token"] if seg else None,
                    composition=bool(seg and seg["compound"]))
        if unknown: item["feedback"]="Unmapped model token; retry this part."
        elif accepted: item["feedback"]="Reference-compatible acoustic evidence."
        elif suspect: item["feedback"]=f"Possible substitution: {op['expected']} → {observed}."
        else: item["feedback"]="Insufficient local acoustic evidence for a specific error."
        edits.append(item)
    for word_index,w in enumerate(spans):
        start,end=w["start_phone"],w["end_phone_exclusive"]
        local=[x for x in edits if x["reference_index"] is not None and start<=x["reference_index"]<end]
        # An insertion between words is ambiguous: don't mark both words wrong.
        inside=[x for x in edits if x["type"]=="insertion" and
                x["boundary"] is not None and start<x["boundary"]<end]
        # Natural gemination across word boundaries (e.g. "good day", "bus stop"):
        # if the trailing consonant matches the next word's leading consonant, a
        # merged/deleted duplicate at the boundary is acceptable linked speech.
        linked_boundary=set()
        if word_index+1<len(spans) and end>start and spans[word_index+1]["end_phone_exclusive"]>spans[word_index+1]["start_phone"]:
            next_start=spans[word_index+1]["start_phone"]
            if ref[end-1] not in VOWELS and ref[end-1]==ref[next_start]:
                for x in local:
                    if x["reference_index"]==end-1 and x["type"]=="deletion":
                        x["evidence"]="match"
                        x["feedback"]="Acceptable linked consonant (gemination) across word boundary."
                        linked_boundary.add(end-1)
        # Unmapped/weak boundary emissions cannot establish an error in either word.
        suspect=[x for x in local if x["evidence"]=="suspect"]
        uncertain=[x for x in local+inside if x["evidence"]=="uncertain"]
        complete=len(local)==end-start and all(x["evidence"]=="match" for x in local) and not inside
        status="suspect" if suspect else "match" if complete else "uncertain"
        for x in local+inside:
            x["word"]=w.get("word"); x["word_index"]=word_index
        words.append(dict(word=w.get("word",""),word_index=word_index,ipa=w.get("ipa",""),
                          start_phone=start,end_phone_exclusive=end,status=status,
                          suspect=suspect,edits=[x for x in local+inside if x["type"]!="match" and x["reference_index"] not in linked_boundary],
                          uncertain_count=len(uncertain),matched_count=sum(x["evidence"]=="match" for x in local),
                          missing=bool(local and all(x["type"]=="deletion" for x in local))))
    return words, edits, known_edits, unknown_count
