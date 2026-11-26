"""Full-source lexical ambiguity and WordSense evidence review queues.

Cross-grade equality of spelling is evidence of shared LexicalForm only.
No part of this script asserts equal meanings, POS, gloss, owl:sameAs or
WordSense. Conservatively extracts printed '(n)/(v)/(adj)/(adv)' snippets
into a review-only queue, including raw text and physical SourceBlock.
"""
from collections import Counter
import json
from pathlib import Path
import re

from src.ingestion.grade_collections import build_collections
from src.mapping.corpus_lexical_links_v3 import extract_forms,normalize_form

ROOT=Path("data/reports/lexical_review_v4")
POS = re.compile(r"\(\s*(n|v|adj|adv|prep|pron|conj)\s*\)",re.I)


def audit():
    ROOT.mkdir(parents=True,exist_ok=True)
    queue_file=ROOT/"ambiguous_lexical_evidence.jsonl"
    shared_file=ROOT/"cross_grade_spelling_review.jsonl"
    collected=Counter()
    candidate_pos=Counter()
    grades=Counter()
    with queue_file.open("w",encoding="utf8",newline="\n") as out:
        for grade_row in build_collections()["collections"]:
            for book in grade_row["children"]:
                dataset=json.loads((Path("data/datasets")/book["dataset_id"]/"dataset.json").read_text("utf8"))
                for page in dataset["pages"]:
                    for block in page["blocks"]:
                        if block.get("content_type")!="vocabulary":
                            continue
                        forms,status=extract_forms(block)
                        if status!="NEEDS_REVIEW":
                            continue
                        text=str(block.get("normalized_text") or "")
                        found=POS.findall(text)
                        pos=found[0].casefold() if len(set(found))==1 else None
                        if pos:candidate_pos[pos]+=1
                        row={
                            "grade":grade_row["grade"],"volume":book["volume"],
                            "dataset_id":book["dataset_id"],
                            "source_sha256":book["source_sha256"],
                            "source_filename":book["source_filename"],
                            "page":page["page_number"],
                            "source_block_id":block["block_id"],
                            "printed_text":text,
                            "raw_text":block.get("raw_text") or "",
                            "ocr_confidence":(block.get("quality") or {}).get("confidence"),
                            "printed_pos_candidate":pos,
                            "printed_pos_is_verified":False,
                            "word_sense_is_verified":False,
                            "reason":"PUNCTUATED_OR_MALFORMED_LEXICAL_FORM",
                            "review_status":"REQUIRES_LEXICAL_AND_POS_VALIDATION",
                            "proposed_word_sense":None,
                        }
                        out.write(json.dumps(row,ensure_ascii=False)+"\n")
                        collected["ambiguous"]+=1
                        grades[grade_row["grade"]]+=1
    shared=json.loads(Path("data/rdf/v3/semantic/review_queue.json").read_text("utf8"))
    overlap=0
    with shared_file.open("w",encoding="utf8",newline="\n") as out:
        for group in shared["candidates"]:
            unique={x["source_sha256"] for x in group["evidence"]}
            if len(unique)<2:continue
            out.write(json.dumps({
                "lexical_form":group["form"],
                "written_spelling_only":True,
                "shared_in_source_datasets":len(unique),
                "source_evidence":group["evidence"],
                "word_sense_is_verified":False,
                "equal_meaning_is_verified":False,
                "review_status":"REQUIRES_CONTEXT_POS_AND_GLOSS_ADJUDICATION",
            },ensure_ascii=False)+"\n")
            overlap+=1
    summary={
        "source_book_count":16,"ambiguous_lexical_evidence":collected["ambiguous"],
        "ambiguous_by_grade":dict(sorted(grades.items())),
        "source_pos_candidates_awaiting_review":dict(candidate_pos),
        "cross_grade_shared_spelling_candidates":overlap,
        "source_pos_assertions_auto_published":0,
        "word_sense_equivalences_auto_published":0,
        "word_sense_fully_verified":False,
        "ambiguity_queue":queue_file.as_posix(),
        "shared_form_queue":shared_file.as_posix(),
        "disclaimer":"An ambiguous extracted form or similar spelling must not create a verified WordSense or OWL sameAs assertion.",
    }
    (ROOT/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=="__main__":
    audit()
