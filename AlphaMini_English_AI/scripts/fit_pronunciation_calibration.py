"""Fit monotone nonnegative ridge models using *only* SpeechOcean762 train rows.
Report one honest held-out official test split, stratified pilot. No learner data.
"""
import argparse,json,math,random
from pathlib import Path
import numpy as np
from scipy.optimize import nnls
from src.pronunciation.calibration import FEATURES,VERSION,MODEL_ID,MODEL_REVISION,features

def records(path):
    return [json.loads(s) for s in Path(path).read_text(encoding="utf8").splitlines() if s.strip()]

def make(rows,split,kind):
    xs=[];ys=[];sp=[]
    for item in rows:
        if item["split"]!=split:continue
        d=item["result"];h=item["human"]
        if d.get("model")!=MODEL_ID or d.get("revision")!=MODEL_REVISION:continue
        if kind=="sentence":
            pairs=[(features(d),h["accuracy"])]
        else:
            ww=d.get("word_diagnostics") or [];hw=h["words"]
            # Don't accidentally align a skipped human word to another one.
            if len(ww)!=len(hw) or any(w["word"].lower()!=x["text"].lower() for w,x in zip(ww,hw)):continue
            pairs=[(features(d,w),x["accuracy"]) for w,x in zip(ww,hw)]
        for x,y in pairs:
            if x is None or y is None or not 0<=float(y)<=10:continue
            xs.append(x);ys.append(float(y)*10);sp.append(item["speaker"])
    return np.array(xs),np.array(ys),np.array(sp)

def fit(x,y,lam):
    mu=x.mean(0);sd=x.std(0);sd[sd<.04]=.04
    z=(x-mu)/sd;center=y.mean()
    # All features increase with acoustic goodness. Nonnegative coefficients
    # constrain the direction; standardization and ridge damp overfit.
    a=np.vstack((z,math.sqrt(lam)*np.eye(x.shape[1])))
    b=np.concatenate((y-center,np.zeros(x.shape[1])))
    weights=nnls(a,b)[0]/sd
    return float(center-mu@weights),weights

def pred(x,model):
    b,w=model
    return np.clip(np.minimum(b+x@w,100-70*(1-x[:,-1])),0,100)

def metrics(y,p):
    return {"n":len(y),"mae":round(float(np.abs(y-p).mean()),2),
        "rmse":round(float(np.sqrt(np.square(y-p).mean())),2),
        "pearson":round(float(np.corrcoef(y,p)[0,1]),3) if y.std()>1e-9 and p.std()>1e-9 else 0.}

def main():
    p=argparse.ArgumentParser();p.add_argument("data");p.add_argument("out");args=p.parse_args()
    rows=records(args.data);train={r["speaker"] for r in rows if r["split"]=="train"};test={r["speaker"] for r in rows if r["split"]=="test"}
    if train & test:raise ValueError("Speaker overlap")
    report={"version":VERSION,"contrast_guard":"100 - 70 * proportion of corroborated substitutions; explicit product safety cap validated on held-out corpus","features":FEATURES,"model":MODEL_ID,"revision":MODEL_REVISION,"dataset":"mispeech/speechocean762","source":"https://arxiv.org/abs/2104.01378","sampling":"stratified by corpus accuracy; 3 utterances/speaker max; official train/test speaker-disjoint","train_speakers":len(train),"test_speakers":len(test)}
    for kind in ("word","sentence"):
        x,y,g=make(rows,"train",kind);xt,yt,gt=make(rows,"test",kind)
        if len(x)<30 or len(xt)<20 or len(set(g))<8 or len(set(gt))<5:raise ValueError("Not enough pilot labels")
        speakers=sorted(set(g));random.Random(762).shuffle(speakers)
        # Choose penalty on train speakers only, then fit the entire train split.
        scores={}
        for lam in (1,5,20,80):
            errors=[]
            for fold in range(4):
                val=np.isin(g,speakers[fold::4]);mod=fit(x[~val],y[~val],lam)
                errors.extend(np.abs(y[val]-pred(x[val],mod)))
            scores[lam]=float(np.mean(errors))
        lam=min(scores,key=scores.get);model=fit(x,y,lam)
        actual=metrics(yt,pred(xt,model));baseline=metrics(yt,xt[:,0]*100)
        constant=metrics(yt,np.full(len(yt),y.mean()))
        good=actual["pearson"]>=.40 and actual["mae"]<constant["mae"] and actual["mae"]<=18
        report[kind]={"intercept":model[0],"weights":model[1].tolist(),"lambda":lam,"train_n":len(y),
          "test":actual,"strict_match_baseline":baseline,"mean_baseline":constant,"validated":good,
          "validation_rule":"pilot PCC >= .40, MAE <= 18, better MAE than training-mean baseline"}
    Path(args.out).parent.mkdir(parents=True,exist_ok=True)
    Path(args.out).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps({k:{s:report[k][s] for s in ("train_n","test","strict_match_baseline","mean_baseline","validated")} for k in ("word","sentence")},indent=2))
if __name__=="__main__":main()
