"""Additional PDF-printed meanings recovered from the 136-row OCR review queue.

Each correction is tied to the ORIGINAL Bookmap/Glossary source block plus a
rendered image from the same source book. Schoolbook Wordlists are a source,
not a teacher's independent Gold approval. Missing printed entries stay drafts.
"""
from __future__ import annotations
from functools import lru_cache
import json
from pathlib import Path

FILENAME="wordlist_vi_pending_source_resolution_v1.json"
KINDS={
    "ORIGINAL_PRINTED_GLOSSARY_PAGE_IMAGE_NOT_HUMAN_GOLD":
        "pdf_glossary_visual_source_not_teacher_approved",
    "SAME_BOOK_PRINTED_WORDLIST_PAGE_NOT_HUMAN_GOLD":
        "same_book_wordlist_visual_source_not_teacher_approved",
}


def _key(record: dict):
    return (
        str(record["source_sha256"]).lower(), int(record["grade"]),
        int(record["volume"]),int(record["unit"]),int(record["source_pdf_page"]),
        str(record["source_block"]),str(record["word"]).casefold().strip(),
    )


@lru_cache(maxsize=1)
def pending_source_index()->dict:
    ledger=json.loads(Path(__file__).with_name(FILENAME).read_text("utf8"))
    if (ledger["schema"]!="alphamini-wordlist-pending-source-recovery-v1"
            or ledger["status"]!="SOURCE_PAGE_MODEL_TRANSCRIPTION_NOT_HUMAN_GOLD"):
        raise ValueError("Unrecognized supplementary source evidence policy")
    index={}
    for record in ledger["entries"]:
        key=_key(record["target"])
        evidence=record["evidence"]
        if (key in index or len(key[0])!=64 or not record["restored_meaning_vi"]
                or not record["printed_headword"]
                or record["evidence_kind"] not in KINDS
                or evidence.get("independent_teacher_approved") is not False
                or evidence["source_pdf_sha256"]!=key[0]
                or int(evidence["original_unit_context_pdf_page"])!=key[4]
                or evidence["printed_meaning_exact_on_image"]!=record["restored_meaning_vi"]
                or evidence["printed_word_exact_on_image"]!=record["printed_headword"]):
            raise ValueError("Broken or unapproved source-wordlist correspondence")
        index[key]=record
    if len(index)!=ledger["entry_count"]:
        raise ValueError("Supplementary source ledger count mismatch")
    return index


def recover_from_printed_wordlist(profile:dict,rows:list[dict])->list[dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith("urn:alphamini:kb-v3:source:"):
        return [dict(row) for row in rows]
    source_sha=graph.removeprefix("urn:alphamini:kb-v3:source:")
    result=[]
    index=pending_source_index()
    for item in rows:
        out=dict(item)
        try:
            source=out["source"]
            key=(source_sha,int(profile["grade"]),int(profile["volume"]),
                 int(profile["unit"]),int(source["page"]),str(source["block"]),
                 str(out["word"]).casefold().strip())
            corr=index.get(key) if source.get("graph")==graph else None
            if corr and (
                out.get("verification_status")=="HUMAN_REVIEWED_WITH_EVIDENCE"
                or out.get("meaning_origin")=="human_reviewed_source_evidence"
            ):
                corr=None
            if corr:
                old=corr["observed_meaning_vi"].strip()
                actual=str(out.get("meaning_vi") or "").strip()
                ocr=str(out.get("wordlist_meaning_ocr") or "").strip()
                ai_meaning=(
                    "meaning_vi" in (out.get("ai_draft_fields") or [])
                    or bool(out.get("display_pdf_verified_split"))
                    or out.get("meaning_origin")=="ai_draft_not_gold"
                )
                exact= (actual==old or (ai_meaning and ocr==old)
                       or (actual==corr["restored_meaning_vi"] and ocr==old)
                       or (not actual and not ocr and
                           corr["evidence_kind"] in KINDS))
                # If the Bookmap has no Vietnamese gloss, an AI-generated
                # meaning cannot be considered original text. It is permitted
                # only when we have the independently rendered SAME-BOOK
                # printed Wordlist row, which contains the literal meaning.
                if exact:
                    out["meaning_vi"]=corr["restored_meaning_vi"]
                    out["display_meaning_origin"]=KINDS[corr["evidence_kind"]]
                    out["meaning_restoration_evidence"]=corr["evidence_kind"]
                    printed=corr["printed_headword"].strip()
                    original=str(out["word"]).strip()
                    # Only repair spelling or OCR concatenation when the
                    # exact printed text is intended as this lexeme, not case
                    # changes or a different inflected form (watching/watch).
                    if (printed.casefold()!=original.casefold()
                            and not printed.startswith("(")
                            and not (original.casefold().startswith("watching")
                                     and printed.casefold().startswith("watch "))):
                        out["original_ocr_headword"]=original
                        out["word"]=printed
                        out["headword_source_status"]="PDF_PRINTED_GLOSSARY_OCR_SPELLING_REPAIRED_NOT_GOLD"
        except (KeyError,TypeError,ValueError):
            pass
        result.append(out)
    return result
