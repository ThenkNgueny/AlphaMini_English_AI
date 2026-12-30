"""Source-grounded primary-level pedagogy; generated explanations are not quotes."""
from __future__ import annotations

from functools import lru_cache
import json
import re
from pathlib import Path

from .source_grammar_printed_enrichment_v1 import READER, is_broad_grammar_question

ROOT=Path(__file__).resolve().parents[2]
INDEX=ROOT/"data/derived/grammar_primary_pedagogy_v1.jsonl"
PROVENANCE={"MODEL_AUTHORED_PEDAGOGY_NOT_PRINTED","PROJECT_AUTHORED_PEDAGOGY_NOT_PRINTED"}


@lru_cache(maxsize=2)
def _index(mtime,size):
    rows=[json.loads(l) for l in INDEX.read_text(encoding="utf8").splitlines() if l.strip()]
    index={r["unit_id"]:r for r in rows}
    return index if len(rows)==len(index) and len(rows)<=92 else {}


def verify_primary_pedagogy(profile,reader=None):
    if not INDEX.is_file():
        return None
    if reader is None:reader=READER
    grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    if not 1<=grade<=5:return None
    st=INDEX.stat()
    data=_index(st.st_mtime_ns,st.st_size).get(f"gs-g{grade:02d}-v{volume}-u{unit:02d}")
    if not data or data.get("provenance") not in PROVENANCE or data.get("gold_approved") is not False:
        return None
    source=reader.registered_source(grade,volume)
    if (data["source_sha256"]!=source.source_sha256
            or data["source_graph"]!=profile["source_graph"]
            or data["source_graph"]!="urn:alphamini:kb-v3:source:"+source.source_sha256
            or tuple(int(data[k]) for k in ("grade","volume","unit"))!=(grade,volume,unit)):
        return None
    scopes=reader._unit_pages(source)
    actual={(int(p["page_number"]),str(b["block_id"])):b
            for p in reader._dataset(source)["pages"] if scopes.get(int(p["page_number"]))==unit
            for b in p.get("blocks",[]) if b.get("block_id")}
    objectives=data.get("learning_objectives")
    if not isinstance(objectives,list) or not 1<=len(objectives)<=10:return None
    results=[]
    def good(value,n):return isinstance(value,str) and bool(value.strip()) and len(value)<=n and "\n" not in value
    for obj in objectives:
        explanation=obj.get("explanation_vi")
        usage=obj.get("usage_vi")
        formula=obj.get("formula_optional")
        if not good(explanation,600) or not good(usage,600) or (formula is not None and not good(formula,400)):
            return None
        refs=obj.get("source_evidence")
        if not isinstance(refs,list) or not 1<=len(refs)<=12:return None
        proofs=[]
        for ref in refs:
            key=int(ref["pdf_page"]),str(ref["source_block"])
            b=actual.get(key)
            if (not b or not isinstance(ref["source_text"],str) or not ref["source_text"].strip()
                    or b.get("normalized_text")!=ref["source_text"]
                    or b.get("provenance",{}).get("source_sha256")!=source.source_sha256
                    or ("source_sha256" in ref and ref["source_sha256"]!=source.source_sha256)):
                return None
            row={"graph":data["source_graph"],"page":str(key[0]),"block":key[1],
                           "label":ref["source_text"],"grade":str(grade),"volume":str(volume),
                           "unit_number":str(unit),"source_type":"verified_source_block",
                           "kind":b.get("content_type")}
            # The author may select an exact, complete snippet from a multi-line
            # SourceBlock. Never invent words or silently repair its spelling.
            example=ref.get("example_text")
            if not example and row["kind"] in ("sentence_pattern","example_sentence","dialogue"):
                example=ref["source_text"].strip()
            if isinstance(example,str):
                example=example.strip()
                source_text=re.sub(r"\s+"," ",ref["source_text"]).strip()
                sample_text=re.sub(r"\s+"," ",example).strip()
                if (sample_text and sample_text in source_text and len(sample_text)<=180
                        and not re.search(r"(?:^\s*\d|\.\.+|_|\b(?:Listen|Repeat|Write|Complete|Circle|Match|Look|Read|Track)\b)",sample_text)
                        and not re.search(r"\b[A-Za-z]\s*:",sample_text)
                        and re.fullmatch(r'[A-Za-z][A-Za-z0-9 ,;:\'’?.!/-]*[.!?]',sample_text)
                        and not re.search(r"[.!?]\s+[A-Z]",sample_text)):
                    row["representative_example"]=sample_text
            proofs.append(row)
        results.append((explanation,usage,formula,proofs))
    return results


def render_primary_pedagogy(profile,question_folded, *, force_scope=False):
    if not force_scope and not is_broad_grammar_question(question_folded):
        return [],[],[]
    try:
        result=verify_primary_pedagogy(profile)
    except (OSError,ValueError,KeyError,TypeError):
        return [],[],[]
    if not result:return [],[],[]
    lines=["- **Giải thích để luyện tập:**"]
    proofs={}
    examples={}
    for explanation,usage,formula,refs in result:
        lines.append(f"  - {explanation}")
        if formula:lines.append(f"    - **Mẫu áp dụng:** {formula}")
        lines.append(f"    - **Cách dùng:** {usage}")
        for row in refs:
            sample=row.get("representative_example")
            if sample:
                examples[sample.casefold()]=(sample,row["page"])
            proofs[(row["page"],row["block"]) ]={k:v for k,v in row.items() if k!="representative_example"}
    return lines,list(proofs.values()),list(examples.values())

