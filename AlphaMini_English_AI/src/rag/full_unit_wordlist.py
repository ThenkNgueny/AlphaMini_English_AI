"""Replace an incomplete RAG full-Unit vocabulary sample with the complete RDF Wordlist.

Only for explicitly requested *complete* Units, never for ordinary brief
summaries. Returns a frozen KBRagResult copy whose added physical citations
pass the same validation gate as the original RAG source blocks.
"""
from __future__ import annotations
from dataclasses import replace
import json
import re
import unicodedata


def _fold(text:str)->str:
    normalized=unicodedata.normalize("NFD",text.casefold().replace("đ","d"))
    return "".join(ch for ch in normalized if unicodedata.category(ch)!="Mn")


def augment_full_unit_wordlist(question,result,*,reader,grade,volume=None):
    if result is None or result.status!="answered" or not result.sources:
        return result
    normalized=_fold(question)
    if not re.search(r"\b(?:day du|toan bo|tron bo|tat ca|chi tiet)\b",normalized):
        return result
    if not re.search(r"\b(?:tu vung|wordlist|vocabulary|ipa|phien am|nghia)\b",normalized):
        return result
    from src.question_answering.entity_linker import link_entities
    scope=link_entities(question)
    if len(scope.units)!=1 or grade is None:
        return result
    unit=int(scope.units[0])
    options=[]
    for v in [volume] if volume is not None else [1,2]:
        try:source=reader.registered_source(int(grade),int(v))
        except (ValueError,TypeError,OSError):continue
        file=reader.profiles_root/source.source_sha256/f"unit-{unit:02d}.json"
        if not file.is_file():continue
        p=json.loads(file.read_text("utf8"))
        if p.get("source_graph")=="urn:alphamini:kb-v3:source:"+source.source_sha256:
            options.append((source,p))
    if len(options)!=1:
        return result
    source,profile=options[0]
    if any(s["source_graph"] !=profile["source_graph"] for s in result.sources):
        return result
    from src.question_answering.source_unit_vocabulary_v3 import verified_unit_vocabulary
    wordlist=verified_unit_vocabulary(
        profile,"Các từ vựng nào cần học?",reader=reader,maximum=250)
    if not wordlist or not wordlist[1]:
        return result
    text,anchors=wordlist
    expected={line.split("**")[1].casefold() for line in text.splitlines()
              if line.startswith("- **") and "**" in line}
    # Bare words are NOT a complete Wordlist answer: each row must carry
    # its attested meaning/IPA, or an explicit missing-field label.
    canonical_lines=[line for line in text.splitlines() if line.startswith("- **")]
    if canonical_lines and all(line in result.answer for line in canonical_lines):
        return result
    # The scoped-learning renderer uses numbered rows and prints meanings
    # before IPA. Accept that equivalent complete display to avoid showing
    # an entire Unit Wordlist a second time in RAG-only responses.
    numbered = {}
    for line in result.answer.splitlines():
        match = re.match(r"^\d+\.\s+\*\*(.+?)\*\*\s+—\s+", line)
        if match:
            numbered[match.group(1).casefold()] = line
    if numbered:
        from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
        from src.question_answering.unit_wordlist_display_fallback_v1 import display_wordlist_values
        rows = display_wordlist_values(profile, fetch_unit_words(profile))
        dedup = {}
        for item in rows:
            dedup.setdefault(item["word"].casefold(), item)
        # A numbered list with all source-bound values is already complete.
        # Order and (OCR)/(AI draft) annotations may differ from bullet rows;
        # compare the actual words, meanings, and pronunciations separately.
        if (len(dedup) == len(expected)
                and all(
                    (line := numbered.get(word)) is not None
                    and (not entry.get("meaning_vi") or entry["meaning_vi"] in line)
                    and (not entry.get("ipa") or entry["ipa"] in line)
                    for word, entry in dedup.items()
                )):
            return result
    # Swap only the vocabulary section. Preserve all other pedagogical content.
    pattern=re.compile(r"(?ims)^###\s*1\.\s*Từ vựng[^\n]*\n.*?(?=^###\s*2\.|\Z)")
    if pattern.search(result.answer):
        updated=pattern.sub("### 1. Từ vựng\n"+text+"\n\n",result.answer,count=1)
    else:
        updated=result.answer+"\n\n### Từ vựng đầy đủ theo Wordlist\n"+text
    citations=list(result.sources)
    seen={(s["source_graph"],int(s["pdf_page"]),
           tuple(s["source_block_ids"])) for s in citations}
    for row in anchors:
        key=(row["graph"],int(row["page"]),(row["block"],))
        if key in seen:continue
        seen.add(key)
        citations.append({
            "citation":f"S{len(citations)+1}",
            "source_type":"kb_canonical_source_block",
            "verification_status":"kb_canonical_text_not_teacher_approved",
            "source_graph":row["graph"],
            "source_sha256":source.source_sha256,
            "source_block_ids":[row["block"]],
            "document_id":source.dataset_id,
            "grade":source.grade,"volume":source.volume,
            "unit_number":unit,"unit_title":profile["title"],
            "pdf_page":int(row["page"]),"printed_page":None,
            "excerpt":row["label"][:720],"content":row["label"][:720],
            "evidence_role":"source_wordlist_unit_complete",
        })
    return replace(
        result,answer=updated,sources=citations,format_mode="rag_exact_source",
        retrieval_trace={**result.retrieval_trace,
                         "wordlist_source":"fuseki_authoritative_170_units"},
        lexical_coverage={**result.lexical_coverage,
                          "wordlist_entries":len(expected)},
    )
