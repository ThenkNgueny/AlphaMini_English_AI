"""Exact, source-bound replay of an individual displayed vocabulary term."""
import re
from .source_speech_v1 import proof_rows, safe
from .vietnamese_reply import _signed_parts

_WORD=re.compile(r"[A-Za-z][A-Za-z '\u2019-]{0,79}")

def replay_words(result, display):
    if result.get("error") or not result.get("evidence"):
        return []
    # Other facets in a full dossier can have different proof types. Validate
    # each candidate Wordlist proof independently, retaining its original scope.
    shown=str(display or "")
    output=[]
    for ev in result["evidence"]:
        raw=ev.get("raw") if isinstance(ev,dict) else None
        if not isinstance(raw,dict):
            continue
        candidate=raw.get("unit_vocab_row",raw)
        rag_label=(raw.get("source_type")=="kb_canonical_source_block" and "unit_vocab_row" not in raw)
        if rag_label:
            # Exact-source RAG full dossiers carry PDF labels rather than
            # semantic vocabulary rows. Require the exact bold vocabulary
            # bullet in the saved answer, plus verified canonical citation.
            candidate={"label":raw.get("excerpt"),"source_type":"verified_source_block"}
        elif not isinstance(candidate,dict) or candidate.get("kind") not in {"vocabulary","wordlist_proof"}:
            continue
        label=str(candidate.get("label") or "")
        # Full Unit dossier uses verified PDF label (e.g. "herd (v)"),
        # whereas the lexical route stores the canonical word explicitly.
        if not candidate.get("word") and candidate.get("source_type")=="verified_source_block":
            label=re.sub(r"\s*\((?:[A-Za-z, /.-]+)\)\.?$","",label)
        word=" ".join(str(candidate.get("word") or label).split())
        if not _WORD.fullmatch(word) or not safe(word):
            continue
        if rag_label:
            if result.get("intent")!="GET_UNIT_INFO" or len(raw.get("source_block_ids") or [])!=1:
                continue
            if not re.search(r"(?mi)^\s*[-•]\s+\*\*"+re.escape(word)+r"\*\*(?:\s|$)",shown):
                continue
            # proof_rows intentionally returns no semantic row for valid
            # RAG-only citations. Validate the same physical fields by
            # attaching the exact cited printed row as an ephemeral proof.
            row={"graph":raw.get("source_graph"),"grade":raw.get("grade"),"volume":raw.get("volume"),
                 "unit_number":raw.get("unit_number"),"page":raw.get("pdf_page"),"block":raw["source_block_ids"][0]}
            ev={**ev,"raw":{**raw,"unit_vocab_row":row}}
        if not proof_rows({**result,"evidence":[ev]}):
            continue
        if not re.search(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])",shown,re.I):
            continue
        if word.casefold()=="i":word="I"
        if word.casefold() not in {w.casefold() for w in output}:
            output.append(word)
    return output

def replay_word(result, display, requested):
    word=next((w for w in replay_words(result,display) if w==requested),None)
    if word is None:
        return None
    return _signed_parts(result,display,[{"text":word,"language":"en"}],
        method="vi_source_grounded_conversation",source="verified_core_learning_answer",
        policy="source_bound_conversation",source_count=1)
