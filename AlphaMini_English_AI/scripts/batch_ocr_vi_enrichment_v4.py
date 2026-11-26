"""Process ALL currently unreviewed OCR glosses and missing Vietnamese meanings.

Source-driven inventory from all 170 Unit-profile learner answer lists; each
candidate is tied to immutable real SourceBlock in exact original SHA PDF.
Ollama results are machine PROPOSALS, never independently approved Gold.
Only close-to-OCR restorations pass the automatic similarity gate.

Usage:
 python -m scripts.batch_ocr_vi_enrichment_v4 --inventory
 python -u -m scripts.batch_ocr_vi_enrichment_v4 --run --batch-size 7
 python -m scripts.batch_ocr_vi_enrichment_v4 --publish-shadow
 python -m scripts.batch_ocr_vi_enrichment_v4 --report
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

import requests

from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_language_validation_v1 import (
    accepted_ai_word_meaning, accepted_word_meaning, fold_vi
)

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/working/vi_vocab_enrichment_v4"
REPORT = ROOT / "data/reports/qa/vi_vocab_enrichment_v4_summary.json"
INVENTORY = BASE / "inventory.json"
JOURNAL = BASE / "model_results.jsonl"
MODEL_ENDPOINT = "http://127.0.0.1:11434/api/chat"
SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
SOURCE_WORD = re.compile(r"(?<![A-Za-z]){}(?![A-Za-z])",re.I)
LINE = re.compile(r"(?m)^- \*\*(.+?)\*\* — (.+)$")


def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for buf in iter(lambda:stream.read(1024*1024),b""):
            h.update(buf)
    return h.hexdigest()


def write_atomic(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".pending-",suffix=".json",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as fh:
            json.dump(data,fh,ensure_ascii=False,indent=2)
            fh.write("\n")
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)


def _source_book_data(sha: str, cache: dict) -> dict:
    if sha in cache:return cache[sha]
    if not re.fullmatch(r"[a-f0-9]{64}",sha):
        raise ValueError("invalid source SHA")
    path=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
    dataset=ROOT/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
    if not path.is_file() or not dataset.is_file() or sha256(path)!=sha:
        raise ValueError("original PDF absent/mismatched")
    data=json.loads(dataset.read_text("utf8"))
    if data.get("source_sha256")!=sha:raise ValueError("dataset identity mismatch")
    blocks={
        (int(page["page_number"]),str(b.get("block_id"))):str(b.get("normalized_text") or b.get("text") or "")
        for page in data["pages"]
        for b in page.get("blocks",[])
        if b.get("block_id")
    }
    cache[sha]=blocks
    return blocks


def _word_source(item: dict, profile: dict, blocks: dict) -> dict | None:
    proof=item.get("source") or (item.get("evidence") or [None])[0] or {}
    graph=profile["source_graph"]
    if proof.get("graph")!=graph:return None
    try: page=int(proof["page"])
    except (ValueError,TypeError,KeyError):return None
    first=int(profile["pdf_pages"]["start"])
    stop=int(profile["pdf_pages"]["exclusive_end"])
    if not first<=page<stop:
        if item.get("wordlist_page")!=page:return None
    word=str(item.get("word") or "")
    pattern=r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])"
    text=blocks.get((page,proof.get("block"))) if proof.get("block") else None
    if text and re.search(pattern,text,re.I):
        return {"page":page,"block":proof["block"],"source_text":text[:500]}
    # Some profile vocabulary keywords were distilled from an entire Unit
    # text and have no individual SourceBlock. Re-anchor to an existing
    # verbatim source block in the SAME physical PDF and exact Unit bounds.
    # Do not invent a block ID; use shortest exact lexical evidence first.
    choices=[
        (int(pnum)!=page,
         not bool(re.fullmatch(r"[^A-Za-z]*"+re.escape(word)+r"[^A-Za-z]*",
                               source,re.I)),
         len(source),pnum,block,source)
        for (pnum,block),source in blocks.items()
        if first<=pnum<stop and re.search(pattern,source,re.I)
    ]
    if not choices:
        return None
    _,_,_,found_page,found_block,found_text=min(choices)
    return {"page":found_page,"block":found_block,
            "source_text":found_text[:500],"reanchored":True}


def _context(profile: dict, word: str) -> str:
    pattern=r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])"
    for ex in profile.get("language_examples",[]):
        text=str(ex.get("text") or "")
        if ex.get("evidence") and re.search(pattern,text,re.I):
            return text[:180]
    return ""


def build_inventory() -> dict:
    source_cache={}
    records=[]
    skipped=[]
    grades=Counter()
    for profile_path in sorted((ROOT/"data/working/unit_profiles_v1").glob("*/unit-*.json")):
        profile=json.loads(profile_path.read_text("utf8"))
        sha=profile["source_graph"].rsplit(":",1)[-1]
        if profile["source_graph"]!=SOURCE_PREFIX+sha:
            raise ValueError("invalid source graph in "+str(profile_path))
        blocks=_source_book_data(sha,source_cache)
        answer,_=render_unit_profile_compact(profile,use_model=False)
        lines=answer.split("**Từ vựng trong Unit:**\n",1)
        if len(lines)!=2:continue
        section=lines[1].split("**Mẫu câu trong Unit:**",1)[0]
        names=dict(LINE.findall(section))
        candidates=unit_vocabulary_candidates(profile,maximum=35)
        by_word={x["word"].casefold():x for x in candidates}
        glossary=book_wordlist_meanings(profile,candidates)
        for word,value in names.items():
            kind=("ocr" if "OCR Wordlist, cần kiểm tra chính tả" in value
                  else "missing" if "chưa xác minh được nghĩa tiếng Việt" in value
                  else None)
            if kind is None:continue
            item=by_word.get(word.casefold())
            if not item:
                skipped.append({"grade":profile["grade"],"unit":profile["unit"],"word":word,"reason":"not_in_unit_candidates"})
                continue
            source=_word_source(item,profile,blocks)
            if source is None:
                skipped.append({"grade":profile["grade"],"unit":profile["unit"],"word":word,"reason":"source_block_mismatch"})
                continue
            wordlist=glossary.get(word.casefold()) or {}
            if kind=="ocr" and wordlist.get("status")!="unreviewed_wordlist_ocr":
                skipped.append({"grade":profile["grade"],"unit":profile["unit"],"word":word,"reason":"missing_wordlist_anchor"})
                continue
            raw=wordlist.get("meaning_vi") if kind=="ocr" else ""
            context=_context(profile,word)
            record={
                "kind":kind,"grade":int(profile["grade"]),"volume":int(profile["volume"]),
                "unit":int(profile["unit"]),"unit_title":profile["title"],
                "source_sha256":sha,"source_graph":profile["source_graph"],
                "unit_content_sha256":profile.get("content_sha256"),
                "word":word,"raw_meaning_ocr":raw or "",
                "wordlist_page":wordlist.get("wordlist_page"),
                "wordlist_block":wordlist.get("wordlist_block"),
                "wordlist_headword":wordlist.get("wordlist_headword"),
                "source_page":source["page"],"source_block":source["block"],
                "source_text":source["source_text"],"context_sentence":context,
                "printed_pdf_sha_verified":True,
            }
            # A Wordlist headword can recur in many Unit questions: generate
            # ONE OCR restoration per same physical Wordlist row.
            ident=(
                (kind,sha,wordlist.get("wordlist_block"),raw) if kind=="ocr"
                else (kind,sha,profile["unit"],word.casefold(),source["block"])
            )
            record["request_id"]=hashlib.sha256(json.dumps(ident,ensure_ascii=False).encode("utf8")).hexdigest()[:20]
            records.append(record)
            grades[profile["grade"]]+=1
    unique={}
    for row in records:
        if row["request_id"] not in unique:unique[row["request_id"]]={
            **row,"occurrences":[{"grade":row["grade"],"volume":row["volume"],
                                   "unit":row["unit"],"source_page":row["source_page"],
                                   "source_block":row["source_block"],
                                   "unit_content_sha256":row["unit_content_sha256"]}]
        }
        else:
            unique[row["request_id"]]["occurrences"].append({
                "grade":row["grade"],"volume":row["volume"],"unit":row["unit"],
                "source_page":row["source_page"],"source_block":row["source_block"],
                "unit_content_sha256":row["unit_content_sha256"]})
    return {
        "schema_version":4,"status":"SHA_AND_DATASET_SOURCE_ANCHORED_INVENTORY",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "profiles":len(list((ROOT/"data/working/unit_profiles_v1").glob("*/unit-*.json"))),
        "original_pdfs_sha_verified":len(source_cache),
        "eligible_occurrences":len(records),
        "eligible_by_kind":dict(Counter(row["kind"] for row in records)),
        "deduplicated_requests":len(unique),
        "deduplicated_by_kind":dict(Counter(row["kind"] for row in unique.values())),
        "excluded":skipped,"items":list(unique.values())
    }


def load_results() -> dict[str,dict]:
    result={}
    if JOURNAL.is_file():
        for line in JOURNAL.read_text("utf8").splitlines():
            try:
                item=json.loads(line)
                if item.get("request_id"):result[item["request_id"]]=item
            except (ValueError,TypeError):pass
    return result


def _quality(item:dict, response:str) -> dict:
    meaning=str(response or "").strip().strip('"\'')
    raw=str(item.get("raw_meaning_ocr") or "")
    word=item["word"]
    common={
        "request_id":item["request_id"],"kind":item["kind"],"word":word,
        "source_sha256":item["source_sha256"],
        "source_page":item["source_page"],"source_block":item["source_block"],
        "wordlist_page":item.get("wordlist_page"),"wordlist_block":item.get("wordlist_block"),
        "raw_meaning_ocr":raw,"model_draft":meaning[:180],
        "meaning_vi":"","confidence":0.0,
        "independent_human_gold":False,"review_status":"PENDING_HUMAN_REVIEW",
        "used_as_verified_source_fact":False,
        "reason":""
    }
    if not meaning or len(meaning)>95 or any(ch in meaning for ch in "\n\r<>"):
        return {**common,"decision":"REJECTED","reason":"empty_or_malformed"}
    if item["kind"]=="ocr":
        accepted=accepted_word_meaning(raw,meaning)
        if accepted is None:
            return {**common,"decision":"REVIEW_REQUIRED","reason":"ocr_semantic_drift_or_unclear"}
        original_fold=fold_vi(raw)
        new_fold=fold_vi(meaning)
        ratio=SequenceMatcher(None,original_fold,new_fold).ratio()
        # Accent-only restoration has strongest machine support. Short
        # garbled OCR cannot be elevated by arbitrary model guessing.
        if original_fold==new_fold:
            score=.9
            decision="AUTO_CANDIDATE_SOURCE_OCR_MATCH"
        elif len(original_fold)>=6 and ratio>=.92:
            score=.77
            decision="AUTO_CANDIDATE_MINOR_OCR_FIX"
        else:
            score=.55
            decision="REVIEW_REQUIRED"
        return {**common,"meaning_vi":meaning,"confidence":score,
                "decision":decision,"reason":"same_wordlist_ocr_near_match"}
    accepted=accepted_ai_word_meaning(word,meaning)
    if accepted is None:
        return {**common,"decision":"REVIEW_REQUIRED","reason":"unsafe_or_not_vietnamese"}
    # No Wordlist means lexical meaning is a MODEL PROPOSAL, even if fluent.
    return {**common,"meaning_vi":meaning,"confidence":.35,
            "decision":"AI_TRANSLATION_UNVERIFIED","reason":"no_printed_wordlist_meaning"}


def _ask_batch(items:list[dict],model:str,timeout:float) -> dict[str,str]:
    instructions=(
        "Bạn dịch cụm tiếng Anh sang nghĩa tiếng Việt tự nhiên, giữ đúng ngữ cảnh. "
        "Nếu operation=restore, nghĩa OCR là văn bản in sách bị mất dấu/chữ; "
        "chỉ bổ sung dấu và chữ thiếu, không thay nghĩa. "
        "Nếu operation=translate, dịch thông dụng theo câu ngữ cảnh (nếu có). "
        "Giữ nguyên id. Với tên riêng hoặc từ vô nghĩa, ghi chuỗi rỗng. "
        "Chỉ xuất JSON object có khóa items là danh sách {id,meaning_vi}. "
        "Ví dụ minh họa thuần ngôn ngữ, KHÔNG liên quan bài học: "
        "garden + 'lam vuon' => 'làm vườn'; hello => 'xin chào'. "
        "Không thêm tiếng Anh, phiên âm IPA hoặc câu giải thích."
    )
    payload=[{"id":x["request_id"],
              "word":x["word"],"operation":"restore" if x["kind"]=="ocr" else "translate",
              "raw_ocr_vi":x["raw_meaning_ocr"],
              "unit_title":x["unit_title"][:80],
              "example":x["context_sentence"][:140]} for x in items]
    answer=requests.post(MODEL_ENDPOINT,json={
        "model":model,"stream":False,"think":False,"format":"json",
        "keep_alive":"15m","options":{"temperature":0,"num_ctx":4096,"num_predict":750},
        "messages":[
            {"role":"system","content":instructions},
            {"role":"user","content":json.dumps({"items":payload},ensure_ascii=False)}
        ]
    },timeout=timeout)
    answer.raise_for_status()
    content=(answer.json().get("message") or {}).get("content") or "{}"
    parsed=json.loads(content)
    entries=parsed.get("items") if isinstance(parsed,dict) else []
    if not isinstance(entries,list):return {}
    allow={x["request_id"] for x in items}
    return {
        str(row["id"]):str(row.get("meaning_vi") or "").strip()
        for row in entries if isinstance(row,dict) and str(row.get("id")) in allow
    }


def run_batches(*,model:str,chunk_size:int=7,timeout:int=95,max_batches:int=0) -> dict:
    inventory=json.loads(INVENTORY.read_text("utf8"))
    if chunk_size<1 or chunk_size>12:raise ValueError("bad batch size")
    completed=load_results()
    # Results are bound to a specific model, not just the word/SourceBlock.
    # A later stronger installed Ollama model must be able to reprocess ALL
    # items without deleting the original audit journal or reusing poor 0.6b
    # output. The append-only journal retains both attempts; latest wins.
    todo=[
        x for x in inventory["items"]
        if x["request_id"] not in completed or
           completed[x["request_id"]].get("model") != model
    ]
    grouped=[todo[i:i+chunk_size] for i in range(0,len(todo),chunk_size)]
    if max_batches:grouped=grouped[:max_batches]
    JOURNAL.parent.mkdir(parents=True,exist_ok=True)
    start=time.time()
    for n,group in enumerate(grouped,1):
        try:
            proposed=_ask_batch(group,model,timeout)
            error=""
        except (ValueError,requests.RequestException) as exc:
            proposed={}
            error=type(exc).__name__
        results=[]
        for item in group:
            result=_quality(item,proposed.get(item["request_id"],""))
            result["model"]=model
            result["model_attempted"]=True
            result["model_error"]=error
            result["created_utc"]=datetime.now(timezone.utc).isoformat()
            results.append(result)
        with JOURNAL.open("a",encoding="utf8") as fh:
            for result in results:fh.write(json.dumps(result,ensure_ascii=False)+"\n")
            fh.flush()
        completed.update({x["request_id"]:x for x in results})
        if n==1 or n%10==0 or n==len(grouped):
            status=Counter(x["decision"] for x in completed.values())
            print("PROGRESS",n,"/",len(grouped),"COMPLETED",len(completed),
                  "OF",inventory["deduplicated_requests"],"DECISIONS",dict(status),
                  "SECONDS",round(time.time()-start,1),flush=True)
    return summarize(write=True)


def _report(inventory:dict,results:dict) -> dict:
    requested={x["request_id"]:x for x in inventory["items"]}
    per_kind=Counter()
    decision=Counter()
    for rid,result in results.items():
        if rid in requested:
            decision[result["decision"]]+=1
            per_kind[(requested[rid]["kind"],result["decision"])]+=1
    return {
        "schema_version":4,"status":"BATCH_PROCESSED_SHADOW_NO_GOLD",
        "updated_utc":datetime.now(timezone.utc).isoformat(),
        "original_pdfs_sha_verified":inventory["original_pdfs_sha_verified"],
        "profiles":inventory["profiles"],
        "eligible_occurrences":inventory["eligible_occurrences"],
        "eligible_by_kind":inventory["eligible_by_kind"],
        "source_excluded":len(inventory["excluded"]),
        "unique_requests":len(requested),
        "attempted_requests":sum(1 for rid in results if rid in requested),
        "remaining_requests":len(requested)-sum(1 for rid in results if rid in requested),
        "decision_counts":dict(decision),
        "by_kind_decision":{"|".join(k):v for k,v in per_kind.items()},
        "human_approved_gold":0,
        "pending_human_review":sum(1 for rid in results if rid in requested),
        "CER":None,"WER":None,
        "note":"Model outputs are unverified machine translations; only close-to-OCR matches can be displayed with provenance warning. No PDF, Dataset, Canonical or Fuseki changed."
    }


def summarize(*,write:bool=False) -> dict:
    inventory=json.loads(INVENTORY.read_text("utf8"))
    results=load_results()
    report=_report(inventory,results)
    if write:write_atomic(REPORT,report)
    return report


def shadow_publish() -> dict:
    inventory=json.loads(INVENTORY.read_text("utf8"))
    finalized_file=BASE/"finalized_results.json"
    if not finalized_file.is_file():
        raise RuntimeError("Run scripts.finalize_vi_vocab_enrichment_v4 first")
    final=json.loads(finalized_file.read_text("utf8"))
    results={x["request_id"]:x for x in final["results"]}
    by_sha=defaultdict(list)
    exported=0
    for item in inventory["items"]:
        response=results.get(item["request_id"])
        if response is None or not response.get("meaning_vi"):continue
        if response["decision"] not in {
            "AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD",
            "CROSSBOOK_WORDLIST_SUPPORTED_AI_DRAFT",
        }:continue
        exported+=1
        by_sha[item["source_sha256"]].append({
            **{k:item[k] for k in ("request_id","kind","word","source_sha256",
               "source_graph","source_page","source_block","wordlist_page",
               "wordlist_block","raw_meaning_ocr","unit","volume","grade",
               "unit_content_sha256")},
            "meaning_vi":response["meaning_vi"],"confidence":response["confidence"],
            "decision":response["decision"],"review_status":"AI_UNREVIEWED",
            "human_gold":False,"model":response["model"],
            "crossbook_evidence":response.get("crossbook_evidence",[]),
            "pdf_visual_evidence":response.get("pdf_visual_evidence"),
            "pdf_visual_sha256":response.get("pdf_visual_sha256"),
            "occurrences":item["occurrences"],
        })
    for sha,rows in by_sha.items():
        out=BASE/"books"/(sha+".json")
        write_atomic(out,{
            "schema_version":4,"source_sha256":sha,
            "status":"LLM_VI_LEXICAL_SHADOW_NOT_GOLD",
            "items":rows,
        })
    summary=json.loads(REPORT.read_text("utf8"))
    summary["shadow_exported_unique"]=exported
    summary["shadow_books"]=len(by_sha)
    write_atomic(REPORT,summary)
    print("SHADOW_EXPORTED",exported,"SOURCE_BOOKS",len(by_sha),flush=True)
    return summary


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory",action="store_true")
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--publish-shadow",action="store_true")
    parser.add_argument("--report",action="store_true")
    parser.add_argument("--batch-size",type=int,default=7)
    parser.add_argument("--max-batches",type=int,default=0)
    parser.add_argument("--timeout",type=int,default=95)
    parser.add_argument("--model",default=os.environ.get("ALPHAMINI_UNIT_LANGUAGE_MODEL","qwen3:0.6b"))
    args=parser.parse_args()
    if args.inventory:
        inv=build_inventory()
        write_atomic(INVENTORY,inv)
        print("INVENTORY",inv["eligible_by_kind"],"OCCURRENCES",
              inv["eligible_occurrences"],"UNIQUE",inv["deduplicated_requests"],
              "EXCLUDED",len(inv["excluded"]),"SOURCES",inv["original_pdfs_sha_verified"],flush=True)
    if args.run:
        print("RUN",run_batches(model=args.model,chunk_size=args.batch_size,
                                timeout=args.timeout,max_batches=args.max_batches),flush=True)
    if args.publish_shadow:shadow_publish()
    if args.report:print("SUMMARY",summarize(write=True),flush=True)


if __name__=="__main__":
    main()
