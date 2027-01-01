"""Small speaker-disjoint SpeechOcean762 benchmark (Zhang et al., Interspeech 2021, CC BY 4.0).
Audio is fetched in memory from the public corpus, not from students, and only
derived features/ratings are saved. One local service request at a time.
"""
import argparse, collections, json, random, re, time
from pathlib import Path
import requests

DATASET="mispeech/speechocean762"
ROWS="https://datasets-server.huggingface.co/rows"
LOCAL="http://127.0.0.1:8801/api/assess"
OUT=Path(".runtime/pronunciation/calibration")
SESSION=requests.Session()

def get_rows(split,n):
    rng=random.Random(762 if split=="train" else 763)
    pool=[]
    # Spread across speakers, not a single contiguous group. Official splits
    # are speaker-disjoint; cap per-speaker utterances before fitting.
    for offset in range(0,2500,300):
        response=SESSION.get(ROWS,params=dict(dataset=DATASET,config="default",split=split,offset=offset,length=80),timeout=30)
        response.raise_for_status()
        for item in response.json()["rows"]:
            row=item["row"]; text=row["text"].strip()
            if not row.get("audio") or not 1<=len(text.split())<=12 or len(text)>160: continue
            if not re.fullmatch(r"[A-Za-z .!?,';:\-()]+",text):continue
            pool.append((item["row_idx"],row))
    bins=collections.defaultdict(list)
    for item in pool: bins[min(10,max(0,int(item[1]["accuracy"])))].append(item)
    for values in bins.values():rng.shuffle(values)
    chosen=[]; counts=collections.Counter()
    # Round-robin across scores (range coverage is intentional, not a
    # representative-population sample), then cap speaker overlap.
    while len(chosen)<n:
        changed=False
        for score in sorted(bins):
            while bins[score]:
                item=bins[score].pop(); speaker=item[1]["speaker"]
                if counts[speaker]>=3:continue
                counts[speaker]+=1;chosen.append(item);changed=True;break
            if len(chosen)>=n:break
        if not changed:break
    rng.shuffle(chosen)
    return chosen

def evaluate(split,i,row):
    audio=SESSION.get(row["audio"][0]["src"],timeout=30)
    audio.raise_for_status()
    if len(audio.content)>4_000_000 or audio.content[:4]!=b"RIFF":raise ValueError("unsupported corpus audio")
    inp={"word":row["text"]}
    for attempt in range(3):
        res=SESSION.post(LOCAL,data=inp,files={"audio":("corpus.wav",audio.content,"audio/wav")},timeout=90)
        if res.status_code==503:time.sleep(2+attempt);continue
        if res.status_code==422 and isinstance(res.json().get("detail"),dict) and res.json()["detail"].get("variants"):
            inp["variant"]="0";continue
        break
    res.raise_for_status()
    d=res.json()
    return {"split":split,"row":i,"speaker":row["speaker"],"text":row["text"],
            "human":{"accuracy":row["accuracy"],"completeness":row["completeness"],"fluency":row["fluency"],"prosody":row["prosodic"],"total":row["total"],"words":row["words"]},
            "result":{k:d.get(k) for k in ("reference","audio","phone_alignment","candidate_errors","word_diagnostics","phone_error_rate","raw_phone_error_rate","mean_raw_gop_margin","unmapped_token_count","evidence_status","elapsed_s","model","revision")}}

def main():
    p=argparse.ArgumentParser();p.add_argument("--train",type=int,default=72);p.add_argument("--test",type=int,default=48);p.add_argument("--out",default="baseline-v1.jsonl");p.add_argument("--sleep",type=float,default=0.45); args=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True);dest=OUT/args.out
    done=set()
    if dest.exists():
        for line in dest.read_text(encoding="utf8").splitlines():
            j=json.loads(line);done.add((j["split"],j["row"]))
    with dest.open("a",encoding="utf8") as f:
        for split,n in (("train",args.train),("test",args.test)):
            count=0
            for i,row in get_rows(split,n):
                if (split,i) in done:continue
                try:
                    data=evaluate(split,i,row)
                    f.write(json.dumps(data,ensure_ascii=False)+"\n"); f.flush();count+=1
                    print(f"{split} row={i} success={count} score={row['accuracy']} runtime={data['result']['elapsed_s']}",flush=True)
                except Exception as exc:print(f"{split} row={i} skipped {type(exc).__name__}: {str(exc)[:100]}",flush=True)
                time.sleep(args.sleep)
    print("BENCHMARK_FINISHED",flush=True)
if __name__=="__main__": main()
