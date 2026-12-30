"""Preview-only smoke test on localhost and synthetic audio; no Chat posts."""
from pathlib import Path
from urllib.request import urlopen,Request
import json,re,subprocess,time

BASE="http://127.0.0.1:8000/api/robot/education/"
ARTIFACT=Path("data/reports/qa/alpha_mixed_english_word_retry_http_20261221.json")
def get(url):return json.loads(urlopen(url,timeout=10).read())
def invoke(data,retry=False):
 req=Request(BASE+"browser-transcript"+("?mode=english-word" if retry else ""),data=data,
             headers={"Content-Type":"application/x-alphamini-pcm"},method="POST")
 with urlopen(req,timeout=65) as response: return json.loads(response.read())
def pcm(wav):
 return subprocess.check_output(["ffmpeg","-v","error","-i",str(wav),"-f","s16le","-ac","1","-ar","32000","-"])
def main():
 history=get(BASE+"history?robot_id=web")
 root=Path(".runtime/mixed_retry_20261221")
 assert len(list(root.glob("*.wav")))==16,"Create local isolated English samples first"
 rows=[]
 for p in sorted(root.glob("*.wav")):
  voice,target=p.stem.split("-",1)
  start=time.monotonic()
  result=invoke(pcm(p),True)
  row=dict(voice=voice,expected=target,correct=(result["text"].strip().casefold()==target and result["review_required"]),
           text=result["text"],language=result["language"],seconds=round(time.monotonic()-start,3))
  rows.append(row); print(row,flush=True)
 holds=Path(".runtime/mixed_slot_holdout_20261221")
 controls=[]
 for name,target,data in [("silent_retry","",bytes(64000)),
                          ("vi_sentence_retry","",pcm(holds/"vi_painting.wav")),
                          ("original_natural_book","book",Path(".runtime/mixed_slot_20261221/natural_natural.pcm").read_bytes())]:
  result=invoke(data,name.endswith("retry"))
  text=result.get("text","")
  controls.append(dict(case=name,expected=target,decoded=text,review=result["review_required"],
       correct=(bool(re.search(r"(?<![a-z])"+re.escape(target)+r"(?![a-z])",text.casefold())) if target else not text) and result["review_required"]))
 summary=dict(hits=sum(x["correct"] for x in rows),total=len(rows),responses=rows,controls=controls,
              unchanged_history=history==get(BASE+"history?robot_id=web"),preview_health=get("http://127.0.0.1:8799/health"))
 ARTIFACT.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+chr(10),encoding="utf8")
 print("RESULT",summary["hits"],summary["total"],summary["unchanged_history"],flush=True)
 return 0 if summary["hits"]==summary["total"] and summary["unchanged_history"] and all(x["correct"] for x in controls) else 1

if __name__=="__main__":raise SystemExit(main())
