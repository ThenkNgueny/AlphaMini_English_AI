"""Reconcile source-anchored OCR/missing Vietnamese meanings with LLM proposals.

The English headword and candidate Vietnamese meaning are two different
kinds of evidence. This script only produces QA-supplement working JSON:
never changes the printed PDF/OCR SourceBlock, Dataset, Canonical, Gold,
RDF or Fuseki. Human Gold remains independent and required for release.

All candidates originate in the model-data ledger, NOT per-Unit conditions.
"""
from __future__ import annotations

from collections import defaultdict, Counter
from datetime import datetime,timezone
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import unicodedata

from scripts.qa_ollama_source_concordance_v5 import ROOT, sha_file, PDF_GRAPH
from src.question_answering.source_glossary_v3 import glossary_rows_for_term, normalize_headword
from src.question_answering.unit_language_validation_v1 import fold_vi
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss

BASE=ROOT/"data/working/qa_llm_ocr_proposals_v6"
INVENTORY=ROOT/"data/working/vi_vocab_enrichment_v4/inventory.json"
FINAL=ROOT/"data/working/vi_vocab_enrichment_v4/finalized_results.json"
OUT=ROOT/"data/working/qa_ocr_missing_repaired_v6.json"
REVIEW=ROOT/"data/reports/qa/qa_ocr_missing_review_queue_v6.json"


def _text(value):
    return unicodedata.normalize("NFC",str(value or "").strip())


def _normal(word):
    return normalize_headword(_text(word))


def _fold_gloss(value):
    raw=re.sub(r"\s*\((?:\d{1,2}|n|v|adj|adv)\)\s*$","",_text(value),flags=re.I)
    return fold_vi(raw).strip(" ,;.()")


def _similar(a,b):
    x,y=_fold_gloss(a),_fold_gloss(b)
    if not x or not y:return 0.0
    return SequenceMatcher(None,x,y).ratio()


def candidate_index():
    """English→Vietnamese candidates; separate senses kept for same lemma."""
    choices=defaultdict(list)
    for path in sorted(BASE.glob("batch-*.json")):
        doc=json.loads(path.read_text("utf8"))
        assert doc["schema_version"]==6
        assert doc["mode"] in (
            "MODEL_SUGGESTED_OCR_LEXICAL_REPAIR_NOT_GOLD",
            "MODEL_SUGGESTED_MISSING_LEXICAL_MEANING_NOT_GOLD",
        )
        for item in doc["entries"]:
            name=_normal(item.get("english"))
            meaning=meaningful_gloss(item.get("vi"))
            if not name or not meaning or item.get("human_gold") is not False:
                continue
            if meaning not in choices[name]:
                choices[name].append(meaning)
    return choices


def source_data():
    books=json.loads((ROOT/"data/collections/official_sources.json").read_text("utf8"))["sources"]
    words=defaultdict(list)
    bybook={}
    for item in books:
        sha=item["source_sha256"]
        pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        ds=ROOT/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
        if not pdf.is_file() or sha_file(pdf)!=sha or not ds.is_file():
            raise ValueError("Official original PDF/source mismatch: "+sha)
        payload=json.loads(ds.read_text("utf8"))
        if payload.get("source_sha256")!=sha:
            raise ValueError("Dataset original SHA mismatch: "+sha)
        ds_hash=sha_file(ds)
        blocks={}
        for page in payload.get("pages",[]):
            num=page.get("page_number")
            for block in page.get("blocks") or []:
                if block.get("block_id"):
                    blocks[(num,block["block_id"])]=str(
                        block.get("normalized_text") or block.get("text") or "")
        bybook[sha]={"dataset_sha256":ds_hash,"blocks":blocks}
        for row in glossary_rows_for_term(payload,None,grade=int(item["grade"]),volume=int(item["volume"])):
            head=next((bid for typ,bid,_ in row.parts if typ=="headword"),"")
            if not head or not row.meaning_ocr:continue
            words[(sha,_normal(row.word))].append({
                "source_sha256":sha,"dataset_sha256":ds_hash,
                "wordlist_page":int(row.page),"wordlist_block":head,
                "wordlist_raw_meaning":str(row.meaning_ocr),
                "wordlist_headword":row.word,
            })
    return bybook,words,len(books)


def _pick_proposal(candidates,raw,threshold):
    matching=[(score,proposal) for proposal in candidates
              if (score:=_similar(raw,proposal))>=threshold]
    if not matching:return None,0.0,"model_candidate_not_close_to_printed_ocr"
    matching.sort(reverse=True)
    if len(matching)>1 and abs(matching[0][0]-matching[1][0])<.06:
        return None,0.0,"multiple_semantic_senses_ambiguous"
    return matching[0][1],matching[0][0],"source_correlated_model_meaning"


def _valid_evidence(row,bybook,words):
    sha=row["source_sha256"]
    cur=bybook.get(sha)
    if cur is None:return False
    block=cur["blocks"].get((int(row["source_page"]),str(row["source_block"])),"")
    en=_normal(row["word"])
    if not en or not re.search(r"(?<![a-z])"+re.escape(en)+r"(?![a-z])",block.casefold()):
        return False
    return True


def build():
    proposals=candidate_index()
    bybook,wordlists,book_count=source_data()
    inventory={row["request_id"]:row for row in json.loads(INVENTORY.read_text("utf8"))["items"]}
    machine=json.loads(FINAL.read_text("utf8"))["results"]
    accepted=[]; pending=[]; stats=Counter()
    for old in machine:
        row=inventory.get(old.get("request_id"))
        if not row:
            raise ValueError("Inventory/request mapping mismatch")
        kind=row["kind"]
        sha=row["source_sha256"]
        en=_normal(row["word"])
        choices=proposals.get(en,[])
        stats[(kind,"total")]+=1
        item={"request_id":row["request_id"],"kind":kind,
              "word":row["word"],"source_sha256":sha,"source_graph":PDF_GRAPH+sha,
              "grade":row["grade"],"volume":row["volume"],"unit":row["unit"],
              "unit_content_sha256":row["unit_content_sha256"],
              "source_page":row["source_page"],"source_block":row["source_block"],
              "raw_meaning_ocr":row.get("raw_meaning_ocr") or "",
              "original_ollama_draft":old.get("model_draft") or "",
              "human_gold":False,"model_origin":"GPT-6",
              "occurrences":row["occurrences"],
        }
        reason=""
        accepted_row=None
        if not choices:
            reason="no_clean_model_language_proposal"
        elif not _valid_evidence(row,bybook,wordlists):
            reason="source_headword_not_pinned_in_original_dataset"
        elif kind=="ocr":
            proof=[p for p in wordlists.get((sha,en),[])
                   if p["wordlist_page"]==row.get("wordlist_page")
                   and p["wordlist_block"]==row.get("wordlist_block")
                   and p["wordlist_raw_meaning"]==row.get("raw_meaning_ocr")]
            if len(proof)!=1:
                reason="source_wordlist_row_missing_or_ambiguous"
            else:
                # OCR may drop Vietnamese accents/letters. Require concrete
                # wordlist text similarity, not hallucinated semantic rewriting.
                translation,ratio,reason=_pick_proposal(
                    choices,row["raw_meaning_ocr"],.73
                )
                if translation:
                    accepted_row={**item,"meaning_vi":translation,
                        "confidence_heuristic":round(ratio,4),
                        "source_wordlist_evidence":proof,
                        "origin":"MODEL_ASSISTED_SAME_PDF_OCR_CORRECTION_NOT_GOLD",
                        "independent_human_approved":False,
                    }
        elif kind=="missing":
            refs=old.get("reference_candidates") or []
            anchors=[]
            for ref in refs:
                rsha=ref.get("source_sha256")
                anchors.extend([
                    x for x in wordlists.get((rsha,en),[])
                    if x["wordlist_page"]==ref.get("wordlist_page")
                    and x["wordlist_block"]==ref.get("wordlist_block")
                    and x["wordlist_raw_meaning"]==ref.get("raw_meaning_ocr")
                ])
            good=[]
            for anchor in anchors:
                trans,score,_=_pick_proposal(
                    choices,anchor["wordlist_raw_meaning"],.82
                )
                if trans:
                    good.append((trans,score,anchor))
            if good:
                # Cross-book single-gloss guessing can mix senses: 'like'
                # as a resemblance verb and a preference verb, or the month
                # 'May' versus modal 'may'. Require a same-book Wordlist
                # occurrence OR independently printed agreement across
                # two original source books, never just one foreign book.
                ref_books={x[2]["source_sha256"] for x in good}
                if sha not in ref_books and len(ref_books)<2:
                    good=[]
                    reason="one_crossbook_reference_not_sense_safe"
            if good:
                ranked=sorted(good,key=lambda x:x[1],reverse=True)
                best=ranked[0]
                # Do not guess between two different senses (even if each
                # is printed in a different grade's Wordlist).
                disagree=[x for x in ranked if x[0]!=best[0] and x[1]>=.82]
                if disagree:
                    reason="multiple_wordlist_senses_for_missing_word"
                else:
                    evidence=[r[2] for r in good if r[0]==best[0]]
                    accepted_row={**item,"meaning_vi":best[0],
                       "confidence_heuristic":round(best[1],4),
                       "source_wordlist_evidence":evidence,
                       "origin":"MODEL_ASSISTED_PRINTED_REFERENCE_WORDLIST_NOT_GOLD",
                       "independent_human_approved":False,
                    }
            if not accepted_row and not reason:
                reason="no_exact_source_wordlist_reference_for_missing_word"
        else:
            reason="unsupported_inventory_kind"
        if accepted_row:
            accepted.append(accepted_row)
            stats[(kind,"accepted")]+=1
        else:
            pending.append({**item,"status":"NEEDS_INDEPENDENT_REVIEW",
                            "reason":reason,"candidate_meanings":choices[:4]})
            stats[(kind,"pending")]+=1
    return {
        "schema_version":6,
        "status":"MODEL_OCR_AND_MISSING_SOURCE_CORROBORATED_QA_SHADOW_NOT_GOLD",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "official_original_pdfs_sha_verified":book_count,
        "model_candidates":sum(len(x) for x in proposals.values()),
        "source_request_count":len(machine),
        "accepted_count":len(accepted),
        "pending_count":len(pending),
        "by_kind":{f"{kind}_{field}":count for (kind,field),count in stats.items()},
        "human_gold":False,"production_modified":False,
        "items":accepted,"pending":pending,
    }


def save(report):
    from tempfile import NamedTemporaryFile
    for file,part in (
        (OUT,{k:v for k,v in report.items() if k!="pending"}),
        (REVIEW,{k:v for k,v in report.items() if k!="items"}),
    ):
        file.parent.mkdir(parents=True,exist_ok=True)
        with NamedTemporaryFile("w",encoding="utf8",delete=False,
                                dir=file.parent,suffix=".tmp") as stream:
            json.dump(part,stream,ensure_ascii=False,indent=2)
            temp=Path(stream.name)
        temp.replace(file)


if __name__=="__main__":
    result=build()
    save(result)
    print("OCR_MISSING_REPAIR",
          json.dumps({k:v for k,v in result.items() if k not in ("items","pending")},
                     ensure_ascii=False,indent=2))
    print("OVERLAY",OUT)
    print("REVIEW_QUEUE",REVIEW)
