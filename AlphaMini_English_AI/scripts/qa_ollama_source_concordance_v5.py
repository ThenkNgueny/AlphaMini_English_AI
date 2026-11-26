"""Source-crosschecked, low-risk Ollama corrections for student QA.

Rechecks previously batched 774 model candidates with *one headword per prompt*.
Never promotes these annotations to Dataset, Canonical, RDF or human Gold.
Only an independently repeated printed Wordlist meaning in >=2 official
physical PDFs, plus a fresh model response that repeats that exact meaning,
can be offered as a learner-facing supplemental gloss.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import requests

from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, normalize_headword,
)
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss
from src.question_answering.unit_language_validation_v1 import accepted_ai_word_meaning

ROOT=Path(__file__).resolve().parents[1]
INPUT=ROOT/"data/working/vi_vocab_enrichment_v4/finalized_results.json"
MANIFEST=ROOT/"data/collections/official_sources.json"
OUT=ROOT/"data/working/qa_ollama_source_concordance_v5.json"
MODEL="qwen3:0.6b"
PDF_GRAPH="urn:alphamini:kb-v3:source:"


def sha_file(path: Path) -> str:
    digest=hashlib.sha256()
    with path.open("rb") as fp:
        for buf in iter(lambda:fp.read(1024*1024),b""):
            digest.update(buf)
    return digest.hexdigest()


def _clean(s):
    return unicodedata.normalize("NFC",str(s or "").strip().casefold()).strip(" ,;.")


def load_sources():
    books=json.loads(MANIFEST.read_text("utf8"))["sources"]
    index=defaultdict(list)
    for b in books:
        sha=b["source_sha256"]
        dataset=ROOT/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
        pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        if not dataset.is_file() or not pdf.is_file() or sha_file(pdf)!=sha:
            raise ValueError("Original PDF source integrity failed")
        data=json.loads(dataset.read_text("utf8"))
        if data.get("source_sha256")!=sha:
            raise ValueError("Dataset source identity mismatch")
        ds_sha=sha_file(dataset)
        for row in glossary_rows_for_term(data,None,grade=int(b["grade"]),volume=int(b["volume"])):
            word=normalize_headword(row.word)
            meaning=meaningful_gloss(row.meaning_ocr)
            head=next((block for typ,block,_ in row.parts if typ=="headword"),None)
            if not word or not head or not meaning:
                continue
            # Recheck original row in current Dataset, including real headword
            # and printed translation block, not a generated LLM translation.
            index[word].append({
                "source_sha256":sha,"dataset_sha256":ds_sha,
                "wordlist_page":int(row.page),
                "wordlist_block":head,
                "wordlist_headword":row.word,
                "meaning_vi":meaning,
            })
    return index


def candidate_index(sources, finalized):
    proposed={}
    for item in finalized:
        word=normalize_headword(item.get("word") or "")
        if not word or word in proposed or item.get("kind") not in ("ocr","missing"):
            continue
        group=defaultdict(list)
        for row in sources.get(word,[]):
            group[_clean(row["meaning_vi"])].append(row)
        valid=[]
        for meaning,proofs in group.items():
            unique={x["source_sha256"] for x in proofs}
            if len(unique)>=2 and meaning and len(meaning)>=2:
                # Printed Wordlist must have a dominant, non-ambiguous gloss.
                competing=[key for key,rows in group.items()
                           if key!=meaning and len({r["source_sha256"] for r in rows})>=2]
                if not competing:
                    valid.append((meaning,proofs))
        if len(valid)!=1:
            continue
        meaning,proofs=valid[0]
        # Stricter than alphabet matching: single-letter syllables, apparently
        # truncated OCR fragments and merged words cannot be printed confidently.
        if re.search(r"(?:^|\s)[a-zđ](?:$|\s)",meaning):
            continue
        if re.search(r"(?<![a-z])(?:[bcdfghjklmnpqrstvxđ]{3,})(?![a-z])",meaning):
            continue
        proposed[word]={"word":word,"meaning_vi":meaning,
                        "sources":sorted(proofs,key=lambda x:(x["source_sha256"],x["wordlist_page"]))}
    return proposed


def model_verify(word,meaning,*,timeout=30):
    prompt=(
        "Bạn là từ điển Anh-Việt. Chỉ dịch duy nhất từ tiếng Anh sau; "
        "trả lời nghĩa bằng tiếng Việt, không chép lại từ tiếng Anh.\n"
        "English word: "+word+"\nVietnamese translation:"
    )
    response=requests.post("http://127.0.0.1:11434/api/chat",json={
        "model":MODEL,"messages":[{"role":"user","content":prompt}],
        "stream":False,"think":False,"keep_alive":"1m",
        "options":{"temperature":0,"num_ctx":768,"num_predict":70}
    },timeout=timeout)
    response.raise_for_status()
    answer=str(response.json().get("message",{}).get("content") or "").strip()
    # Do not accept an echoed headword / arbitrary generated sentence.
    accepted=accepted_ai_word_meaning(word,answer)
    target=_clean(meaning)
    # Literal phrase comparison: no fuzzy semantic guesses.
    boundaries=r"(?<![a-zà-ỹđ])"+re.escape(target)+r"(?![a-zà-ỹđ])"
    confirmed=bool(accepted and re.search(boundaries,_clean(answer)))
    return {"model_output":answer[:240],"model_confirmed":confirmed}


def build(*,dry_run=False,limit=0):
    finalized=json.loads(INPUT.read_text("utf8"))["results"]
    source_index=load_sources()
    candidates=candidate_index(source_index,finalized)
    names=sorted(candidates)
    if limit:
        names=names[:limit]
    accepted=[]
    rejected=[]
    for i,word in enumerate(names,1):
        item=candidates[word]
        try:
            result=model_verify(word,item["meaning_vi"])
        except (requests.RequestException,ValueError) as exc:
            result={"model_output":"","model_confirmed":False,"error":str(exc)[:200]}
        out={**item,**result,"model":MODEL,"human_gold":False,
             "approval_status":"MACHINE_SOURCE_CORROBORATED_NOT_HUMAN_GOLD"}
        if result["model_confirmed"]:
            accepted.append(out)
        else:
            rejected.append({"word":word,"model_output":result["model_output"],
                             "reason":result.get("error") or "model_disagrees_with_source"})
        print("RECHECK",i,"/",len(names),word,
              "ACCEPT" if result["model_confirmed"] else "REJECT",
              repr(result["model_output"][:68]),flush=True)
    report={
        "schema_version":5,
        "status":"SOURCE_AND_SINGLE_WORD_LLM_RECHECK_NOT_HUMAN_GOLD",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "model":MODEL,
        "source_books_verified":len(json.loads(MANIFEST.read_text("utf8"))["sources"]),
        "candidate_count":len(candidates),
        "rechecked_count":len(names),
        "source_and_model_agreed":len(accepted),
        "not_admitted":len(rejected),
        "human_gold":False,
        "original_dataset_canonical_fuseki_unchanged":True,
        "items":accepted,
        "rejected":rejected,
    }
    if not dry_run and not limit:
        OUT.parent.mkdir(parents=True,exist_ok=True)
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile("w",encoding="utf8",delete=False,
                                dir=OUT.parent,suffix=".tmp") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2)
            temp=Path(stream.name)
        temp.replace(OUT)
        print("SAVED",OUT,flush=True)
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--limit",type=int,default=0)
    args=parser.parse_args()
    result=build(dry_run=args.dry_run,limit=args.limit)
    print("SUMMARY",result["candidate_count"],result["source_and_model_agreed"],result["not_admitted"])


if __name__=="__main__":
    main()
