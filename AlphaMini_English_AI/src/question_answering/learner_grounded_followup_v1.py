"""Ground generated exercises in verified lexical/Unit records, not canned sentences."""
import json,re
from .semantic_facets_v3 import fold

def generate_examples(words, previous=(), *, grade=None, meanings=None):
    from src.llm import manager
    from src.web import chat_tutor_conversation_v1 as tutor
    level=int(grade or 3)
    max_words=7 if level<=2 else 10 if level<=5 else 20
    pedagogy=("Use very basic everyday vocabulary and the simple present. "
              if level<=2 else "Use short, easy, age-appropriate vocabulary. " if level<=5 else
              "Use vocabulary and syntax appropriate to secondary pupils. ")
    system=("You teach English to school pupils. Write ONE complete grammatical English sentence "
            f"containing the requested word, at most {max_words} words. "+pedagogy+
            "Match the learner's grade and supplied meaning if available. Return JSON reply_en with the whole sentence. "
            "No translation or textbook quotation. Do not repeat any previous example.")
    if not tutor._GATE.acquire(blocking=False):return {},False
    examples={};called=False
    try:
        model=manager.settings()["default_model"]
        for word in words:
            for retry in range(2):
                prompt=f"Write a sentence using {word!r}. Learner grade: {grade or 'primary'}."
                if meanings and meanings.get(word):
                    prompt+=" The word has the following verified sense: "+json.dumps(meanings[word],ensure_ascii=False)
                if previous:prompt+=" Do not use these previous sentences: "+json.dumps(list(previous),ensure_ascii=False)
                if retry:prompt+=" Return a shorter, different, full sentence."
                called=True
                data=manager.generate_local_json(model,[{"role":"system","content":system},{"role":"user","content":prompt}],tutor._EN_DIALOGUE_SCHEMA,timeout=15,context=8192,tokens=110)
                val=tutor._clean(data.get("reply_en"),limit=180)
                if (val and re.search(r"(?<![A-Za-z])"+re.escape(word)+r"(?:s|es)?(?![A-Za-z])",val,re.I)
                        and fold(val) not in {fold(v) for v in previous} and re.search(r"[.!?]$",val)
                        and 3<=len(val.split())<=max_words and not re.search(r"[\u00c0-\u1ef9\u0110\u0111]",val)):
                    examples[word]=val;break
        return examples,called
    except (OSError,TypeError,ValueError,KeyError,AttributeError):return examples,called
    finally:tutor._GATE.release()


def _verified_field(row,field,status):
    val=row.get(field)
    flag=str(row.get(status) or "").casefold()
    return val if val and flag and not any(x in flag for x in
        ("unchecked","missing","unverified","ai_suggested","ai_draft","printed_wordlist_ocr","not_found")) else None


def _identity(row):
    return tuple(str(row.get(k) or "") for k in ("graph","unit_number","page","block","word"))


def _scope_ok(row,grade,unit,graph):
    return ((not graph or row.get("graph")==graph)
            and (grade is None or str(row.get("grade"))==str(grade))
            and (unit is None or str(row.get("unit_number") or row.get("unit"))==str(unit)))


def make_lexical_memory(rows,examples=None,selected_word=None):
    """Private, full Wordlist records: never use these to expose omitted facets."""
    items=[];seen=set()
    for row in rows or []:
        if row.get("kind")!="vocabulary" or not row.get("word"):continue
        key=_identity(row)
        if key in seen:continue
        seen.add(key)
        ex=(examples or {}).get(row["word"])
        items.append({"word":row["word"],"meaning":_verified_field(row,"meaning","meaning_status"),
                      "row":row,"example":ex,"examples":[ex] if ex else []})
    if not items:return None
    words={x["word"] for x in items}
    return {"kind":"grounded_generated_vocab","items":items,
            "selected_word":selected_word if selected_word in words else next(iter(words)) if len(words)==1 else None}


def _simple_word(value):
    from .source_glossary_v3 import normalize_headword
    return normalize_headword(str(value or ""))


def _rebind(raw,word,reader,cache,*,grade=None,unit=None,graph=None):
    """Re-read a current exact Wordlist record for the historical source anchor.

    Stored context/evidence establishes a candidate, never an authoritative gloss.
    The original grade, volume, graph and physical block must still match.
    """
    from src.web.chat_vocab_ordinal_memory import anchored_physical_row
    if not isinstance(raw,dict):return None
    if "unit_vocab_row" in raw:
        from src.web.chat_dialogue_followups_v1 import verified_rag_word
        raw=verified_rag_word(raw,selected_graph=graph,grade_scope=grade,unit_scope=unit)
        if not raw:return None
    if not _scope_ok(raw,grade,unit,graph):return None
    if raw.get("kind") not in (None,"vocabulary","wordlist_proof"):return None
    word=_simple_word(word)
    if not re.fullmatch(r"[a-z][a-z '’-]{0,75}",word,re.I):return None
    if raw.get("word") and _simple_word(raw["word"])!=word:return None
    try:
        g,v=int(raw["grade"]),int(raw["volume"])
        source=reader.registered_source(g,v)
        if raw.get("graph")!="urn:alphamini:kb-v3:source:"+source.source_sha256:return None
        original=anchored_physical_row(dict(raw,word=word))
        if not original:return None
        u=int(raw.get("unit_number") or raw.get("unit") or 0)
        if not u:
            # No verified Unit reference: the physical word is enough for an
            # original usage exercise, but never for recovering an unseen gloss.
            return {k:v for k,v in dict(original,kind="vocabulary",word=word).items()
                    if k not in {"meaning","meaning_status","pronunciation","pronunciation_status",
                                 "glossary_source","glossary_blocks","glossary_graph","_anchors",
                                 "ipa","meaning_vi","gloss","glossary_meaning"}}
        from .source_scoped_learning_v1 import LearningRequest,collect
        key=(g,v,u,raw["graph"])
        if key not in cache:
            cache[key],_=collect(LearningRequest("vocab",g,v,u,True,True),reader,selected_graph=raw["graph"])
        for row in cache[key]:
            if _simple_word(row.get("word"))!=word or row.get("graph")!=raw["graph"]:continue
            anchors={(str(n),str(bid)) for n,bid,_ in row.get("_anchors") or []}
            anchors.add((str(row.get("page")),str(row.get("block"))))
            if (str(raw.get("page")),str(raw.get("block"))) not in anchors:continue
            return dict(row,unit_number=str(u))
    except (OSError,KeyError,ValueError,TypeError,AttributeError):pass
    return None


def restore_lexical_memory(earlier,*,grade=None,unit=None,graph=None,reader=None):
    """Recover only the latest compatible lexical task, including old sessions.

    Caller supplies scoped_chat_history. Do not look behind a substantive new
    topic, another source scope, or a newer explicit but unsuccessful lookup.
    A single courtesy acknowledgment is transparent.
    """
    from src.rag.kb_adapter import KBDataReader
    from .lexical_intent_v3 import parse_lexical_question
    reader=reader or KBDataReader()
    cache={};courtesy=0
    for index in range(len(earlier)-1,-1,-1):
        msg=earlier[index]
        if msg.get("role")!="assistant":continue
        meta=msg.get("meta") or {}
        user=next((m.get("content","") for m in reversed(earlier[:index]) if m.get("role")=="user"),"")
        old=meta.get("grounded_lexical_memory") or meta.get("learner_example_memory")
        if isinstance(old,dict) and old.get("kind")=="grounded_generated_vocab":
            items=[]
            for item in old.get("items") or []:
                if not isinstance(item,dict):continue
                row=_rebind(item.get("row"),item.get("word"),reader,cache,grade=grade,unit=unit,graph=graph)
                if row is None:continue
                examples=[v for v in item.get("examples") or [] if isinstance(v,str) and 0<len(v)<=180]
                if isinstance(item.get("example"),str) and item["example"] not in examples:examples.append(item["example"])
                items.append({"word":row["word"],"row":row,
                              "meaning":_verified_field(row,"meaning","meaning_status"),
                              "example":examples[-1] if examples else None,"examples":examples[-12:]})
            if items:
                words={x["word"] for x in items}
                selected=old.get("selected_word")
                return {"kind":"grounded_generated_vocab","items":items,
                        "selected_word":selected if selected in words else next(iter(words)) if len(words)==1 else None}
            return None
        if meta.get("error"):return None
        intent=meta.get("intent")
        if intent in {"GET_WORD_ENTRY","GET_WORD_MEANING","GET_WORD_PRONUNCIATION",
                      "GET_VOCAB","GET_VOCAB_MEANING","GET_VOCAB_PRONUNCIATION",
                      "LEARNER_COMPOSED_QA"}:
            parsed=parse_lexical_question(user) if isinstance(user,str) else None
            explicit=parsed.term if parsed else None
            single=intent in {"GET_WORD_ENTRY","GET_WORD_MEANING","GET_WORD_PRONUNCIATION"}
            state=meta.get("qa_context_v3") or {}
            # For old single-word turns without raw.word, require the explicit
            # paired user request and matching saved lexical target.
            if not explicit or _simple_word(explicit)!=_simple_word(state.get("lexical_term")):
                explicit=None
            rows=[]
            for item in (meta.get("evidence") or [])[:120]:
                raw=item.get("raw") if isinstance(item,dict) else None
                if not isinstance(raw,dict) or raw.get("kind")=="wordlist_proof":continue
                word=raw.get("word") or (raw.get("unit_vocab_row") or {}).get("word") or (explicit if single else None)
                if not word or (single and explicit and _simple_word(word)!=_simple_word(explicit)):continue
                row=_rebind(raw,word,reader,cache,grade=grade,unit=unit,graph=graph)
                if row:rows.append(row)
            return make_lexical_memory(rows)
        if courtesy<1 and intent=="TUTOR_CONVERSATION" and re.fullmatch(
                r"(?:da\s+)?(?:cam on|thanks|thank you|thank you very much)(?:\s+(?:a|nhe|ban|thay|co|mini))?[.!? ]*",fold(user)):
            courtesy+=1;continue
        return None
    return None


def append_examples(req,answer,rows,enabled,*,memory_rows=None):
    memory=make_lexical_memory(memory_rows if memory_rows is not None else rows)
    items=(memory or {}).get("items") or []
    words=list(dict.fromkeys(x["word"] for x in items))
    meanings={x["word"]:x["meaning"] for x in items if x.get("meaning")}
    # Ambiguous repeated senses remain unselected. Prompt gets a gloss only
    # when the verified records agree.
    meanings={w:m for w,m in meanings.items() if all(x.get("meaning")==m for x in items if x["word"]==w)}
    examples,called=generate_examples(words,grade=req.grade,meanings=meanings) if enabled and words else ({},False)
    full=make_lexical_memory(memory_rows if memory_rows is not None else rows,examples)
    lines=[answer,"","**Ví dụ tự tạo bằng AI (không trích nguyên văn sách):**"]
    for w in req.words:
        if w in words: lines.append(f"- {w}: {examples.get(w) or 'Chưa tạo được ví dụ phù hợp.'}")
        else: lines.append(f"- {w}: Chưa có căn cứ trong lớp đã chọn để tạo ví dụ theo sách.")
    return "\n".join(lines),full,called,len(examples)==len(words) and bool(words)


def _reference_intent(question):
    """Bounded relative lexical intents; never reinterpret an arbitrary topic."""
    from .entity_linker import link_entities
    q=fold(question)
    entity=link_entities(question)
    if entity.grades or entity.volumes or entity.units or entity.pages or entity.lessons:return None
    # A gloss may identify the desired term while the requested facet is IPA,
    # not another meaning lookup. Retain the whole verified lexical set.
    m=re.search(r"\b(?:tu(?: ban dau| con lai| tren| do| nay| nao)? co nghia(?: la)? (.+?) (?:thi )?(?:doc|phat am|phien am)(?: sao| the nao| la gi)?|(?:how (?:do (?:i|you) )?(?:pronounce|say)|pronunciation of) (?:the )?word (?:that )?means (.+?))(?:[?!.]|\s+(?:khong|dung|do not|don t|no)\b.*|$)",q)
    if m:
        return "pronunciation_selection",(m[1] or m[2]).strip(" '“”?.!")
    m=re.search(r"(?:\bwhich\s+(?:(?:of\s+)?(?:these|those)(?:\s+(?:words?|ones?))?|(?:of\s+)?the(?:\s+\w+){0,3}\s+(?:words?|ones?)|(?:word|one)(?:\s+(?:above|from\s+the\s+(?:previous\s+)?list|we\s+just\s+discussed))?)\s+(?:means?|is|translates?\s+(?:as|to))|\btu\s+nao\s+(?:trong\s+(?:so\s+)?(?:cac|nhung|hai|ba|bon|nam|\d+)\s+tu(?:\s+(?:tren|do|nay))?\s+)?(?:co\s+)?nghia\s*(?:la)?|\btrong\s+(?:so\s+)?(?:cac|nhung|hai|ba|bon|nam|\d+)\s+tu(?:\s+(?:tren|do|nay))?\s+(?:thi\s+)?tu\s+nao\s+(?:co\s+)?nghia\s*(?:la)?)\s+(.+?)[?!.]*$",q)
    if m:
        relative=bool(re.search(r"\b(?:which|trong|cac tu|nhung tu|tu tren|tu do)\b",q))
        return ("meaning_selection" if relative else "meaning_selection_generic"),m[1].strip(" '\"“”‘’?.!")
    ordinal=re.search(r"\b(?:ipa|pronunciation|phien am|phat am) (?:of |cua )?(?:the |tu )?(first|second|third|fourth|fifth|thu nhat|thu hai|thu ba|thu tu|thu nam) (?:word|term|tu)?",q)
    if ordinal:
        return "ordinal_pronunciation",{"first":1,"second":2,"third":3,"fourth":4,"fifth":5,"thu nhat":1,"thu hai":2,"thu ba":3,"thu tu":4,"thu nam":5}[ordinal[1]]
    # Pronoun-only facet questions must resolve the currently selected lexical
    # record, not sample the words "what", "about" or "its" from the corpus.
    if re.fullmatch(r"(?:(?:and |now |what about |how about |give me |tell me |show me |only |just |what is )*)(?:its|that word s|this word s|the word s) (?:ipa|pronunciation)",q) or re.fullmatch(r"(?:(?:con|roi|cho minh|cho em) )?(?:ipa|phien am|phat am) (?:cua )?(?:tu do|tu nay|no)",q):
        return "selected_pronunciation",None
    # Generic 'another example' only when memory exists. Explicit deictic
    # requests get a clarification when memory is gone; never search a list.
    reference=bool(re.search(
        r"\b(?:tu (?:do|ay|nay|tren|vua (?:noi|hoi|thao luan|hoc))|that word|this word|(?:the )?same word|the word (?:we|you|i) (?:just )?(?:discussed|mentioned|learned|asked(?: about)?)|the (?:last|previous) (?:word|term)|(?:using|with|about) it|(?:dung|voi|ve) no)\b",q))
    example=bool(re.search(r"\b(?:vi du|dat(?: mot| \d+)? cau|tao(?: mot| \d+)? cau|cau(?: tieng anh)? khac|(?:english )?examples?|(?:english )?sentences?)\b",q))
    plural=bool(re.search(r"\b(?:each of (?:these|those|the)(?: (?:two|three|four|five|\d+))? words|each (?:of the )?(?:words|terms)|both (?:of (?:these|those|the) )?words|all (?:these|those|the) words|moi(?: mot)? (?:trong so )?(?:cac|nhung|hai|ba|bon|\d+) tu|(?:moi|tung) tu(?: tren| do| nay)?)\b",q))
    if example and plural:
        # An explicit named lexical task in the CURRENT message takes
        # precedence over any prior set. "Meaning of X and IPA of Y, one
        # example each" belongs to the composed current-facet parser, not
        # an elliptical follow-up using memory (which might be absent/stale).
        from .learner_composed_qa_v1 import _ordered_facets
        facets,issue=_ordered_facets(question.casefold())
        if facets or issue:return None
        count_match=re.search(r"\b(one|two|three|four|five|mot|hai|ba|bon|nam|\d+) (?:new |different |fresh |english )*(?:examples?|sentences?|vi du|cau)\b",q)
        counts={"one":1,"two":2,"three":3,"four":4,"five":5,"mot":1,"hai":2,"ba":3,"bon":4,"nam":5}
        count=counts.get(count_match[1],int(count_match[1]) if count_match[1].isdigit() else 1) if count_match else 1
        return "example_each",max(1,min(3,count))
    if reference and example:return "example",None
    # A request to compose one bilingual practice sentence is not a request
    # for a list of printed textbook quotations. Support an explicitly named
    # term, but never reinterpret source quotation or plural requests.
    named=re.fullmatch(r"(?:please )?(?:give|show|make|write|create|compose)(?: me)? (?:a|an|one|1) (?:new |fresh |original |english )*(?:example|sentence) (?:with|using|for) ([a-z][a-z '’-]{0,40}?) (?:and|with) (?:its |the |a )?vietnamese translation[.!? ]*",q)
    if not named:
        named=re.fullmatch(r"(?:cho|dat|viet|tao)(?: em|minh|toi)? (?:mot|1) (?:vi du|cau(?: tieng anh)?) (?:voi|dung) (?:tu )?([a-z][a-z '’-]{0,40}?) (?:va|kem) (?:dich(?: sang tieng viet)?|ban dich tieng viet)[.!? ]*",q)
    if named and not re.search(r"\b(?:source|textbook|pdf|trich sach|tu sach)\b",q):
        return "example_named",_simple_word(named[1].strip(" '"))
    if example and re.fullmatch(r"(?:please )?(?:(?:give|show|write|make)(?: me)? (?:a |an |one )?(?:fresh |new |another )?(?:english )?(?:example|sentence)|(?:cho|tao|dat)(?: em|minh| toi)? (?:mot )?(?:vi du|cau)(?: tieng anh)? khac)[.!? ]*",q):
        return "example_generic",None
    return None


def _gloss_matches(meaning,target):
    if not meaning:return False
    value=fold(str(meaning)).strip(" '\"“”‘’?.!")
    target=fold(target).strip(" '\"“”‘’?.!")
    # Whole verified gloss or one explicitly separated sense; no substring
    # guess and no translation via LLM. Parenthetical usage notes allowed.
    choices={value}
    for variant in re.split(r"[,;/]",str(meaning)):
        variant=variant.strip()
        if variant:
            choices.add(fold(variant).strip())
            choices.add(fold(re.sub(r"\s*\([^()]*\)\s*$","",variant)).strip())
    return bool(target) and target in choices


def _public_rows(row,facet):
    # Keep only explicitly requested facts and their proof. Exact membership
    # is sufficient to generate an original example, not to claim a PDF quote.
    out={k:v for k,v in row.items() if k!="_anchors"}
    if facet!="meaning":
        for key in ("meaning","meaning_status","meaning_vi","gloss","glossary_meaning","glossary_blocks","glossary_source","glossary_graph"):
            out.pop(key,None)
    if facet!="pronunciation":
        for key in ("pronunciation","pronunciation_status","ipa"):
            out.pop(key,None)
    result=[out]
    if facet=="meaning":
        m=re.fullmatch(r"trang PDF (\d+)",str(row.get("glossary_source") or ""))
        for n,bid,label in row.get("_anchors") or []:
            if m and int(n)==int(m[1]) and bid in row.get("glossary_blocks",[]) and (str(n),bid)!=(str(row.get("page")),row.get("block")):
                result.append(dict(out,page=str(n),block=bid,label=label,kind="wordlist_proof"))
    return result


def lexical_followup(q,memory,enabled):
    intent=_reference_intent(q)
    if not intent:return None
    kind,target=intent
    explicit_bilingual=(kind=="example_named")
    if kind=="example_named":
        if not isinstance(memory,dict) or memory.get("kind")!="grounded_generated_vocab":
            return "Em muốn đặt câu với từ này ở lớp và Unit nào? Hãy chọn bài hoặc tra từ trước nhé.",None,[],False
        matching=[i for i in memory.get("items",[]) if _simple_word(i.get("word"))==target]
        if not matching:
            return "Mình chưa xác minh từ này trong ngữ cảnh hiện tại. Em hãy chọn bài hoặc tra nghĩa của từ trước nhé.",memory,[],False
        memory={**memory,"selected_word":matching[0]["word"]}
        kind="example"
    if not isinstance(memory,dict) or memory.get("kind")!="grounded_generated_vocab":
        if kind in {"example_generic","meaning_selection_generic"}:return None
        return "Em muốn hỏi về từ nào? Hãy nêu rõ từ tiếng Anh hoặc tra từ cụ thể trước nhé.",None,[],False
    items=memory.get("items") or []
    if kind in {"ordinal_pronunciation","selected_pronunciation"}:
        words=list(dict.fromkeys(x["word"] for x in items))
        if kind=="ordinal_pronunciation":
            if not 1<=target<=len(words):return "Không có mục từ ở vị trí này.",memory,[],False
            word=words[target-1]
        else:
            word=memory.get("selected_word") or (words[0] if len(words)==1 else None)
            if not word:return "Em muốn nghe cách phát âm của từ nào trong danh sách trước?",memory,[],False
        hits=[x for x in items if x["word"]==word];chosen=hits[0];r=chosen["row"]
        ipa=_verified_field(r,"pronunciation","pronunciation_status")
        if not ipa:return "Mình chưa xác minh được cách phát âm của từ này.",memory,[],False
        memory={**memory,"selected_word":word}
        return f"**{word}**: IPA {ipa}. Nguồn: lớp {r['grade']}, tập {r['volume']}, {r.get('glossary_source') or 'PDF trang '+str(r['page'])}.",memory,_public_rows(r,"pronunciation"),False
    if kind in {"meaning_selection","meaning_selection_generic","pronunciation_selection"}:
        hits=[x for x in items if _gloss_matches(x.get("meaning"),target)]
        distinct={_simple_word(x["word"]) for x in hits}
        if len(distinct)==1:
            x=hits[0];r=x["row"];memory={**memory,"selected_word":x["word"]}
            if kind=="pronunciation_selection":
                ipa=_verified_field(r,"pronunciation","pronunciation_status")
                if not ipa:return "Mình chưa xác minh được cách phát âm của từ này.",memory,[],False
                note=" (tham khảo)" if "reference" in str(r.get("pronunciation_status") or "") else ""
                return (f'**{x["word"]}**: IPA {ipa}{note}. Nguồn: lớp {r["grade"]}, tập {r["volume"]}, {r.get("glossary_source") or "PDF trang "+str(r["page"])}.',memory,_public_rows(r,"pronunciation"),False)
            answer=f'**{x["word"]}** nghĩa là {x["meaning"]}. Nguồn: lớp {r["grade"]}, tập {r["volume"]}, {r.get("glossary_source") or "PDF trang "+str(r["page"])}.'
            return answer,memory,_public_rows(r,"meaning"),False
        if hits:
            return "Nhiều từ trong danh sách trước có nghĩa này: "+", ".join(dict.fromkeys(x["word"] for x in hits))+". Em muốn chọn từ nào?",memory,[],False
        return "Chưa tìm thấy nghĩa này trong các từ đã xác minh ở lượt trước. Em hãy nêu rõ từ cần hỏi.",memory,[],False
    if kind=="example_each":
        if not enabled:return "Mình chưa tạo được ví dụ mới khi phần hội thoại đang tắt.",memory,[],False
        words=list(dict.fromkeys(x["word"] for x in items))
        chosen={}
        for word in words:
            matching=[x for x in items if x["word"]==word]
            if len({x.get("meaning") for x in matching})==1:chosen[word]=matching[0]
        if len(chosen)!=len(words):
            return "Có từ mang nhiều nghĩa trong danh sách. Em muốn luyện theo nghĩa nào?",memory,[],False
        old=list(dict.fromkeys(v for i in items for v in (i.get("examples") or [])))[-24:]
        made={w:[] for w in words};called=False
        for _ in range(int(target)):
            new,c=generate_examples(words,old,grade=int(items[0]["row"]["grade"]),meanings={w:chosen[w].get("meaning") for w in words})
            called=called or c
            for w,val in new.items():
                made[w].append(val);old.append(val)
        lines=["**Ví dụ tự tạo mới (không trích sách):**"];rows=[];updated=[]
        for w in words:
            for val in made[w]:lines.append(f"- {w}: {val}")
            if len(made[w])<int(target):lines.append(f"- {w}: Mình chưa tạo đủ ví dụ mới phù hợp.")
            if made[w]:rows.extend(_public_rows(chosen[w]["row"],"example"))
        for i in items:
            vals=made.get(i["word"]) or []
            updated.append({**i,"examples":list(dict.fromkeys((i.get("examples") or [])+vals))[-12:],"example":vals[-1]} if vals else i)
        return "\n".join(lines),{**memory,"items":updated},rows,called
    word=memory.get("selected_word")
    x=[v for v in items if v["word"]==word]
    if not x:
        return "Em muốn đặt câu với từ nào trong danh sách vừa hỏi? "+", ".join(dict.fromkeys(v["word"] for v in items))+".",memory,[],False
    if not enabled:
        return "Chưa thể tạo ví dụ mới vì model hội thoại đang tắt. Em có thể hỏi nghĩa hoặc cách đọc của từ này.",memory,[],False
    senses={v.get("meaning") for v in x}
    if len(senses)>1:
        return "Từ này có nhiều nghĩa trong các bài đã hỏi. Em muốn luyện theo nghĩa nào?",memory,[],False
    chosen=x[0]
    old=list(dict.fromkeys(v for i in items for v in (i.get("examples") or ([i["example"]] if i.get("example") else []))))[-24:]
    normalized=fold(q)
    want_translation=explicit_bilingual or bool(re.search(r"\b(?:dich (?:cau (?:do|nay|tren) )?sang tieng viet|ban dich tieng viet|translate (?:it|the sentence|into vietnamese|to vietnamese)|vietnamese translation)\b",normalized) and not re.search(r"\b(?:khong|dung|no|without|do not|don t|dont|never)\s+(?:(?:give|show|provide|include|add|cho|dua|them|can)\s+)?(?:me\s+)?(?:(?:a|any|the|ban)\s+)?(?:vietnamese\s+)?(?:dich|translate|translation)\b",normalized))
    from pathlib import Path
    bank=Path("data/derived/bilingual_practice_examples_v1.json")
    try:reviewed=json.loads(bank.read_text(encoding="utf8")) if bank.is_file() else []
    except (OSError,ValueError,TypeError):reviewed=[]
    # Reviewed bilingual learning data is preferred only when the learner
    # requests a generic new example + translation, the Wordlist sense agrees,
    # and the exact English sentence has not already been used.
    specific=bool(re.search(r"\b(?:about|in the context of|using the past|with the|ve chu de|trong ngu canh|thi qua khu|theo chu de)\b",normalized))
    selected=None
    if want_translation and not specific:
        sense=fold(chosen.get("meaning") or "")
        selected=next((v for v in reviewed if v.get("word")==word and v.get("provenance")=="MODEL_AUTHORED_PRACTICE_NOT_PRINTED" and sense and any(_gloss_matches(chosen.get("meaning"),m) for m in v.get("meaning_vi",[]))
            and fold(v.get("english","")) not in {fold(t) for t in old}),None)
    if selected:
        val=selected["english"];called=False
    else:
        examples,called=generate_examples([word],old,grade=int(chosen["row"]["grade"]),meanings={word:chosen.get("meaning")})
        val=examples.get(word)
    if not val:return "Mình chưa tạo được ví dụ mới phù hợp. Em thử lại nhé.",memory,[],called
    updated=[]
    for i in items:
        if i["word"]==word:
            i={**i,"example":val,"examples":list(dict.fromkeys((i.get("examples") or [])+[val]))[-12:]}
        updated.append(i)
    memory={**memory,"items":updated}
    output=f"**Ví dụ tự tạo mới (không trích sách):** {val}"
    if want_translation:
        if selected:return output+"\n**Dịch:** "+selected["vietnamese"],memory,_public_rows(chosen["row"],"example"),called
        # Only reuse a reviewed exact bilingual pair for a generated sentence.
        exact=next((x["vietnamese"] for x in reviewed if x["word"]==word and fold(x["english"])==fold(val) and x["provenance"]=="MODEL_AUTHORED_PRACTICE_NOT_PRINTED"),None)
        if exact:return output+"\n**Dịch:** "+exact,memory,_public_rows(chosen["row"],"example"),called
        from src.web import chat_tutor_conversation_v1 as tutor
        from src.llm import manager
        if tutor._GATE.acquire(blocking=False):
            try:
                model=manager.settings()["default_model"]
                data=manager.generate_local_json(model,[{"role":"system","content":"Translate the entire sentence field into one natural Vietnamese sentence. Preserve the subject, action, objects and circumstances. Never return just the dictionary meaning of the target word. Use the supplied verified sense when appropriate. Return reply_vi only."},{"role":"user","content":json.dumps({"sentence":val,"target_word":word,"verified_vietnamese_sense":chosen.get("meaning")},ensure_ascii=False)}],tutor._SOCIAL_SCHEMA,timeout=15,context=8192,tokens=120)
                vi=tutor._clean(data.get("reply_vi"),limit=240)
                # A model responding with only the glossary meaning has not
                # translated the sentence. Never read that as a translation.
                gloss=chosen.get("meaning") or ""
                if vi and fold(vi)!=fold(val) and not _gloss_matches(gloss,vi):
                    output+="\n**Dịch:** "+vi
                else:output+="\nChưa tạo được bản dịch phù hợp."
            except (OSError,ValueError,TypeError,KeyError):output+="\nChưa tạo được bản dịch phù hợp."
            finally:tutor._GATE.release()
    return output,memory,_public_rows(chosen["row"],"example"),called

def comparison_followup(question,earlier,enabled):
    q=fold(question)
    if not re.search(r"\b(?:hai unit|cac unit do|nhung unit do|both units|these units|unit nao|which unit)\b",q):return None
    if not re.search(r"\b(?:day|hoi|mau cau|muc tieu|dialogue|hoi thoai|teach|which unit)\b",q):return None
    prior=None
    for m in reversed(earlier):
        if m.get("role")!="assistant":continue
        meta=m.get("meta") or {}
        if meta.get("intent")=="COMPARE_UNITS" and meta.get("evidence"):
            prior=meta;break
        if meta.get("route")=="grounded_unit_followup" or (meta.get("intent") in {"CLARIFICATION_NEEDED","UNKNOWN"} and not meta.get("evidence")):continue
        break
    if not prior:return None
    from .source_unit_comparison_v1 import _detail
    from src.rag.kb_adapter import KBDataReader
    reader=KBDataReader()
    groups=[]
    for e in prior["evidence"]:
        raw=e.get("raw") or {}
        if raw.get("kind")!="source_unit_catalogue":continue
        profile=_detail(raw)
        if not profile:continue
        try:
            src=reader.registered_source(int(raw["grade"]),int(raw["volume"]))
            if raw["graph"]!="urn:alphamini:kb-v3:source:"+src.source_sha256:continue
            physical={(p["page_number"],b["block_id"]):b.get("normalized_text","") for p in reader._dataset(src)["pages"] for b in p["blocks"]}
        except (OSError,ValueError,KeyError):continue
        facts=[]
        for o in profile.get("learning_objectives",[]):
            for ev in o.get("evidence",[]):
                key=(ev.get("page"),ev.get("block"));text=physical.get(key,"")
                if text and ev.get("graph")==raw["graph"]:
                    facts.append((o["description_vi"],text,{**raw,"kind":"unit_objective_proof","page":str(key[0]),"block":key[1],"label":text,"display_label":text}))
        groups.append((raw,facts))
    if len(groups)<2:return None
    if re.search(r"\b(?:hoi thoai|dialogue)\b",q):
        if not enabled:return None
        from src.llm import manager
        from src.web import chat_tutor_conversation_v1 as tutor
        prompt=[]
        evidence=[]
        for raw,facts in groups:
            # Prefer verified interrogative sentences for the dialogue exercise.
            picks=[(d,t,r) for d,t,r in facts if t.rstrip().endswith("?")][:4]
            if not picks: picks=facts[:3]
            prompt.append({"unit":raw["unit_number"],"topic":raw["unit_title"],"examples":[t for _,t,_ in picks]})
            evidence.extend(r for _,_,r in picks)
        if not tutor._GATE.acquire(blocking=False):return None
        try:
            model=manager.settings()["default_model"]
            data=manager.generate_local_json(model,[{"role":"system","content":"Create a short coherent English dialogue for two pupils using a question pattern/topic from EVERY supplied Unit. Use only these topics. Clearly original practice, never claim textbook quotations. Return JSON dialogue."},{"role":"user","content":json.dumps(prompt,ensure_ascii=False)}],tutor._schema("dialogue"),timeout=20,context=8192,tokens=280)
            text=tutor._clean(data.get("dialogue"),limit=900)
            if text:
                return "**Hội thoại tự tạo để luyện tập (không trích nguyên văn sách):**\n"+text+"\n\nCăn cứ chủ đề: "+", ".join("Unit "+x["unit"] for x in prompt)+".",evidence,True
        except (OSError,ValueError,TypeError,KeyError,AttributeError):pass
        finally:tutor._GATE.release()
        return None
    # Match the semantic words of each requested objective against the actual
    # objective descriptions rather than matching fixed Unit numbers.
    ignore={"hoi","ve","day","noi","cho","tra","loi","mot","nguoi","nhung","gi","unit","nao","trong","hai","do","va","la"}
    query=set(q.split())-ignore
    selected=[]
    for raw,facts in groups:
        seen=set()
        for description,quote,row in facts:
            tokens=set(fold(description).split())-ignore
            if tokens and tokens<=query and description not in seen:
                seen.add(description);selected.append((raw,description,quote,row))
    if selected:
        return "\n".join(f'- **Unit {raw["unit_number"]} – {raw["unit_title"]}:** {desc} Ví dụ nguồn: {quote} (PDF trang {row["page"]}).' for raw,desc,quote,row in selected),[row for _,_,_,row in selected],False
    return None
