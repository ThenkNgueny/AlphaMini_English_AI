"""Corpus-wide review queue for spacing variants, not a dictionary autocorrect."""
import json,re,sys,collections
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.question_answering.coursework_index_v1 import book_index,GRAPH
from src.question_answering.curriculum_sections_v1 import section_index
from src.question_answering.coursework_spacing_v1 import signature,corrections
ROOT=Path(__file__).resolve().parents[1]
def main():
    counts=[]; seen={}; variants=collections.defaultdict(lambda:collections.defaultdict(set)); pending=[]
    for f in sorted((ROOT/"data/working/unit_profiles_v1").iterdir()):
        fs=sorted(f.glob("unit-*.json"))
        if not fs:continue
        p=json.loads(fs[0].read_text(encoding="utf8"));sha=f.name;g=GRAPH+sha
        rows=book_index(g)["items"];regions=section_index(g)["regions"]
        blocks={}
        for r in rows:
            for b in r["instruction_blocks"]+r["content_blocks"]:blocks[b["block"]]=b["text"]
        for r in regions:
            for b in r["blocks"]:blocks[b["block"]]=b["text"]
        for bid,t in blocks.items():
            key=signature(t)
            if len(key)>=12 and re.search("[A-Za-z]",t):
                variants[key][t].add((sha,bid))
        seen[sha]=blocks
        counts.append(dict(grade=p["grade"],volume=p["volume"],blocks=len(blocks),tasks=len(rows),regions=len(regions)))
    for sha,blocks in seen.items():
        for bid,t in blocks.items():
            options=variants.get(signature(t),{})
            # Only insert whitespace; no change to letters, punctuation,
            # or pre-existing word boundaries. Require repeated attestation.
            def boundaries(s):
                j=0; out=set()
                for c in s:
                    if c.isspace():out.add(j)
                    else:j+=1
                return out
            current=boundaries(t)
            choices=[(v,refs) for v,refs in options.items() if current<boundaries(v) and len(refs)>=2]
            if len(choices)==1:
                v,refs=choices[0]
                if corrections({"graph":GRAPH+sha,"content_blocks":[{"block":bid,"text":t}]}):continue
                pending.append(dict(source_sha256=sha,block=bid,original=t,proposal=v,attestations=[dict(sha=s,block=b) for s,b in sorted(refs)[:8]],status="needs_visual_review"))
    report=dict(books=counts,total_blocks=sum(x["blocks"] for x in counts),candidate_count=len(pending),candidates=pending,
                note="Only recurring whitespace variants. Not exhaustive detection; candidates not automatically accepted.")
    p=ROOT/"data/reports/qa/coursework_spacing_audit_v1.json";p.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print("BOOKS",len(counts),"BLOCKS",report["total_blocks"],"REVIEW_CANDIDATES",len(pending),flush=True)
if __name__=="__main__":main()
