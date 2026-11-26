"""Finish source-anchored *QA-selected* vocabulary meanings without Gold fabrication.

One model proposal dictionary (data file) is turned into instance-specific
facts only after validating current SHA-pinned PDF/Dataset + source Unit
profile + original SourceBlock + optional entire example sentence. The
source word itself is sourced; Vietnamese definitions remain model proposals.
OCR English headword presentation corrections require saved PDF image proof.
Never edits original PDF, Dataset, Canonical, RDF, Fuseki or independent Gold.
"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter

from scripts.qa_ollama_source_concordance_v5 import ROOT,PDF_GRAPH
from scripts.repair_ocr_missing_glosses_v6 import source_data
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss
from src.question_answering.unit_lexical_corroboration_v5 import _contains_headword
from src.question_answering.source_glossary_v3 import normalize_headword

INPUT=ROOT/"data/reports/qa/qa_missing_selected_words_current_v8.json"
PROPOSALS=ROOT/"data/working/qa_remaining_model_lexical_proposals_v8.json"
PROFILE_DIR=ROOT/"data/working/unit_profiles_v1"
OUT=ROOT/"data/working/qa_selected_100pct_source_pinned_v8.json"
VISUAL_ROOT=ROOT/"data/reports/qa/qa_ocr_headword_visual_v8"


def _sha(path:Path)->str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def _origin_evidence(raw,p,blocks):
    source=raw["source"]
    word=raw["word"]
    try:
        page=int(source["page"])
        block=str(source["block"])
    except (TypeError,ValueError,KeyError):
        return False
    graph=source.get("graph")
    if graph!=p.get("source_graph"):
        return False
    if not _contains_headword(blocks.get((page,block),""),word):
        return False
    from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
    # Selection can come from authentic Unit examples OR printed Wordlist,
    # not solely profile.vocabulary (the latter intentionally omits many
    # same-Unit examples and supplemental printed Wordlist entries).
    selected=unit_vocabulary_candidates(p,maximum=12)
    selected_current=any(
        str(r.get("word") or "").casefold()==word.casefold()
        and (r.get("source") or {}).get("graph")==graph
        and (r.get("source") or {}).get("page")==page
        and (r.get("source") or {}).get("block")==block
        for r in selected
    )
    # The renderer also picks extra authentic sentence-driven terms beyond
    # its capped first-page lexical sampler. Check those examples by exact
    # SourceBlock rather than dropping them to satisfy only the sampler.
    example_source=any(
        _contains_headword(x.get("text") or "",word)
        and any((e.get("graph"),e.get("page"),e.get("block"))==
                (graph,page,block) for e in x.get("evidence") or [])
        for x in p.get("language_examples") or []
    )
    if not (selected_current or example_source):
        return False
    return True


def _choose_gloss(row,p,pro):
    word=row["word"].casefold()
    meaning=pro["raw_senses"].get(word)
    examples=tuple(str(x.get("text") or "") for x in
                   p.get("language_examples") or [] if x.get("evidence"))
    match_context=""
    for rule in pro.get("context_overrides") or []:
        pattern=rule.get("contextContains")
        if (pattern and rule.get("word","").casefold()==word
                and any(pattern.casefold() in x.casefold() and
                        _contains_headword(x,row["word"]) for x in examples)):
            meaning=rule["meaning_vi"]
            match_context=next(x for x in examples
                               if pattern.casefold() in x.casefold() and
                               _contains_headword(x,row["word"]))
            break
    if not meaningful_gloss(meaning):
        return None,None
    if not match_context:
        match_context=next((x for x in examples
                            if _contains_headword(x,row["word"])),"")
    return meaning,match_context


def build():
    gaps=json.loads(INPUT.read_text("utf8"))["items"]
    pro=json.loads(PROPOSALS.read_text("utf8"))
    if (pro.get("schema_version")!=8 or pro.get("independent_human_gold") is not False
        or pro.get("status")!="GPT6_VI_LEXICAL_PROPOSALS_SOURCE_TO_BE_VERIFIED_NOT_HUMAN_GOLD"):
        raise ValueError("Untrusted candidate glossary schema")
    verified,_,book_count=source_data()
    profiles={}
    for file in PROFILE_DIR.glob("*/unit-*.json"):
        p=json.loads(file.read_text("utf8"))
        key=(p["source_graph"],p["grade"],p["volume"],p["unit"])
        profiles[key]=p
    done=[];pending=[];stats=Counter()
    for row in gaps:
        word=str(row["word"] or "")
        evidence=row["source"]
        graph=evidence.get("graph") or ""
        sha=graph.removeprefix(PDF_GRAPH)
        key=(graph,int(row["grade"]),int(row["volume"]),int(row["unit"]))
        p=profiles.get(key)
        reason=""
        if sha not in verified or p is None:
            reason="source_not_official_or_unit_missing"
        else:
            # Some legacy source samplers copied the Unit's first page into
            # a later sentence's source pointer, while the immutable Block ID
            # still correctly encodes its physical PDF page. Reconcile only
            # against an *existing* Dataset block with the same exact ID and
            # Unit-page scope, never invent a page.
            source=row.get("source") or {}
            original=int(source.get("page") or -1)
            candidate=(original,str(source.get("block") or ""))
            if not candidate[1]:
                # Legacy upper-grade lexical sampler has placeholders
                # source={graph,start-page} with no Block ID. Recover the
                # original full sentence and *real* evidence from this
                # exact current Unit profile, never from a guessed page.
                possible=[]
                for example in p.get("language_examples") or []:
                    if not _contains_headword(example.get("text") or "",row["word"]):
                        continue
                    for ref in example.get("evidence") or []:
                        try:
                            physical=int(ref["page"]);ref_block=str(ref["block"])
                        except (KeyError,TypeError,ValueError):
                            continue
                        if ref.get("graph")!=source.get("graph"):
                            continue
                        if not _contains_headword(
                                verified[sha]["blocks"].get((physical,ref_block),""),
                                row["word"]):
                            continue
                        possible.append((physical,ref_block))
                if possible:
                    phys,bid=possible[0]
                    row={**row,"source":{**source,"page":phys,"block":bid},
                         "original_reported_page":original,
                         "source_recovery":"UNIT_EXAMPLE_EXACT_SOURCE_BLOCK"}
                    source=row["source"];candidate=(phys,bid)
            if candidate not in verified[sha]["blocks"]:
                matched=re.search(r"-p(\d+)-b\d+$",candidate[1])
                actual=int(matched.group(1)) if matched else -1
                scope=p.get("pdf_pages") or {}
                if (int(scope.get("start") or -1)<=actual<
                    int(scope.get("exclusive_end") or -1)
                    and (actual,candidate[1]) in verified[sha]["blocks"]):
                    row={**row,"source":{**source,"page":actual},
                         "original_reported_page":original}
            if not _origin_evidence(row,p,verified[sha]["blocks"]):
                reason="headword_not_in_current_unit_source_block"
            else:
                meaning,context=_choose_gloss(row,p,pro)
            if not meaning:
                reason="no_valid_model_vietnamese_candidate"
        if reason:
            pending.append({"row":row,"reason":reason});stats[reason]+=1
            continue
        # Row source may have been recovered from an authentic example
        # after the initial audit snapshot. Persist the corrected physical
        # SourceBlock rather than the stale/empty initial source pointer.
        evidence=row["source"]
        item={
            "source_sha256":sha,"source_graph":graph,"grade":p["grade"],
            "volume":p["volume"],"unit":p["unit"],
            "unit_content_sha256":p["content_sha256"],
            "dataset_snapshot_sha256":verified[sha]["dataset_sha256"],
            "word":word,"meaning_vi":meaning,
            "display_word":pro["headword_display_corrections"].get(word.casefold(),word),
            "source_page":int(evidence["page"]),"source_block":evidence["block"],
            "context_sentence":context or "",
            "context_sentence_sha256":hashlib.sha256(context.encode("utf8")).hexdigest() if context else "",
            "origin":"MODEL_SUGGESTED_LEXICAL_GLOSS_AND_ORIGINAL_PDF_ANCHORED_NOT_GOLD",
            "independent_human_gold":False,"model_only":True,
            "headword_ocr_correction":False,
            "photo_evidence_path":"","photo_evidence_sha256":"",
        }
        if item["display_word"]!=word:
            expected=VISUAL_ROOT/(f"g{row['grade']}_{word.replace(' ','_')}.png")
            wide=expected.with_name(expected.stem+"_wide.png")
            image=wide if wide.is_file() else expected
            if not image.is_file():
                pending.append({"row":row,"reason":"original_pdf_visual_evidence_missing_for_ocr_spelling_correction"})
                stats["original_pdf_visual_evidence_missing_for_ocr_spelling_correction"]+=1
                continue
            same_page_blocks=(
                text for (pg,b),text in verified[sha]["blocks"].items()
                if pg==int(evidence["page"]))
            print_source=any(_contains_headword(text,item["display_word"]) for
                             text in same_page_blocks)
            item.update({"headword_ocr_correction":True,
                         "photo_evidence_path":str(image.relative_to(ROOT)).replace("\\","/"),
                         "photo_evidence_sha256":_sha(image),
                         "corrected_headword_in_pdf_dataset_page":print_source,
                         "machine_visual_status":"REVIEWABLE_PDF_IMAGE_NOT_INDEPENDENT_GOLD"})
        done.append(item)
        stats["model_gloss_with_context" if context else "model_gloss_source_headword_only"]+=1
    return {
        "schema_version":8,"status":"QA_SELECTED_GLOSS_COVERAGE_SOURCE_BOUNDED_MACHINE_ONLY",
        "built_at_utc":datetime.now(timezone.utc).isoformat(),
        "official_pdfs_sha_verified":book_count,"unit_profiles":len(profiles),
        "source_selected_missing_total":len(gaps),
        "model_candidates_validated":len(done),"pending_count":len(pending),
        "kinds":dict(stats),"human_gold":False,
        "source_files_modified":False,
        "items":done,"pending":pending,
    }


def main():
    obj=build()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(OUT)
    print("MODEL_V8",json.dumps({k:v for k,v in obj.items()
                                if k not in ("items","pending")},ensure_ascii=False))
    for row in obj["pending"][:30]:
        print("PENDING",row["row"]["grade"],row["row"]["unit"],
              row["row"]["word"],row["reason"])
    print("LEDGER",OUT)


if __name__=="__main__":
    main()
