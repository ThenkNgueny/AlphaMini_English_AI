"""CTC Viterbi alignment, raw GOP-like margin and independent edit diagnostics."""
import numpy as np
from .word_evidence import decode_segments, aligned_ops, assess_word_evidence

def posterior_groups(logits,vocab,groups):
    x=np.asarray(logits,dtype=np.float64)
    if x.ndim!=2 or not len(x) or x.shape[1]!=len(vocab) or not np.isfinite(x).all():raise ValueError("Invalid phone logits")
    if sorted(vocab.values())!=list(range(x.shape[1])) or vocab.get("<pad>")!=0:raise ValueError("Invalid vocabulary")
    x=x-x.max(axis=1,keepdims=True)
    p=np.exp(x);p/=p.sum(axis=1,keepdims=True)
    columns=[p[:,0]]; labels=["<blank>"]; used={0}
    for name,ids in groups.items():
        if ids:
            columns.append(p[:,list(ids)].sum(axis=1));labels.append(name);used.update(ids)
    for name,i in sorted(vocab.items(),key=lambda kv:kv[1]):
        if i not in used:columns.append(p[:,i]);labels.append("token:"+name)
    return np.stack(columns,axis=1),labels

def forced_alignment(logp,target):
    """Viterbi over blank-interleaved target; repeated phones require blank."""
    t,c=logp.shape
    if not target or any(not 0<i<c for i in target):raise ValueError("Invalid CTC target")
    if t<len(target)+sum(a==b for a,b in zip(target,target[1:])):raise ValueError("Audio too short for target")
    ext=[0]
    for i in target:ext.extend((i,0))
    n=len(ext);prev=np.full(n,-np.inf);prev[0]=logp[0,0];prev[1]=logp[0,ext[1]]
    back=np.full((t,n),-1,dtype=np.int16)
    for f in range(1,t):
        cur=np.full(n,-np.inf)
        for s,j in enumerate(ext):
            choices=[s]
            if s>0:choices.append(s-1)
            if s>1 and j!=0 and j!=ext[s-2]:choices.append(s-2)
            best=max(choices,key=lambda k:prev[k])
            cur[s]=prev[best]+logp[f,j];back[f,s]=best
        prev=cur
    s=max((n-1,n-2),key=lambda k:prev[k])
    if not np.isfinite(prev[s]):raise ValueError("No CTC alignment")
    path=[s]
    for f in range(t-1,0,-1):s=int(back[f,s]);path.append(s)
    path=np.array(path[::-1])
    return [np.flatnonzero(path==2*i+1) for i in range(len(target))]

def greedy_decode(p,labels):
    # Collapse repeated group emissions, then remove blank. Keep unknown labels.
    seq=[];prev=0
    for idx in np.argmax(p,axis=1):
        idx=int(idx)
        if idx and idx!=prev:seq.append(labels[idx])
        prev=idx
    return seq

def edit_ops(ref,obs):
    a,b=len(ref),len(obs);d=np.zeros((a+1,b+1),dtype=int)
    d[:,0]=np.arange(a+1);d[0,:]=np.arange(b+1)
    for i in range(1,a+1):
        for j in range(1,b+1):d[i,j]=min(d[i-1,j]+1,d[i,j-1]+1,d[i-1,j-1]+(ref[i-1]!=obs[j-1]))
    i,j=a,b;ops=[]
    while i or j:
        # Exact matches first. In equal-cost nonmatch cases, keep the
        # earliest observed candidate aligned to the reference phone.
        if i and j and ref[i-1]==obs[j-1] and d[i,j]==d[i-1,j-1]:
            ops.append({"type":"match","reference_index":i-1,"expected":ref[i-1],"observed":obs[j-1]});i-=1;j-=1
        elif j and d[i,j]==d[i,j-1]+1:
            ops.append({"type":"insertion","reference_index":None,"expected":None,"observed":obs[j-1]});j-=1
        elif i and j and d[i,j]==d[i-1,j-1]+1:
            ops.append({"type":"substitution","reference_index":i-1,"expected":ref[i-1],"observed":obs[j-1]});i-=1;j-=1
        elif i and d[i,j]==d[i-1,j]+1:
            ops.append({"type":"deletion","reference_index":i-1,"expected":ref[i-1],"observed":None});i-=1
        else:
            ops.append({"type":"insertion","reference_index":None,"expected":None,"observed":obs[j-1]});j-=1
    return int(d[a,b]),ops[::-1]

def select_reference(logits, vocab, groups, candidates):
    """Select the closest bounded dictionary combination, never infer a new pronunciation."""
    if len(candidates)==1:
        return candidates[0]
    p, labels = posterior_groups(logits,vocab,groups)
    _, segments = decode_segments(p,labels)
    def rank(ref):
        ops=aligned_ops(ref["phones"],segments)
        # Prefer exact canonical matches, including explicit contextual allophones.
        known=sum(x["type"]!="match" and not str(x["observed"]).startswith("token:") for x in ops)
        return (sum(x["type"]!="match" for x in ops),known)
    return min(candidates,key=rank)


def assess_logits(logits,vocab,groups,reference,offset_s=0.0,duration_s=None,word_spans=None):
    p,labels=posterior_groups(logits,vocab,groups)
    if any(x not in labels for x in reference):raise ValueError("Reference phone unsupported by model")
    targets=[labels.index(x) for x in reference];logp=np.log(np.maximum(p,1e-30))
    spans=forced_alignment(logp,targets)
    raw,segments=decode_segments(p,labels)
    obs=[x["phone"] for x in segments]
    raw_obs=[x["phone"] for x in raw]
    if not obs or not any(x in groups for x in obs):raise ValueError("No recognizable English phone sequence; retry")
    raw_dist,_=edit_ops(reference,raw_obs)
    metrics=[]
    for i,(target,frames) in enumerate(zip(targets,spans)):
        if not len(frames):raise ValueError("Missing CTC phone span")
        lp=logp[frames]
        margin=float(np.mean(lp[:,target]-np.max(lp[:,1:],axis=1)))
        mean=p[frames].mean(axis=0);mean[0]=-1;mean[target]=-1
        alt=int(np.argmax(mean))
        start=offset_s+int(frames[0])*0.02
        end=offset_s+(int(frames[-1])+1)*0.02
        if duration_s is not None:end=min(end,duration_s)
        metrics.append({"index":i,"phone":reference[i],"start_s":round(start,3),"end_s":round(end,3),"raw_gop_margin":round(margin,5),"mean_expected_posterior":round(float(p[frames,target].mean()),5),"peak_expected_posterior":round(float(p[frames,target].max()),5),"alternative_phone":labels[alt],"alternative_posterior":round(float(mean[alt]),5)})
    word_spans=word_spans or [{"word":"","ipa":"","start_phone":0,"end_phone_exclusive":len(reference)}]
    ops=aligned_ops(reference,segments,metrics)
    words, annotated, dist, unknown=assess_word_evidence(reference,word_spans,metrics,ops)
    candidate_errors=[x for x in annotated if x["type"]!="match"]
    limited=unknown>0 or any(w["status"]=="uncertain" or w["uncertain_count"] for w in words) or any(x["evidence"]=="uncertain" for x in candidate_errors)
    return {"evidence_status":"limited_acoustic_evidence" if limited else "experimental_unvalidated",
            "observed_phones":obs,"raw_observed_phones":raw_obs,"raw_phone_error_rate":round(raw_dist/len(reference),5),
            "phone_error_rate":round(dist/len(reference),5),"edit_distance":dist,"unmapped_token_count":unknown,
            "phone_alignment":metrics,"mean_raw_gop_margin":round(float(np.mean([x["raw_gop_margin"] for x in metrics])),5),
            "candidate_errors":candidate_errors,"word_diagnostics":words,"calibrated":False,"score_0_100":None}
