"""Read-only AI-authored contextual glosses with exact physical evidence.
Not part of the publisher's Wordlist or independently approved Gold.
"""
from pathlib import Path
from functools import lru_cache
import json, hashlib, re
from .source_glossary_v3 import normalize_headword
from .unit_student_presentation_v5 import meaningful_gloss
INDEX=Path(__file__).resolve().parents[2]/"data/derived/contextual_gloss_additions_v1.jsonl"

@lru_cache(maxsize=2)
def _load(mtime, size):
    return [json.loads(s) for s in INDEX.read_text("utf8").splitlines() if s.strip()]

def find_contextual_gloss(reader,grade,volume,unit,word,graph=None):
    if not INDEX.exists():return []
    try:
        stat=INDEX.stat(); records=_load(stat.st_mtime_ns,stat.st_size)
    except (OSError,ValueError):return []
    out=[];key=normalize_headword(word)
    for row in records:
        try:
            if (row.get("schema")!="MODEL_AUTHORED_CONTEXT_GLOSS_NOT_PRINTED_WORDLIST" or row.get("human_gold") is not False
                or row.get("origin")!="MODEL_AUTHORED_CONTEXTUAL_MEANING" or normalize_headword(row["word"])!=key
                or int(row["grade"])!=grade or int(row["unit"])!=unit or (volume and int(row["volume"])!=volume)):continue
            book=reader.registered_source(grade,int(row["volume"]));sha=book.source_sha256;gph="urn:alphamini:kb-v3:source:"+sha
            if row["source_sha256"]!=sha or row["source_graph"]!=gph or (graph and graph!=gph):continue
            page=int(row["pdf_page"]);bid=row["source_block"];text=row["source_text"]
            if reader._unit_pages(book).get(page)!=unit or hashlib.sha256(text.encode()).hexdigest()!=row["source_text_sha256"]:continue
            b=next((b for p in reader._dataset(book)["pages"] if int(p["page_number"])==page for b in p["blocks"] if b["block_id"]==bid),None)
            if not b or b["normalized_text"]!=text or b.get("provenance",{}).get("source_sha256")!=sha or not re.search(r"(?<![A-Za-z])"+re.escape(key)+r"(?![A-Za-z])",text,re.I):continue
            meaning=meaningful_gloss(row["meaning_vi"])
            if not meaning:continue
            out.append(dict(word=row["word"],meaning=meaning,meaning_status="model_contextual_translation_not_printed_wordlist",pronunciation=None,pronunciation_status="not_available",grade=str(grade),volume=str(row["volume"]),unit_number=str(unit),page=str(page),block=bid,graph=gph,label=text,kind="contextual_vocabulary",source_type="verified_source_block",source_sha256=sha,glossary_source=f"trang PDF {page}",context_sentence=text,human_gold=False))
        except (KeyError,ValueError,TypeError,OSError):continue
    return out if len(out)==1 else []
