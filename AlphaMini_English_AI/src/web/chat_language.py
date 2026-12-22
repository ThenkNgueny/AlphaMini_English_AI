"""Ollama provides optional presentation and separately labeled practice examples, never factual QA evidence.

Factual answers remain unchanged apart from whitespace. An explicit lexical
practice request may use new sentences and model translations; model
output never becomes textbook evidence or a KB assertion.
"""
from __future__ import annotations

import json
import re
from typing import Callable
from urllib import request

_STYLES = {"concise", "student", "comparison"}


def _format_verified_answer(answer: str, style: str) -> str:
    """Formatting only: zero new words, sentences, translations or sources."""
    # Blank lines around existing headings improve readability without adding
    # any sentence or changing KB/RAG facts. Ollama selects style, not content.
    if style == "student":
        return re.sub(
            r"(?m)(?<!\n)\n(?=\*\*(?:Chủ đề|Trọng tâm|Từ vựng|Mẫu câu|"
            r"Ví dụ|Kỹ năng|Nội dung|Hoạt động)\b)",
            "\n\n", answer,
        )
    if style == "comparison":
        return re.sub(r"\n{3,}", "\n\n", answer)
    return answer
_SYSTEM = (
    "Only select a language presentation style. "
    "Return JSON with key style, one of concise, student, comparison. "
    "Do not generate facts, definitions, translations, or a new answer."
)


def _ollama_style(query: str, source_mode: str) -> str:
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        schema={"type":"object","additionalProperties":False,
                "properties":{"style":{"type":"string","enum":sorted(_STYLES)}},
                "required":["style"]}
        result=cloud_provider.generate_json(
            [{"role":"system","content":_SYSTEM},
             {"role":"user","content":json.dumps({"question":query[:600],"source_mode":source_mode},ensure_ascii=False)}],
            schema,timeout=10,tokens=80)
        return result["style"]
    from src.question_answering.local_llm_v3 import _config
    model, endpoint, _, _, _ = _config()
    data = json.dumps({
        "model": model,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 90},
        "format": {
            "type": "object",
            "properties": {"style": {"type": "string", "enum": sorted(_STYLES)}},
            "required": ["style"], "additionalProperties": False,
        },
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": json.dumps({
                "question": query[:600], "source_mode": source_mode,
            }, ensure_ascii=False)},
        ],
    }, ensure_ascii=False).encode("utf8")
    req = request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=12) as response:
        message = json.load(response).get("message") or {}
    raw = str(message.get("content") or "").strip()
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return ""  # reject arbitrary prose from the model
    if not isinstance(obj, dict) or set(obj) != {"style"}:
        return ""
    return str(obj["style"]) if obj["style"] in _STYLES else ""


def language_assist(
    answer: str,
    *,
    question: str,
    source_mode: str,
    enabled: bool,
    has_evidence: bool = True,
    inference: Callable[[str, str], str] | None = None,
) -> tuple[str, dict]:
    telemetry = {
        "enabled": enabled, "role": "language_only",
        "called": False, "used": False, "status": "disabled",
    }
    if not enabled:
        return answer, telemetry
    if source_mode == "off" or not answer or not has_evidence:
        telemetry["status"] = "no_evidence"
        return answer, telemetry
    if inference is None:
        # Formatting is deterministic; reserve the small model for NLU,
        # translation and actual creative tasks.
        style = "comparison" if re.search(r"\b(?:so sánh|compare)\b",question,re.I) else "student"
        formatted = _format_verified_answer(answer,style)
        telemetry.update({"status":"deterministic_format","style":style,"changed":formatted!=answer})
        return formatted,telemetry
    telemetry["called"] = True
    try:
        style = inference(question, source_mode)
        if style not in _STYLES:
            telemetry["status"] = "rejected_invalid_language_output"
            return answer, telemetry
        # The model never writes a preface or factual answer: it only chooses
        # safe whitespace formatting for the existing evidence-backed answer.
        formatted = _format_verified_answer(answer, style)
        telemetry.update({
            "used": formatted != answer, "status": "applied",
            "style": style, "changed": formatted != answer,
        })
        return formatted, telemetry
    except (OSError, TimeoutError, ValueError, KeyError, TypeError):
        telemetry["status"] = "unavailable"
        return answer, telemetry


# Creative practice is a distinct output type. Explicit source retrieval,
# page/Unit provenance and strict textbook requests remain source-only.
_PRACTICE_SOURCE_ONLY = re.compile(
    r"\b(?:trích|trich|nguyên\s+văn|nguyen\s+van|có\s+nguồn|co\s+nguon|"
    r"nguồn\s+pdf|nguon\s+pdf|sourceblock|source\s+block|verbatim|"
    r"sourced|source-backed|citation|from\s+(?:the\s+)?(?:book|textbook|pdf)|"
    r"(?:trong|từ|tu|thuộc|thuoc)\s+(?:sách|sach|sgk|pdf|unit|lesson|trang)|"
    r"(?:unit|lesson|trang\s+pdf|pdf\s+page)\s*\d+)\b",re.I)
_RETRIEVAL_VERB = re.compile(r"\b(?:lấy|lay|tìm|tim|liệt\s+kê|liet\s+ke|find|retrieve|extract|list|show)\b",re.I)
_CREATIVE_VERB = re.compile(r"\b(?:đặt|dat|viết|viet|tạo|tao|sáng\s+tác|sang\s+tac|write|create|compose|generate)\b",re.I)


def practice_request(question, context=None):
    from src.question_answering.source_sentence_batch_v3 import parse_sentence_request, explicitly_creative
    from src.question_answering.lexical_intent_v3 import normalize_question
    q=normalize_question(question)
    if not explicitly_creative(q) or _PRACTICE_SOURCE_ONLY.search(q):
        return None
    req=parse_sentence_request(q,context)
    if not req or req.mode!="named" or not req.target_word or not 1<=req.count<=20:
        return None
    return req


def _practice_key(sentence):
    return " ".join(sentence.casefold().replace("’","'").split()).rstrip(".?!")


def _practice_context(term, sources, grade=None, volume=None, *, selected_graph=None, unit=None):
    """Read source-anchored vocabulary context once for both generation and translation.

    Use cached book Wordlist rows keyed by Dataset file metadata. Prefer the
    study book, then books providing examples, never an unanchored model
    definition. OCR hints remain suggestions rather than certified facts.
    """
    from src.rag.kb_adapter import KBDataReader
    from src.ingestion.grade_collections import ALL_VOLUMES
    from src.question_answering.source_glossary_v3 import normalize_headword, _visually_checked_overrides
    from src.question_answering.unit_source_glossary_v2 import _book_rows, _ledger
    from src.question_answering.unit_student_presentation_v5 import source_image_word_meanings
    from src.question_answering.unit_topic_translator_v1 import WORDS
    reader=KBDataReader()
    groups=[]
    if grade in ALL_VOLUMES:
        groups.append([(grade,v) for v in ALL_VOLUMES[grade] if volume is None or v==volume])
    groups.append(list(dict.fromkeys((g,v) for _,g,v,_ in sources)))
    if grade is None:
        groups.append([(g,v) for g,vs in ALL_VOLUMES.items() for v in vs if volume is None or v==volume])
    pos_names={"adj":"adjective","adjective":"adjective","v":"verb","verb":"verb",
               "n":"noun","noun":"noun","adv":"adverb","adverb":"adverb"}
    seen=set()
    for slots in groups:
        records=[]
        for g,v in slots:
            if (g,v) in seen or (grade is not None and g!=grade) or (volume is not None and v!=volume):continue
            seen.add((g,v))
            try:
                book=reader.registered_source(g,v)
                graph="urn:alphamini:kb-v3:source:"+book.source_sha256
                if selected_graph and graph!=selected_graph:continue
                st=book.dataset_path.stat()
                for row in _book_rows(book.source_sha256,g,v,st.st_size,st.st_mtime_ns):
                    if normalize_headword(row.word)!=term:continue
                    head=next((b for kind,b,_ in row.parts if kind=="headword"),None)
                    if not head:continue
                    raw_head = next((value for kind,_,value in row.parts if kind=="headword"),row.word)
                    tag=re.search(r"\((adj|adjective|v|verb|n|noun|adv|adverb)\.?\)",raw_head,re.I)
                    pos=pos_names[tag.group(1).casefold()] if tag else None
                    gloss,_,checked=_visually_checked_overrides(row)
                    if not gloss:
                        for item in _ledger(book.source_sha256).get("items",[]):
                            if (item.get("page"),item.get("headword_block"),item.get("raw_word"),item.get("raw_meaning"))==(row.page,head,row.word,row.meaning_ocr):
                                gloss=item.get("meaning_vi")
                                if gloss:checked=True;break
                    if not gloss and row.meaning_ocr:
                        visual=source_image_word_meanings({"source_graph":graph},[{"word":term}],
                            {term:{"wordlist_page":row.page,"wordlist_block":head,
                                   "meaning_vi":row.meaning_ocr,"status":"unreviewed_wordlist_ocr"}})
                        if visual.get(term):
                            gloss=visual[term].get("meaning_vi");checked=bool(gloss)
                    if not gloss:
                        # Reuse the actual Unit's source-pinned OCR repair, if
                        # available. Do not promote a model suggestion to Gold.
                        from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
                        from src.question_answering.unit_ocr_repair_overlay_v6 import repaired_word_meanings
                        from src.question_answering.unit_selected_gloss_final_v8 import selected_source_bound_glosses
                        from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms
                        profile_dir=reader.profiles_root/book.source_sha256
                        paths=[profile_dir/f"unit-{unit:02d}.json"] if unit and g==grade and (volume is None or volume==v) else sorted(profile_dir.glob("unit-*.json"))
                        for path in paths:
                            if not path.is_file():continue
                            profile=json.loads(path.read_text("utf8"))
                            if profile.get("source_graph")!=graph:continue
                            selected=[x for x in unit_wordlist_terms(profile,root=reader.datasets_root,maximum=100)
                                      if x["word"].casefold()==term and (x.get("source") or {}).get("block")==head]
                            if not selected:continue
                            book_gloss=book_wordlist_meanings(profile,selected)
                            repaired=repaired_word_meanings(profile,selected,book_gloss)
                            final=selected_source_bound_glosses(profile,selected,book_gloss)
                            candidate=(repaired.get(term) or final.get(term) or {}).get("meaning_vi")
                            if candidate:
                                gloss=candidate;checked=True;break
                    if not gloss and WORDS.get(term):
                        gloss=WORDS[term]
                    if not gloss:
                        gloss=row.meaning_ocr
                    if not isinstance(gloss,str) or not re.fullmatch(r"[A-Za-zÀ-ỹđĐ ,;()/-]{2,160}",gloss.strip()):
                        gloss=None
                    records.append({"grade":g,"volume":v,"page":row.page,"block":head,
                                    "graph":graph,"pos":pos,"gloss":gloss.strip(" ,;.") if gloss else None,
                                    "hint_status":"source_checked_not_gold" if checked else "wordlist_or_dictionary_hint"})
            except (OSError,ValueError,KeyError,TypeError):
                continue
        if records:
            tags={x["pos"] for x in records if x["pos"]}
            # Prefer image-checked meaning, then exact same-book hint;
            # conflicting books are not silently merged as one meaning.
            preferred=[x["gloss"] for x in records if x["hint_status"]=="source_checked_not_gold" and x["gloss"]]
            meanings=set(preferred or [x["gloss"] for x in records if x["gloss"]])
            gloss=next(iter(meanings)) if len(meanings)==1 else None
            examples=[]
            pattern=re.compile(r"(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",re.I)
            for g,v in dict.fromkeys((x["grade"],x["volume"]) for x in records):
                try:
                    book=reader.registered_source(g,v)
                    owners=reader._unit_pages(book)
                    for page in reader._dataset(book).get("pages",[]):
                        n=int(page["page_number"])
                        if n not in owners or (unit is not None and owners[n]!=unit):continue
                        for block in page.get("blocks",[]):
                            value=" ".join(str(block.get("normalized_text") or "").split())
                            if not 12<=len(value)<=240 or not pattern.search(value):continue
                            if not re.fullmatch(r"[A-Za-z0-9 ,.'’!?;:()/-]+",value):continue
                            if value not in examples:examples.append(value)
                            if len(examples)>=3:break
                        if len(examples)>=3:break
                except (OSError,ValueError,KeyError,TypeError):continue
                if len(examples)>=3:break
            return {"pos":next(iter(tags)) if len(tags)==1 else None,"gloss":gloss,
                    "anchors":records[:12],"context_examples":examples}
    # Curated language aid only when a genuine sentence contains the target.
    return {"pos":None,"gloss":WORDS.get(term) if sources else None,"anchors":[]}


def _practice_pos_hint(term,sources,grade=None,volume=None):
    return _practice_context(term,sources,grade,volume)["pos"]


def _practice_pos_matches(value,term,pos):
    if pos=="adjective":
        # Predicative or determiner-led attributive adjective frame.
        return bool(re.search(r"\b(?:am|is|are|was|were|be|looks?|seems?|feels?)\s+"
                              r"(?:(?:very|too|quite|rather|so|really|still|not)\s+)?"+re.escape(term)+r"\b",value,re.I)
                    or re.search(r"\b(?:a|an|the|my|your|our|their|his|her|this|that|these|those)\s+"
                                 +re.escape(term)+r"\s+[A-Za-z][A-Za-z-]*\b",value,re.I))
    if pos=="verb":
        return bool(re.search(r"\b(?:I|you|we|they|can|could|will|would|may|might|must|should|to|do|does|did|don't|doesn't|didn't)\s+"
                              r"(?:(?:not|really|often|always|usually|sometimes|never)\s+)?"+re.escape(term)+r"\b",value,re.I))
    return True


def _practice_sentence(value, term, pos=None):
    from src.question_answering.source_sentence_quality_v3 import sentence_term_usage_score
    if not isinstance(value,str) or "\n" in value or "\r" in value:
        return None
    value=" ".join(value.strip().split())
    # English single sentences, no markup, worksheet choices, URLs,
    # source/page claims, or invented provenance.
    if (not re.fullmatch(r"[A-Z][A-Za-z0-9 ,;'’\-]*[.!?]",value)
            or re.search(r"\b(?:SourceBlock|Global Success|PDF|textbook page)\b",value,re.I)
            or len(value.split())>25):
        return None
    if not _practice_pos_matches(value,term,pos):return None
    score=sentence_term_usage_score(value,term)
    if score is None:
        # The existing source gate has a finite-verb vocabulary. For a
        # printed verb POS, accept only a simple subject + exact verb frame
        # with a complement; never relax source-evidence validation.
        if not (pos=="verb" and re.fullmatch(
                r"(?:I|You|We|They)\s+(?:(?:really|often|always|usually|sometimes|never)\s+)?"
                +re.escape(term)+r"\s+[A-Za-z][A-Za-z ,'-]*[.!?]",value)):
            return None
    return value


def _source_practice_variants(term, sources, pos):
    """Grammar transformations of exact source clauses, not per-word answers.

    Do not invent a new noun/collocation. Only apply recognized, simple
    copular, modal, question and imperative frames. Generated text is not
    a SourceBlock. Unsupported structures simply yield no variants.
    """
    t=re.escape(term)
    families=[]
    def lower_subject(subject):
        return re.sub(r"^(The|A|An|This|That|These|Those|My|Your|Our|Their|He|She|It|We|They|You)\b",
                      lambda m:m.group().lower(),subject)
    def sentence(text):
        return text[0].upper()+text[1:] if text else text
    for original,*_ in sources:
        variants=[]
        # A complete subject + copula + adjective, e.g. a simple description.
        m=re.fullmatch(r"([A-Za-z][A-Za-z '-]{0,65})\s+(is|are|am|was|were)\s+("+t+r")\.",original,re.I)
        if m and pos=="adjective":
            subj,be,target=m.groups()
            if not re.search(r"\b(?:and|or|if|that|when|because|but)\b",subj,re.I):
                target=target.lower();bs=lower_subject(subj)
                past="were" if be.lower() in {"are","were"} else "was"
                present="are" if past=="were" else "am" if subj=="I" else "is"
                # For a definite plural noun phrase, vary quantifiers and
                # demonstratives without inventing a different collocation.
                noun=re.fullmatch(r"The\s+([A-Za-z][A-Za-z -]{1,40})",subj,re.I)
                if noun and present=="are":
                    head=noun.group(1)
                    variants.extend([f"Some {head} are {target}.",
                        f"These {head} are {target}.",f"Many {head} are {target}.",
                        f"Those {head} are {target}."])
                variants.extend([
                    f"{subj} {past} {target}.", f"{subj} may be {target}.",
                    f"I think {bs} {present} {target}.",
                    f"{subj} can be {target}.",f"{subj} might be {target}.",
                    f"I noticed that {bs} {past} {target}.",
                    f"{subj} {present} still {target}.",
                    f"{subj} {present} quite {target}.",
                    f"{subj} {present} very {target}.",
                    f"{subj} {present} really {target}.",
                    f"{subj} could be {target}.",
                    f"It seems that {bs} {present} {target}.",
                ])
        # A simple subject + modal + verb with an already observed complement.
        m=re.fullmatch(r"(?:I|You|We|They|He|She|It)\s+(?:can|could|will|would|may|might|should)\s+("+t+r")(?:\s+([A-Za-z][A-Za-z '-]{0,90}))?\.",original,re.I)
        if m and pos in ("verb",None):
            verb,complement=m.groups();phrase=verb.lower()+(" "+complement if complement else "")
            if not re.search(r"\b(?:if|because|when|although|that|but)\b",phrase,re.I):
                variants.extend([f"We can {phrase}.",f"They will {phrase}.",
                    f"Can you {phrase}?",f"I could {phrase}.",f"You may {phrase}.",
                    f"Will they {phrase}?",f"We might {phrase}."])
        # Negative imperative: retain negation and the entire complement.
        m=re.fullmatch(r"Don['’]t\s+("+t+r")\s+([A-Za-z][A-Za-z '-]{1,90})[.!]",original,re.I)
        if m and pos in ("verb",None):
            verb,rest=m.groups();phrase=verb.lower()+" "+rest
            # A determiner + one noun followed by an optional PP provides
            # a safe simple direct-object frame for a separate practice
            # question. It is a NEW sentence, not a shortened quotation.
            obj=re.fullmatch(r"((?:the|a|an|my|your|our|their|his|her)\s+[A-Za-z-]+)\s+(?:at|on|in|near|before|after|during)\s+.+",rest,re.I)
            if obj:
                core=verb.lower()+" "+obj.group(1)
                variants.extend([f"Can you {core}?",f"We can {core}.",
                                 f"They will {core}."])
            variants.extend([f"You must not {phrase}.",f"We should not {phrase}.",
                f"They should not {phrase}.",f"You should never {phrase}.",
                f"We must not {phrase}."])
        # Simple wh-question with do-support; preserve the observed complement.
        m=re.fullmatch(r"(What|Why|When|Where|How)\s+do\s+(I|you|we|they)\s+("+t+r")(?:\s+([A-Za-z][A-Za-z '-]{0,90}))?\?",original,re.I)
        if m and pos in ("verb",None):
            wh,_,verb,rest=m.groups();phrase=verb.lower()+(" "+rest if rest else "")
            referent=re.fullmatch(r"about\s+(it|this|that|them)",rest or "",re.I)
            if wh.casefold()=="what" and referent:
                core=verb.lower()+" "+referent.group(1).lower()
                variants.extend([f"Do you {core}?",f"I {core}."])
            variants.extend([f"{wh.title()} do they {phrase}?",f"{wh.title()} do we {phrase}?",
                f"{wh.title()} did you {phrase}?",f"{wh.title()} would you {phrase}?"])
        if variants:families.append(variants)
    # Interleave patterns from distinct source sentences for variety.
    for i in range(max((len(x) for x in families),default=0)):
        for family in families:
            if i<len(family):yield sentence(family[i])


def _practice_model(term, count, avoid, grade=None, attempt=0, pos=None, *, gloss=None, anchors=None):
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        model,endpoint,ctx,timeout=cloud_provider.model_for(),"",3072,18
    else:
        from src.question_answering.local_llm_v3 import _config
        model,endpoint,ctx,_,timeout=_config()
    payload={
        "model":model,"stream":False,"think":False,
        "format":"json",
        "options":{"temperature":0.4+0.15*attempt,"num_ctx":min(ctx,3072),
                   "num_predict":min(1200,120+count*42)},
        "messages":[
            {"role":"system","content":"You are an English language teacher. Output English ONLY. Never translate. Return JSON: {\"sentences\":[\"English sentence.\"]}."},
            {"role":"user","content":(
                f'Write {count} different complete English sentences containing "{term}" exactly once. '
                + (f'Use it as a {pos}. ' if pos else "")
                + (f'Use the same meaning as these English context excerpts: {json.dumps((anchors or [])[:3],ensure_ascii=True)}. ' if anchors else "")
                + (f'The Vietnamese definition is {gloss!r}; use that sense, but write in English only. ' if gloss else "")
                + (f'Avoid repeating: {json.dumps(avoid[:10],ensure_ascii=True)}. ' if avoid else "")
                + "Use 4 to 10 words per sentence, everyday situations, simple grammar. Each sentence must be written in English. Output only the JSON object.")}]}
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        schema={"type":"object","additionalProperties":False,
                "properties":{"sentences":{"type":"array","items":{"type":"string"},"maxItems":40}},
                "required":["sentences"]}
        value=cloud_provider.generate_json(payload["messages"],schema,
                                            timeout=min(timeout,18),tokens=min(1200,120+count*42))
        return value["sentences"][:40]
    req=request.Request(endpoint,data=json.dumps(payload,ensure_ascii=False).encode("utf8"),
                        headers={"Content-Type":"application/json"},method="POST")
    with request.urlopen(req,timeout=min(timeout,18)) as response:
        raw=response.read(128*1024+1)
    if len(raw)>128*1024:raise ValueError("practice_response_too_large")
    msg=json.loads(raw).get("message") or {}
    obj=json.loads(msg.get("content") or "")
    if not isinstance(obj,dict) or set(obj)!={"sentences"} or not isinstance(obj["sentences"],list):
        raise ValueError("invalid_practice_json")
    return obj["sentences"][:40]


def _practice_translation_valid(english, value, gloss=None, pos=None):
    """Validate structure, not semantic accuracy."""
    if not isinstance(value,str) or not 2<=len(value)<=350:
        return False
    if re.search(r"[\r\n<>*{}\[\]\x60]|https?://|(?:nguồn|source)\s*:",value,re.I):
        return False
    if not re.search(r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]",value,re.I):
        return False
    if english.rstrip().endswith("?")!=value.rstrip().endswith("?"):
        return False
    import unicodedata
    def fold(text):
        return "".join(c for c in unicodedata.normalize("NFKD",text.casefold().replace("đ","d"))
                       if not unicodedata.combining(c))
    en=english.casefold()
    vi=fold(value)
    if re.search(r"\b(?:cau hoi|ban dich|tieng viet|nghia|translation|english)\s*:",vi):
        return False
    if re.search(r"^(?:chao ban|xin chao|xin loi|rat tiec|day la ban dich|toi co the giup|cau nay|cau dich|tom tat)\b",vi):
        return False
    if re.search(r"\b(?:khong the dich|khong du thong tin|cung cap them thong tin|co gang dich|ban dich nhu sau)\b",vi):
        return False
    if len(value.split())>max(16,4*len(english.split())):
        return False
    english_words=re.findall(r"[a-z]+",en)
    if len(english_words)>=3 and re.search(r"\b"+re.escape(" ".join(english_words))+r"\b",
                                             " ".join(re.findall(r"[a-z]+",vi))):
        return False
    # Explicit possessive pronouns in these short teaching examples must
    # survive; allow natural Vietnamese forms without a literal "của".
    for pattern,expected in (
        (r"\bmy\b",r"\b(?:toi|minh|em|tao|cua to|cua minh)\b"),
        (r"\byour\b",r"\b(?:ban|em|anh|chi|cau|ong|ba|may)\b"),
        (r"\bour\b",r"\b(?:chung toi|chung ta|chung minh|chung em|chung to)\b"),
        (r"\btheir\b",r"\b(?:ho|chung|cac ban ay)\b"),
    ):
        if re.search(pattern,en) and not re.search(expected,vi):return False
    # When the original subject and its object have the same possessor,
    # a pronoun at the beginning of the translation is not evidence that
    # possession was preserved.
    if re.match(r"^\s*i\b",en) and re.search(r"\bmy\b",en):
        if not re.search(r"\b(?:cua toi|cua minh|cua em|cua to)\b",vi):return False
    if re.match(r"^\s*we\b",en) and re.search(r"\bour\b",en):
        if not re.search(r"\bcua (?:chung toi|chung ta|chung minh|chung em|chung to)\b",vi):return False
    # First-person plural must not be dropped or changed into singular.
    if re.match(r"^\s*we\b",en) and not re.search(r"\b(?:chung toi|chung ta|chung minh|chung em|chung to)\b",vi):
        return False
    if re.match(r"^\s*(?:this is|is this)\b",en) and not re.search(r"\b(?:day la|co phai day la|co phai la|nay la)\b",vi):
        return False
    # Permission questions must retain the first-person subject.
    # Do not accept a fluent Vietnamese question with reversed participants.
    if re.match(r"^\s*(?:may|can|could)\s+i\b",en):
        if not re.search(r"\b(?:toi|minh|em|con|to)\b",vi):return False
        if not re.search(r"\b(?:co the|duoc|xin phep|cho phep|cho)\b",vi):return False
    # Preserve the explicit action in an imperative/permission question
    # when the shared lexical resource has an unambiguous short gloss.
    verb_match=re.match(r"^\s*(?:(?:may|can|could)\s+i\s+)?([a-z]+)\s+(?:the|a|an|my|your|our|their|his|her)\b",en)
    if verb_match:
        from src.question_answering.unit_topic_translator_v1 import WORDS
        verb=verb_match.group(1)
        hint=WORDS.get(verb)
        if isinstance(hint,str):
            variants=[fold(x.strip()) for x in re.split(r"[,;/]",hint)]
            variants=[x for x in variants if re.fullmatch(r"[a-z ]{2,30}",x)]
            if variants and not any(re.search(r"(?<![a-z])"+re.escape(x)+r"(?![a-z])",vi) for x in variants):
                return False
    # Detect a small set of explicit quantifier/polarity mismatches.
    for pattern, expected in (
        (r"^\s*some\b",r"\b(?:mot so|vai|mot vai)\b"),
        (r"^\s*many\b",r"\b(?:nhieu|rat nhieu)\b"),
        (r"^\s*these\b",r"\b(?:nay)\b"),
        (r"^\s*those\b",r"\b(?:kia|do|ay)\b"),
        (r"\b(?:may|might|can|could)\s+be\b",r"\b(?:co the|co kha nang)\b"),
        (r"\b(?:don't|do not|must not|should not|never)\b",r"\b(?:khong|dung|chang|cam)\b"),
    ):
        if re.search(pattern,en) and not re.search(expected,vi):
            return False
    # Basic semantic invariants for short teaching sentences. This is
    # not a complete semantic equivalence checker.
    colors={"red":("do",),"green":("xanh",),"blue":("xanh",),"yellow":("vang",),
            "black":("den",),"white":("trang",),"pink":("hong",),"purple":("tim",),
            "brown":("nau",),"grey":("xam",),"gray":("xam",)}
    # Restrict to explicit color contexts to avoid e.g. Red Cross names.
    for color in colors:
        if re.search(r"\b(?:light|lights|colour|color|shirt|dress|bag|car)\s+(?:is|are|was|were)\s+"+color+r"\b|\b"+color+r"\s+(?:light|lights|shirt|dress|bag|car)\b",en):
            if not any(re.search(r"\b"+v+r"\b",vi) for v in colors[color]):return False
    for pattern,expected in (
        (r"^\s*they\b",r"\b(?:ho|chung|cac ban|cac em|nhung nguoi)\b"),
        (r"^\s*i\b",r"\b(?:toi|minh|em|tao|to)\b"),
        (r"^\s*she\b",r"\b(?:co ay|chi ay|ba ay|em ay|ban ay)\b"),
        (r"^\s*he\b",r"\b(?:anh ay|cau ay|ong ay|em ay|ban ay)\b"),
    ):
        if re.search(pattern,en) and not re.search(expected,vi):return False
    if re.search(r"\b(?:friend|friends)\b",en) and not re.search(r"\b(?:boyfriend|girlfriend)\b",en):
        if re.search(r"\bban (?:trai|gai)\b",vi):return False
    # Reuse the general language validator (calendar, quantities and
    # source concepts), rather than inventing word-specific answer fixtures.
    from src.question_answering.unit_language_validation_v1 import accepted_sentence_translation
    if accepted_sentence_translation(english,value) is None:return False
    if re.search(r"\b(?:was|were)\b",en) and re.match(r"^\s*(?:the|these|those|some|many)\b",en):
        if not re.search(r"\b(?:da|tung|truoc day|hoi do|luc do|ngay truoc)\b",vi):return False
    if re.match(r"^\s*(?:can|could|will|would)\s+you\b",en) and not re.search(r"\b(?:ban|em|anh|chi|cau|ong|ba)\b",vi):
        return False
    # Require a short, meaningful glossary stem for a single sense when
    # possible. No invented substitute or exact-word-only test is a semantic
    # proof; OCR may still be wrong and synonyms may be conservatively rejected.
    if pos in ("adjective","noun") and gloss:
        variants=[re.sub(r"[^a-z]","",fold(x)) for x in re.split(r"[,;]",gloss)]
        variants=[x for x in variants if 3<=len(x)<=24]
        folded_words=re.findall(r"[a-z]+",vi)
        stems={"".join(folded_words[i:j]) for i in range(len(folded_words))
               for j in range(i+1,min(len(folded_words),i+5)+1)}
        if variants and not any(x in stems for x in variants):return False
    return True


def _practice_gloss_hint(term,sources,grade=None,volume=None):
    return _practice_context(term,sources,grade,volume)["gloss"]


def _translate_practice_one(english, term, pos=None, gloss=None, attempt=0):
    """One independent inference per sentence; no copied examples or shared IDs."""
    import os
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        model,endpoint,ctx,timeout=cloud_provider.model_for("translation"),"",2048,8
    else:
        from src.llm.manager import config
        model,endpoint,ctx,_,timeout=config("translation")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}",model):
        raise ValueError("invalid_translation_model")
    # Short instructions work better on the 1.5B model; supply the
    # lexical hint before the exact sentence, never a different example.
    hint=f" Vocabulary: {term} = {gloss} (Vietnamese hint; restore accents if needed)." if gloss else ""
    prompts=(
        f"Translate to Vietnamese, only translation.{hint}\n{english}",
        f"Dịch nguyên câu sang tiếng Việt, giữ đúng chủ ngữ, sở hữu, lượng từ, thì và phủ định.{hint}\n{english}",
        f"English to Vietnamese. Preserve every detail, no explanation.{hint}\nEnglish: {english}\nVietnamese:",
    )
    prompt=prompts[min(attempt,2)]
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        schema={"type":"object","additionalProperties":False,
                "properties":{"translation":{"type":"string"}},"required":["translation"]}
        value=cloud_provider.generate_json(
            [{"role":"system","content":"Translate the exact English sentence to Vietnamese, keeping all meaning and negation. JSON only; field translation."},
             {"role":"user","content":prompt}],schema,task="translation",timeout=8,tokens=180)
        return value["translation"].strip().strip('"').strip()
    body={"model":model,"stream":False,"think":False,
          "options":{"temperature":0,"num_ctx":min(ctx,2048),"num_predict":150},
          "messages":[{"role":"user","content":prompt}]}
    req=request.Request(endpoint,data=json.dumps(body,ensure_ascii=False).encode("utf8"),
                        headers={"Content-Type":"application/json"},method="POST")
    with request.urlopen(req,timeout=min(timeout,8)) as response:
        raw=response.read(64*1024+1)
    if len(raw)>64*1024:raise ValueError("translation_response_too_large")
    value=(json.loads(raw).get("message") or {}).get("content")
    if not isinstance(value,str):raise ValueError("invalid_translation_output")
    return value.strip().strip('"').strip()


def translate_practice_sentences(sentences,term,pos=None,*,gloss=None,inference=None):
    """Independent requests, retry only rejected items, with a bounded deadline."""
    import time
    pending={str(i):sentence for i,sentence in enumerate(sentences,1)}
    accepted={}
    by_sentence={}
    start=time.monotonic()
    calls=0
    for attempt in range(3):
        for key,english in pending.items():
            if key in accepted:continue
            if english in by_sentence:
                accepted[key]=by_sentence[english]
                continue
            if time.monotonic()-start>30:break
            calls+=1
            try:
                if inference:
                    # Retain the injected test seam, always one exact ID.
                    result=inference({key:english},term,pos)
                    if not isinstance(result,dict) or set(result)!={key}:continue
                    value=result[key]
                else:
                    value=_translate_practice_one(english,term,pos,gloss,attempt)
                if _practice_translation_valid(english,value,gloss,pos):
                    accepted[key]=value.strip()
                    by_sentence[english]=accepted[key]
            except (OSError,TimeoutError,ValueError,KeyError,TypeError):
                continue
    return accepted,calls


def complete_sentence_practice(outcome, req, *, enabled, grade=None, volume=None, unit=None, selected_graph=None, inference=None, translation_inference=None):
    """Add creative examples after retrieval; never write RDF or cite generated text.

    Only previously returned and checked source evidence is eligible. The
    generated list is kept outside evidence, source rows and reference context.
    """
    term=req.target_word; count=req.count
    source=[];generated=[];seen=set()
    telemetry={"enabled":enabled,"role":"sentence_practice","called":False,"used":False,
               "status":"source_only","requested":count,"source_count":0,"generated_count":0,
               "generated_sentences":[],"target":term}
    if outcome.source_mode=="off":
        telemetry["status"]="sources_disabled"
        return outcome.answer_text,telemetry
    # Keep explicit invalid scope errors rather than paper over them.
    if outcome.kb_error and outcome.kb_error not in ("usage_examples_not_found",):
        if outcome.kb is not None and not getattr(outcome.kb,"rows",None):
            telemetry["status"]="source_scope_or_query_error"
            return outcome.answer_text,telemetry
    for e in outcome.evidence:
        raw=e.get("raw") or {}
        if raw.get("source")=="rag_kb_source":
            if raw.get("evidence_role")!="exact_named_sentence" or raw.get("word")!=term:continue
            value=raw.get("sentence")
            page=raw.get("pdf_page")
        else:
            if raw.get("kind")!="usage_example" or raw.get("word")!=term or not raw.get("block") or not raw.get("graph"):continue
            value=raw.get("display_label")
            page=raw.get("page")
        # Source dialogue labels are literal source text. Keep them when
        # displaying, but exclude ambiguous worksheet-choice sentences.
        # A dialogue speaker prefix is not part of the actual utterance.
        # The displayed text remains an exact substring of its source.
        if isinstance(value,str):
            value=re.sub(r"^[A-Z](?:[a-z]{0,18})\s*:\s*","",value)
        value=_practice_sentence(value,term)
        if not value:continue
        key=_practice_key(value)
        if key in seen:continue
        try:
            g,v,n=int(raw["grade"]),int(raw["volume"]),int(page)
        except (ValueError,TypeError,KeyError):continue
        seen.add(key);source.append((value,g,v,n))
        if len(source)>=count:break
    telemetry["source_count"]=len(source)
    hints={"pos":None,"gloss":None,"anchors":[]}
    if enabled:
        try:hints=_practice_context(term,source,grade,volume,selected_graph=selected_graph,unit=unit)
        except (OSError,ValueError,KeyError,TypeError):pass
    pos=hints["pos"];gloss=hints["gloss"]
    telemetry["part_of_speech_hint"]=pos
    telemetry["lexical_context"]=hints
    telemetry["model_generated_count"]=0
    telemetry["grammar_variant_count"]=0
    if len(source)<count and enabled:
        # Require at least one authenticated example or exact Wordlist row.
        # No new vocabulary is claimed to come from the corpus on zero evidence.
        if not source and not hints["anchors"]:
            telemetry["status"]="no_grounded_practice_context"
        else:
            telemetry["called"]=True
            anchors=[x[0] for x in source]
            for attempt in range(2):
                remaining=count-len(source)-len(generated)
                if remaining<=0:break
                try:
                    args=(term,min(20,remaining+3),anchors+generated,grade,attempt,pos)
                    candidates=inference(*args) if inference else _practice_model(*args,gloss=gloss,anchors=anchors or hints.get("context_examples",[]))
                except (OSError,TimeoutError,ValueError,TypeError,KeyError):
                    telemetry["status"]="model_unavailable_or_invalid"
                    break
                if not isinstance(candidates,list):continue
                for candidate in candidates:
                    value=_practice_sentence(candidate,term,pos)
                    if not value or _practice_key(value) in seen:continue
                    if len(re.findall(r"(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",value,re.I))!=1:continue
                    seen.add(_practice_key(value));generated.append(value)
                    telemetry["model_generated_count"]+=1
                    if len(source)+len(generated)>=count:break
            for candidate in _source_practice_variants(term,source,pos):
                if len(source)+len(generated)>=count:break
                value=_practice_sentence(candidate,term,pos)
                if not value or _practice_key(value) in seen:continue
                seen.add(_practice_key(value));generated.append(value)
                telemetry["grammar_variant_count"]+=1
            telemetry["used"]=bool(telemetry["model_generated_count"])
            if len(source)+len(generated)==count:telemetry["status"]="complete"
            elif telemetry["status"]!="model_unavailable_or_invalid":telemetry["status"]="partial_model_output"
    elif len(source)>=count:
        telemetry["status"]="complete_from_source"
    else:
        telemetry["status"]="generation_disabled"
    telemetry["generated_count"]=len(generated)
    telemetry["generated_sentences"]=generated
    total=len(source)+len(generated)
    quantity=f"{total}/{count}" if req.count_explicit else str(total)
    lines=[f"**{quantity} câu với từ “{term}”**", ""]
    translations={}
    telemetry["translation_count"]=0
    telemetry["translation_status"]="disabled" if not enabled else "no_sentences"
    if enabled and total:
        translations,calls=translate_practice_sentences(
            [x[0] for x in source]+generated,term,pos,gloss=gloss,inference=translation_inference)
        telemetry["translation_count"]=len(translations)
        telemetry["translation_calls"]=calls
        telemetry["translation_status"]="complete" if len(translations)==total else "partial"
        telemetry["translations_vi"]=translations
        telemetry["called"]=telemetry["called"] or bool(calls)
        telemetry["used"]=telemetry["used"] or bool(translations)
    # Keep translations separate from evidence and original English.
    for i,(sentence,g,v,n) in enumerate(source,1):
        lines.append(f"{i}. **{sentence}**")
        if str(i) in translations:lines.append(f"   Nghĩa: {translations[str(i)]}")
        elif enabled:lines.append("   Bản dịch: Chưa đạt kiểm tra.")
        lines.append(f"   Nguồn: Lớp {g}, tập {v}, trang PDF {n}.")
        lines.append("")
    if generated:lines.append("**Câu luyện tập mới (AI tạo, không trích sách):**")
    for i,sentence in enumerate(generated,len(source)+1):
        lines.append(f"{i}. **{sentence}**")
        if str(i) in translations:lines.append(f"   Nghĩa: {translations[str(i)]}")
        elif enabled:lines.append("   Bản dịch: Chưa đạt kiểm tra.")
        lines.append("")
    if enabled and total and len(translations)<total:
        lines.append(f"Ollama chưa có bản dịch phù hợp cho {total-len(translations)} câu; giữ nguyên tiếng Anh.")
    if total<count:
        lines.extend(["",f"Còn thiếu {count-total} câu. "+
            ("Bật Ollama để tự đặt thêm câu luyện tập." if not enabled else
             "Chưa tạo đủ câu vượt qua bộ kiểm tra; không tự chèn câu sai.")])
    return "\n".join(lines),telemetry
