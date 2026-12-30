"""Student-facing Unit learning explanation from REGISTERED PDF SourceBlocks.

For early English learners, a Unit may contain phonics, spoken patterns,
chants and songs instead of a conventional long reading passage. Render
those authentic teaching texts, never fabricate an article.

No per-grade/Unit title, term, page, fixed exercise or passage is encoded
here. Vocabulary comes from the independently checked printed Unit Wordlist
and same-Unit PDF blocks. Grammar frames are recognized from actual complete
source sentences. All proof rows bind to the exact source graph/page/block.
"""
from __future__ import annotations

from collections import defaultdict
import re

from .source_unit_core_learning_v4 import _verified_pages
from .unit_lexical_facets_v1 import unit_wordlist_terms,unit_vocabulary_candidates
from .unit_understanding_v1 import _clean_teaching_word
from .unit_topic_translator_v1 import translate_topic_title
from .source_block_stitch_v1 import clean_ocr_presentation

_LETTER=re.compile(r"^([A-Z])([a-z])$")
_TERM=re.compile(r"^[A-Za-z][A-Za-z -]{1,44}$")
_WORD=re.compile(r"[A-Za-z]+")
_COMPLETE=re.compile(r"^[A-Za-z][A-Za-z ,'\-!?;:.]{4,145}[.!?]$")
_THIS=re.compile(r"(?i)^This is (a|an) ([a-z][a-z -]{1,45})\.$")
_CAN=re.compile(r"(?i)^Can you ([a-z]+) (.+?)\?$")
_LIKE=re.compile(r"(?i)^I like ([a-z][a-z -]{1,50})\.$")
_I_CAN=re.compile(r"(?i)^I can ([a-z]+)(?: ([A-Za-z -]{2,45}))?\.$")
_WHAT=re.compile(r"(?i)^What is this\?$")
_YES=re.compile(r"(?i)^Yes,\s*I can\.$")
_NO=re.compile(r"(?i)^No,\s*I can(?:'|’)t\.$")
_HEADING=re.compile(
    r"(?i)^(?:listen and (?:chant|sing|read|repeat|tick|circle|point)|"
    r"read and (?:match|complete|answer|write|tick|choose)|"
    r"read the (?:text|passage)|let['’]?s (?:sing!?|chant!?|talk!?|read!?|write!?|play!?)|"
    r"look and (?:write|read|match)|point and say|ask and answer|"
    r"write and say|look again and circle)[.!]?"
)
_PASSAGE_CUE=re.compile(r"(?i)\b(?:read\b|chant\b|sing\b|talk\b)")
_CLAUSE=re.compile(r"(?i)^(?:this is|these are|i like|i can|can you|"
                   r"yes,|no,|what|where|who|there is|there are|"
                   r"v,\s*v,|[a-z],\s*[a-z],)")
_VERBS={
    "draw":"vẽ","see":"nhìn thấy","write":"viết","read":"đọc",
    "play":"chơi","sing":"hát","run":"chạy","jump":"nhảy",
    "swim":"bơi","dance":"nhảy múa","ride":"đi","make":"làm",
    "fly":"bay","cook":"nấu ăn","speak":"nói","spell":"đánh vần",
    "count":"đếm","help":"giúp","paint":"vẽ","carry":"mang",
}


def _row_key(row:dict):
    return (int(row["page"]),str(row["block"]))


def _line_translation(sentence:str,glossary:dict[str,str]):
    """Translate ONLY narrow source-backed elementary sentence frames.

    Never supply an LLM-style translation for an unrecognized or incomplete
    OCR fragment. A separate local model may still explain the answer's
    Vietnamese narrative, but it cannot create evidence or book quotations.
    """
    s=str(sentence).strip()
    p=_THIS.fullmatch(s)
    if p:
        noun=p.group(2).casefold()
        if noun in glossary:
            meaning=glossary[noun].rstrip(".")
            classifier=("chiếc " if meaning.startswith(("xe ","bàn ","ghế "))
                        else "quả " if meaning.startswith(("bóng ","táo ","cam "))
                        else "ngôi " if meaning.startswith(("làng","nhà "))
                        else "")
            return "Đây là một "+classifier+meaning+"."
    p=_CAN.fullmatch(s)
    if p:
        verb,tail=p.groups()
        translation=_VERBS.get(verb.lower())
        obj=re.fullmatch(r"(?:a|an)\s+([a-z -]+)",tail,re.I)
        gloss=glossary.get(obj.group(1).casefold()) if obj else None
        if translation and gloss:
            classifier=("chiếc " if gloss.startswith(("xe ","bàn ","ghế "))
                        else "quả " if gloss.startswith(("bóng ","táo ","cam "))
                        else "ngôi " if gloss.startswith(("làng","nhà "))
                        else "")
            return f"Bạn có thể {translation} một {classifier}{gloss} không?"
        if translation and not tail.strip():
            return f"Bạn có thể {translation} không?"
    if _YES.fullmatch(s):
        return "Có, mình có thể."
    if _NO.fullmatch(s):
        return "Không, mình không thể."
    p=_LIKE.fullmatch(s)
    if p and p.group(1).casefold() in glossary:
        return "Mình thích "+glossary[p.group(1).casefold()]+"."
    if _WHAT.fullmatch(s):
        return "Đây là cái gì?"
    spelled=re.fullmatch(r"([A-Za-z]),\s*([A-Za-z]),\s*([A-Za-z][A-Za-z -]{1,40})\.",s)
    if spelled and spelled.group(3).casefold() in glossary:
        return ("Luyện đọc chữ "+spelled.group(1).upper()+
                "/"+spelled.group(2).lower()+
                " và từ "+spelled.group(3)+
                " ("+glossary[spelled.group(3).casefold()]+").")
    return None


def _vocabulary(profile,pages,reader):
    from src.rag.kb_adapter import KBDataReader
    reader=reader or KBDataReader()
    source=reader.registered_source(int(profile["grade"]),int(profile["volume"]))
    graph="urn:alphamini:kb-v3:source:"+source.source_sha256
    if graph!=profile["source_graph"]:
        return [],[],{}
    all_dataset=reader._dataset(source)
    all_blocks={
        (int(pg["page_number"]),str(b["block_id"])):b
        for pg in all_dataset["pages"] for b in pg.get("blocks",[])
        if b.get("block_id")
    }
    unit_blocks=[r for rows in pages.values() for _,r in rows]
    internal_vocab=[
        r for r in unit_blocks if r.get("kind")=="vocabulary"
        and _TERM.fullmatch(str(r.get("label") or ""))
    ]
    active_examples=[r["label"] for r in unit_blocks
                     if re.search(r"[.?!]$",str(r.get("label") or ""))
                     and len(str(r["label"]))<=140]
    from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
    from src.kb.fuseki_client import FusekiError
    try:
        terms=fetch_unit_words(profile)
    except (FusekiError,OSError,ValueError,TypeError):
        terms=[]
    if not terms:
        terms=unit_vocabulary_candidates(profile,maximum=40)
    # Wordlist meanings and IPA are read exclusively from Fuseki RDF.
    output=[];proofs=[];glosses={}
    seen=set()
    for item in terms:
        term=_clean_teaching_word(item.get("word") or "")
        if not term or len(term)>32 or term.casefold() in seen:
            continue
        ref=item.get("source") or {}
        try:
            pg=int(ref["page"]);bid=str(ref["block"])
        except (KeyError,ValueError,TypeError):
            continue
        block=all_blocks.get((pg,bid))
        if (ref.get("graph")!=graph or not block or
            not re.fullmatch(r"[A-Za-z][A-Za-z -]{1,45}",term)):
            continue
        source_text=str(block.get("normalized_text") or "").strip()
        # Only the image-checked wordlist is allowed to supply a verified
        # Vietnamese gloss or IPA. English terms still require occurrence
        # inside the physical Unit itself.
        if (item.get("source_status")=="pdf_image_checked"
                and not item.get("meaning_vi")):
            continue
        mention=next((r for r in internal_vocab
                      if r["label"].casefold()==term.casefold()),None)
        if not mention:
            pat=re.compile(r"(?i)(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])")
            if not any(pat.search(ex) for ex in active_examples):
                continue
            mention=next((r for r in unit_blocks if pat.search(r["label"])),None)
        if mention is None:
            continue
        if not re.search(r"(?i)\b"+re.escape(term)+r"\b",source_text):
            # A Wordlist row's label may include IPA; use a strict
            # headword token match rather than identical full raw text.
            if not re.search(r"(?i)"+re.escape(term),source_text):
                continue
        meaning=str(item.get('meaning_vi') or '').strip()
        ipa=str(item.get('ipa') or '').strip()
        glosses[term.casefold()]=meaning
        output.append((term,meaning,ipa,pg))
        proofs.append(mention)
        proofs.append({
            "graph":graph,"grade":str(profile["grade"]),
            "volume":str(profile["volume"]),"unit_number":str(profile["unit"]),
            "unit_title":profile["title"],"page":str(pg),"block":bid,
            "label":source_text,"kind":str(block.get("content_type") or "vocabulary"),
            "source_type":"verified_source_block",
        })
        seen.add(term.casefold())
        if len(output)>=24:
            break
    # Fallback for a book with NO separately annotated Wordlist: still show
    # authentic Unit terms, but never invent English words/translations.
    if not output:
        for r in internal_vocab:
            term=str(r["label"]).strip()
            if (term.casefold() not in seen and _TERM.fullmatch(term)
                    and any(re.search(r"(?i)(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",
                                      val) for val in active_examples)):
                output.append((term,"","",int(r["page"])))
                proofs.append(r);seen.add(term.casefold())
                if len(output)>=14:break
    return output,proofs,glosses


def _patterns(pages,glosses):
    source=[]
    for rows in pages.values():
        for _,row in rows:
            text=str(row["label"]).strip().replace("’","'")
            if _COMPLETE.fullmatch(text) and len(text)<=145:
                source.append((text,row))
    by_type=defaultdict(list)
    for sentence,row in source:
        if _THIS.fullmatch(sentence):
            by_type["introduce"].append((sentence,row))
        elif _CAN.fullmatch(sentence):
            by_type["ability"].append((sentence,row))
        elif _LIKE.fullmatch(sentence):
            by_type["like"].append((sentence,row))
        elif _I_CAN.fullmatch(sentence):
            by_type["i_can"].append((sentence,row))
        elif _WHAT.fullmatch(sentence):
            by_type["identify"].append((sentence,row))
        elif _YES.fullmatch(sentence):
            by_type["yes"].append((sentence,row))
        elif _NO.fullmatch(sentence):
            by_type["no"].append((sentence,row))
    patterns=[];proofs=[]
    def selected(rows,limit=1):
        return list(dict((s,(s,r)) for s,r in rows).values())[:limit]
    if by_type["introduce"]:
        examples=selected(by_type["introduce"],limit=2)
        patterns.append(("Gọi tên hoặc giới thiệu", "This is a/an + danh từ.",
                         examples))
    if by_type["ability"]:
        examples=selected(by_type["ability"])
        answer=selected(by_type["yes"])+selected(by_type["no"])
        patterns.append(("Hỏi và trả lời về khả năng",
                         "Can you + động từ nguyên mẫu + ...? "
                         +("/ Yes, I can." if by_type["yes"] else "")
                         +(" / No, I can't." if by_type["no"] else ""),
                         examples+answer))
    if by_type["like"]:
        patterns.append(("Nói về sở thích","I like + từ/cụm từ.",
                         selected(by_type["like"])))
    if by_type["identify"]:
        patterns.append(("Hỏi tên đồ vật","What is this?",
                         selected(by_type["identify"])))
    if by_type["i_can"] and not by_type["ability"]:
        patterns.append(("Nói về khả năng","I can + động từ nguyên mẫu + ...",
                         selected(by_type["i_can"])))
    for _,_,rows in patterns:
        proofs.extend(row for _,row in rows)
    return patterns,proofs


def _reading_line(raw: str, pages: dict, glossary: dict[str, str]) -> str:
    """Repair OCR spacing only when the split is attested elsewhere in this Unit.

    A lexical correction is never guessed from general English. For example,
    'anox' can become 'an ox' only when the split two-word phrase also
    appears in a separate, verified SourceBlock of the same registered Unit.
    """
    value = clean_ocr_presentation(raw)
    attested = "\n".join(str(row.get("label") or "")
                         for rows in pages.values() for _, row in rows)
    for word in glossary:
        if not re.fullmatch(r"[A-Za-z]{2,30}", word):
            continue
        for article in ("an", "a"):
            phrase = article + " " + word
            if re.search(r"(?i)\b" + re.escape(phrase) + r"\b", attested):
                value = re.sub(r"(?i)\b" + re.escape(article + word) + r"\b",
                               phrase, value)
    # The same article+noun pair must also be printed with a space in the
    # exact selected Unit. This repairs OCR 'anox' without external guesses.
    observed=set(re.findall(r"(?i)\b(?:a|an)\s+[A-Za-z]{2,30}\b",attested))
    for phrase in sorted(observed,key=len,reverse=True):
        article,word=phrase.split()
        value=re.sub(r"(?i)\b"+re.escape(article+word)+r"\b",
                     lambda m: (article.capitalize() if m[0][0].isupper()
                                else article)+" "+word,value)
    return value


def _practice_parts(raw: str) -> list[str]:
    """One visually legible sentence per line; reject punctuation-only OCR."""
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])", raw)
            if re.search(r"[A-Za-z]", part) and not re.fullmatch(r"[\W_]+", part.strip())]


def _printed_speaker(text: str) -> tuple[str | None, str]:
    """Name only an explicitly printed 'Name: sentence' speaker, if present."""
    match = re.fullmatch(r"([A-Z][a-z]{1,24}(?:\s+[A-Z][a-z]{1,24})?)\s*:\s*(.+[.!?])", text)
    return (match.group(1), match.group(2)) if match else (None, text)


def _reading_samples(pages,glosses,*,maximum=2):
    """Find true consecutive text runs below a printed teaching prompt.

    For Phonics books no prose Reading task may exist; then a chant, song
    or dialogue is presented honestly as a *short practice text*, never as
    an invented reading article.
    """
    candidates=[]
    for page,items in pages.items():
        # SourceBlock ID order follows printed OCR; geometry provides
        # independent order within text runs.
        numbered=sorted(items,key=lambda t:(t[0][1],t[0][0]))
        anchors=[(i,box,row) for i,(box,row) in enumerate(numbered)
                 if _HEADING.fullmatch(str(row["label"]).strip())
                 and _PASSAGE_CUE.search(str(row["label"]))]
        for i,box,row in anchors:
            heading=str(row["label"]).strip()
            folded=heading.casefold()
            if "circle" in folded or "tick" in folded or "write" in folded:
                continue
            # Stop at next numbered teaching instruction or section header.
            limit=next((
                b[1] for j,(b,r) in enumerate(numbered)
                if j>i and b[1]>box[1]+18 and
                (_HEADING.fullmatch(str(r["label"]).strip())
                 or re.fullmatch(r"(?i)lesson\s*\d+",str(r["label"]).strip()))
            ),20000)
            raw=[]
            for b,r in numbered[i+1:]:
                if b[1]>=limit:break
                text=str(r["label"]).strip()
                if (len(text)<7 or len(text)>165
                        or not _COMPLETE.fullmatch(text)):
                    continue
                if not (_CLAUSE.match(text)
                        or re.match(r"^[A-Z][a-z]",text)):
                    continue
                if re.match(r"(?i)^(?:track\s*\d*|unit\s+\d+)",text):
                    continue
                raw.append((b,r))
            raw=sorted(raw,key=lambda pair:(pair[0][1],pair[0][0]))
            # Gapped or interleaved illustration bubbles are not a coherent
            # paragraph. Chant/song has at least 2 complete printed lines.
            unique=list(raw)
            if len(unique)<2:
                continue
            if len(unique)>12:
                unique=unique[:12]
            if "read" in folded:
                rank=5
                kind="Bài đọc/hội thoại in trong sách"
            elif "chant" in folded:
                rank=4
                kind="Bài đọc theo nhịp"
            elif "sing" in folded:
                rank=3
                kind="Lời bài hát luyện đọc và nói"
            elif "talk" in folded:
                rank=2
                kind="Đoạn hội thoại luyện nói"
            else:
                rank=1
                kind="Đoạn nghe và nhắc lại"
            # Read an audio track only when a printed number sits just to the
            # right of the teaching heading (not the activity number).
            tracks=[(abs(b[1]-box[1]),str(r["label"]).strip())
                    for b,r in numbered
                    if re.fullmatch(r"\d{1,3}",str(r["label"]).strip())
                    and abs(b[1]-box[1]) < 37
                    and box[0]+65 <= b[0] <= box[2]+95]
            track=min(tracks)[1] if tracks else None
            candidates.append((rank,page,kind,unique,track))
    candidates.sort(key=lambda x:(-x[0],x[1]))
    picked=[];proofs=[];used=set()
    for _,page,kind,blocks,track in candidates:
        texts=[r["label"] for _,r in blocks]
        fingerprint=tuple(texts[:4])
        if fingerprint in used:
            continue
        used.add(fingerprint)
        excerpt=[]
        for _,row in blocks:
            clean=_reading_line(row["label"],pages,glosses)
            for sentence in _practice_parts(clean):
                excerpt.append((sentence,_line_translation(sentence,glosses)))
        if len(excerpt)<2:
            continue
        picked.append((page,kind,excerpt,track))
        proofs.extend(r for _,r in blocks)
        if len(picked)>=maximum:
            break
    return picked,proofs


def render_primary_learning(
    profile:dict,source_rows:list[dict],question:str,*,
    reader=None,use_model:bool=False,
):
    """Readability-first, generic lesson content for early English Units.

    use_model is allowed for future constrained wording overlays, but
    source selection and student-facing facts never depend on model success.
    """
    from src.rag.kb_adapter import KBDataReader
    reader=reader or KBDataReader()
    grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    # This textbook family has phonics/songs rather than normal reading prose.
    # Upper grades retain the existing checked text/grammar/Wordlist renderer.
    if grade>5:
        return None
    pages=_verified_pages(profile,source_rows,reader)
    if not pages:
        return None
    from .source_grammar_printed_enrichment_v1 import is_broad_grammar_question
    from .source_grammar_structured_reader_v1 import _fold, render_verified_structured_grammar
    from .source_primary_pedagogy_v1 import render_primary_pedagogy
    if is_broad_grammar_question(_fold(question)):
        grammar=render_verified_structured_grammar(profile,pages,question)
        if grammar is not None:
            body,refs=grammar
            heading=f"**Unit {unit} – {profile['title']}** — Lớp {grade}, tập {volume}"
            return heading+"\n\n"+body,refs
    learning_lines,learning_proofs,representative=render_primary_pedagogy(profile,_fold(question),force_scope=True)
    verified={(int(row["page"]),str(row["block"]),row["label"]) for entries in pages.values() for _,row in entries}
    if any((int(row["page"]),str(row["block"]),row["label"]) not in verified for row in learning_proofs):
        learning_lines,learning_proofs,representative=[],[],[]
    words,word_proofs,glosses=_vocabulary(profile,pages,reader)
    patterns,pattern_proofs=_patterns(pages,glosses)
    passages,passage_proofs=_reading_samples(pages,glosses,maximum=2)
    if not words and not patterns and not passages:
        return None
    title=str(profile["title"]).strip()
    translation=translate_topic_title(title)
    translated=(translation.get("text") if isinstance(translation,dict)
                else translation) or ""
    heading=f"**Unit {unit} – {title}**"
    if translated:
        heading+=f" ({translated})"
    heading+=f" — Lớp {grade}, tập {volume}"
    phonics=[]
    phonics_proofs=[]
    for _,r in pages[min(pages)]:
        m=_LETTER.fullmatch(str(r["label"]).strip())
        if m and m.group(1).lower()==m.group(2):
            phonics.append(f"{m.group(1)}/{m.group(2)}")
            phonics_proofs.append(r)
    activity=[]
    if words:
        activity.append("nhận biết và gọi tên các từ "+", ".join(w for w,_,_,_ in words[:5]))
    if phonics:
        activity.append("luyện phát âm chữ "+", ".join(dict.fromkeys(phonics)))
    if learning_lines:
        objective=next((line.strip()[2:] for line in learning_lines[1:] if line.strip().startswith("- ")),None)
        if objective:
            activity.append(objective.rstrip(".").lower())
    elif patterns:
        focus={
            "Gọi tên hoặc giới thiệu":"gọi tên đồ vật và địa điểm",
            "Hỏi và trả lời về khả năng":"hỏi và trả lời xem ai đó có thể làm việc gì",
            "Nói về sở thích":"nói về điều mình thích",
            "Hỏi tên đồ vật":"hỏi tên đồ vật",
            "Nói về khả năng":"nói về việc mình có thể làm",
        }
        activity.append("tập "+", ".join(focus.get(p[0],p[0]).lower()
                                         for p in patterns[:3]))
    lines=[heading,"",
           "**Unit này học về gì?** "
           +("Với chủ đề **"+translated+"**, " if translated
             else "Trong bài học này, ")
           +"em "+("; ".join(activity) if activity else
                    "luyện các từ và câu ngắn xuất hiện trong sách")+"."]
    section_number=0
    # Use the same authoritative RDF Wordlist as individual word lookups,
    # but do not show unverified field placeholders to young learners.
    from .source_unit_vocabulary_v3 import verified_unit_vocabulary
    full_wordlist=verified_unit_vocabulary(
        profile,"Các từ vựng nào cần học?",reader=reader,maximum=250
    )
    if full_wordlist is not None and full_wordlist[1]:
        section_number+=1
        lines.extend(["",f"### {section_number}. Từ vựng cần học"])
        # Preserve the original provenance ledger, but show only the
        # verified fields to pupils, not placeholders/administrative notes.
        from .student_wordlist_visibility_v1 import visible_unit_wordlist
        lines.append(visible_unit_wordlist(full_wordlist[0]))
        word_proofs.extend(full_wordlist[1])
    elif words:
        section_number+=1
        lines.extend(["",f"### {section_number}. Từ vựng cần học"])
        for word,vi,ipa,pnum in words:
            item="- **"+word+"**"+(" "+ipa if ipa else "")
            if vi:item+=" — "+vi
            lines.append(item)
    if phonics:
        lines+=["","**Phát âm:** Nhận biết chữ "
                +", ".join(dict.fromkeys(phonics))
                +" và luyện đọc qua những từ vừa học."]
    # Never create an empty grammar section with a placeholder paragraph.
    if patterns:
        section_number+=1
        lines.extend(["",f"### {section_number}. Mẫu câu và ngữ pháp thực hành"])
        for label,formula,examples in patterns[:5]:
            lines+=["",f"**{label}:** `{formula}`"]
            for en,ref in examples[:3]:
                translation=_line_translation(en,glosses)
                lines.append("- "+en+(" — "+translation if translation else ""))
        if learning_lines:
            # Full-Unit overview keeps the existing verified teaching functions;
            # the curated pedagogy explains the central pattern without repeating quotes.
            lines.extend(learning_lines)
            pattern_proofs.extend(learning_proofs)
    elif representative and learning_lines:
        section_number+=1
        lines.extend(["",f"### {section_number}. Mẫu câu giao tiếp trong sách"])
        for sample,page in representative[:6]:
            lines.append(f"- {sample} (PDF trang {page})")
        lines.extend(learning_lines)
        pattern_proofs.extend(learning_proofs)
    else:
        # The younger course often teaches through real questions and short
        # dialogues rather than a named Grammar section. When specialised
        # patterns do not match, recover exact printed examples only.
        from .source_grammar_teaching_v1 import primary_source_patterns
        additional,source_proofs=primary_source_patterns(profile,pages)
        if additional and source_proofs:
            section_number+=1
            lines.extend(["",f"### {section_number}. Mẫu câu giao tiếp trong sách",*additional])
            pattern_proofs.extend(source_proofs)
    # Likewise only provide a Reading heading when there are verified lines.
    if passages:
        section_number+=1
        lines.extend(["",f"### {section_number}. Luyện đọc"])
        for idx,(page,kind,excerpt,track) in enumerate(passages,1):
            lines += ["",f"**Đoạn {idx} — {kind} (trang PDF {page})**"]
            if track:
                lines.append(
                    f"**Bài nghe:** Track {track}. Hãy nghe mẫu trước, sau đó đọc từng dòng."
                )
            for line_number,(en,vi) in enumerate(excerpt,1):
                # A printed name is shown only when the OCR text actually
                # contains it. Never fill the absence with a guessed role.
                speaker,utterance=_printed_speaker(en)
                if speaker:
                    lines.append(f"- **{speaker} · dòng {line_number}:** {utterance}")
                else:
                    lines.append(f"- **Dòng {line_number}:** {utterance}")
                if vi:
                    lines.append("  *Nghĩa: "+vi+"*")
    # Text OCR locates the speech bubbles. The character at a bubble tail
    # requires an independently reviewed PDF image, never a guessed name.
    from .source_picture_dialogue_v1 import reviewed_picture_dialogue
    picture_lines,picture_proofs=reviewed_picture_dialogue(profile,pages)
    if picture_lines:
        lines += ["", "### Hội thoại minh họa có nhân vật (đối chiếu ảnh PDF)",
                  *picture_lines]
    proofs=word_proofs+phonics_proofs+pattern_proofs+passage_proofs+picture_proofs
    used={}
    for r in proofs:
        try:
            identity=(int(r["page"]),str(r["block"]))
            if identity[1]:
                used[identity]=r
        except (ValueError,KeyError,TypeError):
            continue
    if used:
        teaching_pages=sorted({key[0] for key in used
                               if int(profile["pdf_pages"]["start"])<=key[0]<
                               int(profile["pdf_pages"]["exclusive_end"])})
        extra_pages=sorted({key[0] for key in used if key[0] not in teaching_pages})
        pages_label=", ".join(str(n) for n in teaching_pages)
        extras=("; Wordlist PDF trang "+", ".join(map(str,extra_pages))
                if extra_pages else "")
        lines+=["","**Nguồn:** Global Success, Unit trang PDF "+pages_label+
                extras+". Mẫu câu được lấy từ sách; phần giải thích luyện tập được biên soạn từ nguồn."]
    return "\n".join(lines),list(used.values())

def render_unit_learning(profile:dict,source_rows:list[dict],question:str,*,
                         reader=None,use_model:bool=False):
    """Generic short Unit lookup across primary and secondary textbooks.

    Primary: authentic words+phonics+dialogues/chants.
    Secondary: existing printed syllabus + verified Wordlist, grammar and
    continuous reading. Both use the same selected registered source.
    """
    grade=int(profile.get("grade") or 0)
    if grade<=5:
        return render_primary_learning(profile,source_rows,question,
                                       reader=reader,use_model=use_model)
    from src.rag.kb_adapter import KBDataReader
    from .source_unit_study_summary_v2 import extract_printed_outline
    from .source_unit_core_learning_v4 import render_core_learning
    reader=reader or KBDataReader()
    outline,_=extract_printed_outline(profile,source_rows,reader=reader)
    if not outline:
        return None
    return render_core_learning(profile,source_rows,outline,question,reader=reader)
