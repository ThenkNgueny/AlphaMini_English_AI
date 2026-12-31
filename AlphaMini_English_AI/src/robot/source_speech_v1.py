"""Bounded deterministic speech from Core-owned answer and physical proofs."""
from __future__ import annotations
import re
import unicodedata

MAX_SOURCE_SPOKEN_CHARS=320
MAX_SPEECH_SEGMENTS=12
_GRAPH=re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})")
_BLOCK=re.compile(r"d([0-9a-f]{16,64})-p(\d+)-b\d+")
_WORD=re.compile(r"[A-Za-z][A-Za-z '\-]{0,79}")
_UNSAFE=re.compile(
 r"(?i)(?:\b(?:PDF|OCR|SPARQL|RAG|LLM|Fuseki|SDK|KB|ASR|TTS|Gold|SourceBlock)\b|"
 r"https?://|urn:|api[_ ]?key|password|mật khẩu|system prompt|source\s+block|"
 r"chưa xác minh|chưa kiểm chứng|chưa kiểm định|chưa có căn cứ|chưa có nguồn|"
 r"chưa tạo được|chưa có bản dịch|không tìm được|chưa tìm được|"
 r"phiên âm tham khảo|đối chiếu ảnh|trang\s+\d+|nguồn\s*:)"
)

def clean(x):
    return " ".join(str(x or "").replace("**","").replace("*","").strip().split())

def latin_only(text):
    return all(not ch.isalpha() or unicodedata.name(ch,"").startswith("LATIN ") for ch in text)

def safe(text):
    return (bool(text) and len(text)<=MAX_SOURCE_SPOKEN_CHARS and latin_only(text)
            and not _UNSAFE.search(text) and not re.search(r"[\x00-\x1f{}\[\]<>\x60\\|]|/[^\s/]{1,90}/",text))

def language(text):
    return "vi" if any(ch.isalpha() and (ch in "đĐ" or unicodedata.normalize("NFD",ch)!=ch)
                       for ch in text) else "en"

def part(text,locale=None):
    text=clean(text).strip(" ;")
    if not safe(text):return None
    return {"text":text,"language":locale or language(text)}

def bounded(parts):
    result=[];total=0
    for item in parts:
        if item is None:continue
        length=len(item["text"])+(1 if result else 0)
        if len(result)>=MAX_SPEECH_SEGMENTS or total+length>MAX_SOURCE_SPOKEN_CHARS:break
        result.append(item);total+=length
    return result

def proof_rows(result):
    """Defence in depth: validate typed proofs and supplemental RAG anchors.

    Hybrid answers include RAG page citations in addition to exact Wordlist
    records. Validate all their physical identities, but never interpret an
    OCR excerpt as a meaning. The nested Wordlist record is the only semantic
    payload we may use from a RAG citation.
    """
    output=[];grade_scope=result.get("grade_scope");unit_scope=result.get("unit_scope");selected_graph=result.get("graph")

    def scoped(graph, grade, volume, page, unit):
        try:
            grade,volume,page=int(grade),int(volume),int(page)
            unit=int(unit) if unit else None
        except (ValueError,TypeError):return False
        return (bool(_GRAPH.fullmatch(str(graph or ""))) and page>=1 and 1<=grade<=12
                and volume in (1,2) and (grade_scope is None or grade==grade_scope)
                and (unit_scope is None or unit is None or unit==unit_scope)
                and (not selected_graph or selected_graph==graph))

    def physical(graph,block,page):
        g=_GRAPH.fullmatch(str(graph or "")); b=_BLOCK.fullmatch(str(block or ""))
        return bool(g and b and g[1].startswith(b[1]) and int(b[2])==int(page))

    def typed(row):
        return (scoped(row.get("graph"),row.get("grade"),row.get("volume"),row.get("page"),row.get("unit_number"))
                and physical(row.get("graph"),row.get("block"),row.get("page")))

    for ev in result.get("evidence") or []:
        raw=ev.get("raw") if isinstance(ev,dict) else None
        if not isinstance(raw,dict):return []
        if raw.get("source_type")=="kb_canonical_source_block":
            graph=raw.get("source_graph");blocks=raw.get("source_block_ids")
            if (not scoped(graph,raw.get("grade"),raw.get("volume"),raw.get("pdf_page"),raw.get("unit_number"))
                    or ev.get("subject")!=graph or raw.get("source_sha256")!=graph.rsplit(":",1)[-1]
                    or not isinstance(blocks,list) or not blocks
                    or not all(physical(graph,b,raw["pdf_page"]) for b in blocks)):return []
            nested=raw.get("unit_vocab_row")
            if nested is not None:
                if (not isinstance(nested,dict) or not typed(nested)
                        or nested.get("graph")!=graph or nested.get("block") not in blocks
                        or str(nested.get("grade"))!=str(raw.get("grade"))
                        or str(nested.get("volume"))!=str(raw.get("volume"))
                        or str(nested.get("unit_number"))!=str(raw.get("unit_number"))):return []
                output.append((ev,nested))
            continue
        if not typed(raw) or str(ev.get("subject") or "")!=str(raw.get("block") or ""):return []
        output.append((ev,raw))
    return output


def _vocab(rows):
    result={}
    for ev,row in rows:
        word=clean(row.get("word"))
        if row.get("kind") not in ("vocabulary","wordlist_proof") or not _WORD.fullmatch(word):continue
        meaning=clean(row.get("meaning"));status=str(row.get("meaning_status") or "")
        if (not status or not safe(meaning) or re.search(r"(?i)(?:missing|uncertain|unverified|suggest|draft|unknown)",status)):meaning=""
        data=result.setdefault(word.casefold(),{"word":word,"meanings":set()})
        if meaning:data["meanings"].add(meaning)
    return result

def _english_example(value,word=None):
    value=clean(value).strip("“”\"")
    if (not safe(value) or language(value)!="en" or len(value.split())<3
            or not value.endswith((".","!","?"))
            or word and not re.search(r"(?<![A-Za-z])"+re.escape(word)+r"(?:s|es)?(?![A-Za-z])",value,re.I)):return None
    return part(value,"en")

def _term_parts(word,meaning=None):
    chunks=[part(word+".","en")]
    if meaning:chunks.append(part("Nghĩa là "+meaning.rstrip(".")+".","vi"))
    return chunks

def _literal_sentence(value,rows):
    text=clean(value).strip("“”\"")
    for ev,row in rows:
        if row.get("sentence_origin")=="source_pdf" or row.get("kind") in ("usage_example","example_sentence","sentence_pattern","unit_objective_proof","source_question","question"):
            if text in {clean(row.get("label")),clean(row.get("display_label")),clean(ev.get("object"))} and text.endswith((".","?","!")):
                if row.get("sentence_form")=="printed_pronoun_choice_pattern":
                    # Pronounce the reviewed written choice naturally without
                    # altering the quoted textbook sentence shown on screen.
                    from src.question_answering.source_reviewed_pattern_v1 import verified_row,PAIR
                    from src.rag.kb_adapter import KBDataReader
                    try:
                        reader=KBDataReader();book=reader.registered_source(int(row["grade"]),int(row["volume"]))
                        if not verified_row(reader,book,int(row["unit_number"]),row):return None
                        text=PAIR.sub(lambda m:m[1]+" or "+m[2],text)
                    except (OSError,ValueError,KeyError,TypeError):return None
                return _english_example(text)
    return None

def _unit_grammar_parts(result, display, rows):
    """Read only the validated, persisted teaching notes in a grammar-only
    Unit answer. Full Unit overviews retain their vocabulary-only contract.
    Keep detailed formulas / all examples on screen and cite them there.
    """
    if (result.get("route") not in {"kb_only", "kb_rag", "rag_only"}
            or "**Ngữ pháp và công thức:**" not in display
            or not ("Giải thích để luyện tập" in display or "Lỗi thường gặp" in display)
            or re.search(r"(?mi)^\s*(?:#{1,6}\s*\d*\.?\s*|\*\*)?(?:Từ vựng|Luyện đọc|Nội dung bài học)(?:\s|:|\*|$)",display)):
        return []
    identities={(str(row.get("graph")),str(row.get("grade")),str(row.get("volume")),str(row.get("unit_number"))) for _,row in rows}
    if len(identities)!=1:return []
    graph,g,v,u=next(iter(identities))
    try:
        from src.question_answering.source_grammar_printed_enrichment_v1 import READER
        import json
        grade,volume,unit=map(int,(g,v,u))
        book=READER.registered_source(grade,volume)
        if graph!="urn:alphamini:kb-v3:source:"+book.source_sha256:return []
        profile=json.loads((READER.profiles_root/book.source_sha256/f"unit-{unit:02}.json").read_text("utf8"))
        have={(str(row["page"]),row["block"],row.get("label")) for _,row in rows}
        def anchored(refs):
            return refs and all((str(r["page"]),r["block"],r.get("label")) in have for r in refs)
        shown=clean(display)
        if grade<=5:
            from src.question_answering.source_primary_pedagogy_v1 import verify_primary_pedagogy
            records=verify_primary_pedagogy(profile,READER) or []
            for explanation,usage,formula,refs in records:
                if not anchored(refs) or clean(explanation) not in shown or clean(usage) not in shown:continue
                first=part(explanation,"vi")
                if not first:continue
                example=next((e for r in refs if (sample:=r.get("representative_example"))
                          and clean(sample) in shown and (e:=_english_example(sample))),None)
                out=[part("Bài này giúp em", "vi"),first]
                if example:out.extend([part("Ví dụ trong sách.","vi"),example])
                instruction=part(usage,"vi")
                if instruction:out.append(instruction)
                out.append(part("Em xem mẫu áp dụng trên màn hình nhé.","vi"))
                return bounded(out)
            return []
        from src.question_answering.source_secondary_pedagogy_v1 import verify_secondary_pedagogy
        records=verify_secondary_pedagogy(profile,READER) or []
        teach=[obj for obj,refs in records if anchored(refs) and clean(obj["usage_vi"]) in shown and clean(obj["explanation_vi"]) in shown]
        if not teach:return []
        labels=[re.sub(r"\s*\([^)]*\)","",t["topic_title"]) for t in teach]
        labels_text=", ".join(labels).rstrip(".")
        headings=part("Bài này học về "+labels_text+".","vi")
        definitions=[part(t["explanation_vi"],"vi") for t in teach]
        parts=[headings] if headings else []
        # Reserve natural screen signpost; do not cut a definition mid-sentence.
        for definition in definitions:
            if definition and len(" ".join(x["text"] for x in parts+[definition]))<=235:parts.append(definition)
        example=next((e for t in teach if (sample:=t.get("example_authored")) and clean(sample) in shown
                      and (e:=_english_example(re.split(r"\s+[—–]\s+",sample,maxsplit=1)[0]))),None)
        if example and len(" ".join(x["text"] for x in parts+[example]))<=250:
            parts.extend([part("Ví dụ luyện tập.","vi"),example])
        if not parts:return []
        return bounded([*parts,part("Các công thức, lỗi thường gặp và ví dụ còn lại ở trên màn hình.","vi")])
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return []


def _composed_grammar_parts(result,display,rows):
    """Speak a short data-backed summary of a composed grammar answer.
    Exact bank sections must be visible and their source scope must match.
    The full quiz prompt (not the stored solution) takes priority.
    """
    from src.question_answering.source_grammar_composed_v1 import bank, _verified_scope, READER
    lines=[clean(raw).lstrip("-• ") for raw in display.splitlines()]
    shown=clean(display)
    actual={(r["graph"],str(r["page"]),r["block"],r.get("label")) for _,r in rows}
    for family in bank().values():
        for locale in ("en","vi"):
            matched=[sec for sec in family["sections"] if sec[locale+"_title"]+":" in lines and clean(sec[locale]) in shown]
            if not matched:continue
            valid=False
            for scope in family["sources"]:
                try:
                    refs=_verified_scope(scope,READER)
                    if refs and all((r["graph"],str(r["page"]),r["block"],r.get("label")) in actual for r in refs):valid=True;break
                except (OSError,TypeError,KeyError,ValueError):continue
            if not valid:return []
            summary=[part(sec.get("speech_"+locale),locale) for sec in matched]
            summary=[x for x in summary if x]
            if not summary:return []
            coverage=result.get("coverage") or {};quiz=[]
            if coverage.get("grammar_composed_cloze") is True:
                for exercise in family.get("exercises",[]):
                    base,blank=exercise.get("base",""),exercise.get("blank","")
                    if base and blank.count("___")==1 and clean(base) in shown and clean(blank) in shown:
                        quiz=[part("Câu luyện tập:" if locale=="vi" else "Now try this:",locale),part(base,"en"),part(blank.replace("___","blank"),"en")]
                        quiz=[x for x in quiz if x];break
                if not quiz:return []
                # Reserve the entire cloze, including both sentence lines.
                # Priority: primary concepts first, remaining rule summaries
                # only when the complete quiz still fits the speech budget.
                selected=[]
                for chunk in summary:
                    if len(" ".join(x["text"] for x in [*selected,chunk,*quiz]))<=MAX_SOURCE_SPOKEN_CHARS:selected.append(chunk)
                return bounded([*selected,*quiz]) if selected else []
            parts=list(summary)
            for pair in family.get("pairs",[]):
                direct,reported=pair.get("direct",""),pair.get("reported","")
                if direct and reported and clean(direct) in shown and clean(reported) in shown:
                    pair_parts=[part("Ví dụ tự đặt:" if locale=="vi" else "Practice example:",locale),part(direct,"en"),part(reported,"en")]
                    if all(pair_parts) and len(" ".join(x["text"] for x in [*parts,*pair_parts]))<=MAX_SOURCE_SPOKEN_CHARS:parts.extend(pair_parts)
                    break
            return bounded(parts)
    return []


def grounded_parts(result,display):
    """Only speak verified facts, exact quotes and explicitly original practice."""
    intent=result.get("intent");route=result.get("route");rows=proof_rows(result)
    if not rows:return []
    source=clean(display);vocab=_vocab(rows);parts=[]
    if intent=="GET_UNIT_INFO":
        return _unit_grammar_parts(result,display,rows)
    if intent=="LEARNER_COMPOSED_QA":
        # Contextual translations are a separate teaching annotation, not a
        # publisher's Wordlist entry. Speak only exact verified annotation
        # values visible in the answer, and distinguish the context aloud.
        contextual=[]
        for _,row in rows:
            if (row.get("kind")!="contextual_vocabulary" or
                    row.get("meaning_status")!="model_contextual_translation_not_printed_wordlist" or
                    not row.get("word") or not row.get("meaning")):continue
            word,meaning=row["word"],row["meaning"]
            if re.search(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])",source,re.I) and meaning in source:
                contextual.extend([part(word+".","en"),part("Trong câu này, nghĩa là "+meaning+".","vi")])
        if contextual and len(contextual)==2*len(rows):return bounded(contextual)
    if intent in {"GET_WORD_MEANING","GET_WORD_ENTRY"} and vocab:
        for word,entry in vocab.items():
            if not re.search(r"\b"+re.escape(word)+r"\b",source,re.I):continue
            meanings=[m.group(1).strip(" .") for m in re.finditer(r"(?mi)^Nghĩa tiếng Việt\s*:\s*([^\n]+)",display)]
            # Exact Unit Wordlist answers also use numbered rows with a literal
            # meaning facet between the headword and IPA. Read it only when
            # the displayed facet agrees with source proof (never infer from IPA).
            for raw in display.splitlines():
                line=clean(raw)
                m=re.match(r"^\d+[.)]\s+"+re.escape(entry["word"])+r"\s+[—–-]\s+(.+)$",line,re.I)
                if m:
                    meanings.extend(x.strip(" .") for x in re.split(r"\s+[—–-]\s+",m[1]))
            exact=list(dict.fromkeys(m for m in meanings if m in entry["meanings"]))
            if len(exact)==1:parts.extend(_term_parts(entry["word"],exact[0]))
        return bounded(parts)
    if intent=="UNIT_MULTI_FACT":
        titles={(str(row.get("unit_number")),clean(row.get("unit_title")),row.get("graph"))
                for _,row in rows if row.get("unit_title") and row.get("unit_number")}
        examples=[row for _,row in rows if row.get("kind")=="usage_example" and row.get("sentence_origin")=="source_pdf"]
        if len(titles)!=1 or len(examples)!=1:return []
        unit,title,graph=next(iter(titles));example=examples[0]
        if (not unit.isdigit() or example.get("graph")!=graph or str(example.get("unit_number"))!=unit
            or title not in source or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,!?'’&.\-]{1,100}",title)):return []
        value=clean(example.get("display_label"))
        if value not in source:return []
        spoken=_literal_sentence(value,rows)
        return bounded([part("Bài "+unit+" có tên là","vi"),part(title.rstrip(".")+".","en"),spoken]) if spoken else []
    if intent=="GET_UNIT_TITLE":
        for _,row in rows:
            title=clean(row.get("unit_title"));unit=str(row.get("unit_number") or "")
            if title and unit.isdigit() and re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,!?'’&.\-]{1,100}",title) and title in source and "Unit "+unit in source:
                return bounded([part("Bài "+unit+" có tên là","vi"),part(title.rstrip(".")+".","en")])
        return []
    if intent=="GET_GRAMMAR_EXPLANATION" and route=="source_bound_grammar_explanation":
        coverage=result.get("coverage") or {}
        if (coverage.get("grammar_topic_original_pdf_verified") is not True
                or coverage.get("general_explanation_not_textbook_quote") is not True
                or not all(ev.get("predicate")=="original_pdf_grammar_topic" for ev,_ in rows)):return []
        composed=_composed_grammar_parts(result,display,rows)
        if composed:return composed
        # Core explicitly marks an explanatory contrast. Read the compared
        # meanings before single-topic detail; use exactly the published
        # short definitions and the first complete authored example pair.
        lines=[clean(raw).lstrip("-• ") for raw in display.splitlines()]
        contrast=next((i for i,line in enumerate(lines) if line.startswith("Phân biệt hai cách so sánh hơn:")),None)
        if contrast is not None:
            definitions=[];examples=[];example_section=False
            for line in lines[contrast+1:]:
                if line.startswith(("Lưu ý nguồn:","Đối chiếu bổ sung:")):break
                if re.match(r"(?:Một|Hai|Ba|Bốn|Năm|\d+) cặp ví dụ tự đặt",line):
                    example_section=True;continue
                if not example_section:
                    match=re.match(r"([^:]{1,100}):\s*([^;]+);",line)
                    if match:
                        label=re.sub(r"\s*\([^)]*\)","",match[1]).strip()
                        meaning=match[2].strip().rstrip(".")
                        if label in {"Tính từ","Trạng từ"} and meaning and (item:=part(label+": "+meaning+".","vi")):
                            definitions.append(item)
                elif (pair:=re.match(r"^\d+[.)]\s*(.+?)\s+/\s+(.+)$",line)):
                    spoken_pair=[_english_example(pair[n]) for n in (1,2)]
                    if all(spoken_pair):examples=spoken_pair;break
            if len(definitions)==2:
                prefix=[part("Mình phân biệt hai cách so sánh hơn để em dễ học nhé.","vi"),*definitions]
                if examples:prefix.extend([part("Ví dụ minh họa tự đặt.","vi"),*examples])
                if coverage.get("grammar_composed_cloze") is True:
                    exercise=next((lines[i+1] for i,line in enumerate(lines[:-1])
                                   if line=="Câu luyện tập tự đặt (chưa có đáp án):"),"")
                    if exercise.count("___")==1:
                        locale=language(exercise)
                        if locale=="vi" and ": " in exercise:
                            intro,sentence=exercise.split(": ",1)
                            cloze=[part(intro+".","vi"),part(sentence.replace("___","blank"),"en")]
                        else:
                            cloze=[part(exercise.replace("___","blank"),locale)]
                        # Prioritize the two meanings and requested final quiz
                        # over oral examples already visible on screen.
                        if all(cloze):
                            return bounded([*definitions,part("Các ví dụ và quy tắc ở màn hình. Câu luyện tập:","vi"),*cloze])
                return bounded([*prefix,part("Em xem các ví dụ còn lại trên màn hình nhé.","vi")])
        parts.append(part("Mình giải thích để em dễ học nhé.","vi"))
        for line in lines:
            match=re.match(r"(?:([^:]{1,100}) [—–-] )?Khái niệm:\s*(.+)$",line,re.I)
            if match:
                content=((match[1]+": ") if match[1] else "")+match[2]
            else:
                match=re.match(r"Cách dùng:\s*(.+)$",line,re.I)
                content=match[1] if match else ""
            if content:
                for sentence in re.split(r"(?<=[.!?])\s+",content.replace("→", "thành")):
                    item=part(sentence,"vi")
                    if item:parts.append(item)
            match=re.match(r"Ví dụ (?:tự đặt|minh họa):\s*(.+)$",line,re.I)
            if match:
                example=_english_example(re.split(r"\s+[—–]\s+",match[1],maxsplit=1)[0])
                if example:parts.extend([part("Ví dụ minh họa.","vi"),example])
        return bounded(parts) if len(parts)>1 else []
    if intent=="GET_ENGLISH_SENTENCES":
        for _,row in rows:
            value=clean(row.get("display_label") or row.get("label"))
            if row.get("sentence_origin")=="source_pdf" and value in source:
                item=_literal_sentence(value,rows)
                if item and item not in parts:parts.append(item)
        return bounded(parts)
    if intent!="LEARNER_COMPOSED_QA":return []
    # A direct pattern-with-explanation response has typed printed source
    # proofs. Recover the explanation via the same checked grammar parser,
    # never read source IDs or arbitrary internal text.
    pattern_rows=[row for _,row in rows if row.get("kind")=="sentence_pattern"]
    if pattern_rows and len(pattern_rows)==len(rows):
        from src.question_answering.learner_example_dialogue_v1 import explain_question_grammar
        for row in pattern_rows:
            value=clean(row.get("display_label") or row.get("label"))
            if value not in source:continue
            utterance=_literal_sentence(value,rows)
            explanation=explain_question_grammar(value)
            if utterance:
                parts.append(utterance)
                if explanation and clean(explanation) in source:parts.append(part(explanation,"vi"))
        if parts:return bounded(parts)
    if route=="grounded_unit_followup":
        # Two-Unit follow-up: read only the matched source question or
        # explicitly marked original dialogue, never its citation.
        dialogue=False
        for raw in display.splitlines():
            line=clean(raw).lstrip("-• ")
            if line.startswith("Hội thoại tự tạo"):
                dialogue=True
                parts.append(part("Đây là hội thoại tự tạo để luyện tập.","vi"))
                continue
            if dialogue:
                if line.startswith("Căn cứ chủ đề"):break
                match=re.match(r"^[A-Za-z][A-Za-z ]{0,18}:\s*(.*)$",line)
                item=_english_example(match[1] if match else line)
                if item:parts.append(item)
                continue
            match=re.match(r"Unit\s+(\d+).*?Ví dụ nguồn:\s*(.+?)\s*\(PDF trang \d+\)\.?$",line)
            if match:
                item=_literal_sentence(match[2],rows)
                if item:parts.extend([part("Bài "+match[1]+".","vi"),item])
        return bounded(parts) if len(parts)>1 else []
    example_section=False
    for raw in display.splitlines():
        line=clean(raw).lstrip("-• ")
        line=re.split(r"\s+(?:Nguồn|Source|Căn cứ chủ đề)\s*:",line,maxsplit=1,flags=re.I)[0].strip()
        if re.match(r"Ví dụ tự tạo(?: bằng AI)?(?: mới)?\b",line,re.I):
            example_section=True
            tail=re.search(r":\s*(.+)$",line)
            if tail and vocab:
                example=next((x for word in vocab if (x:=_english_example(tail[1],word))),None)
                if example:parts.extend([part("Ví dụ luyện tập tự đặt.","vi"),example])
            continue
        if example_section:
            translation=re.match(r"^Dịch:\s*(.+)$",line,re.I)
            if translation and any(x and x["language"]=="en" for x in parts):
                # This is an explicitly requested translation of generated
                # practice, not an assertion that the Vietnamese is in the PDF.
                spoken=part(translation[1],"vi")
                if spoken:parts.append(spoken)
                continue
            hit=re.match(r"([^:]{1,80}):\s*(.+)$",line)
            if hit and hit[1].casefold() in vocab:
                example=_english_example(hit[2],hit[1])
                if example:
                    if not any(x and x["text"]=="Ví dụ luyện tập tự đặt." for x in parts):parts.append(part("Ví dụ luyện tập tự đặt.","vi"))
                    parts.append(example)
            continue
        hit=re.match(r"([^·:]{1,80})\s*(?:·\s*Unit\s+\d+)?\s*:\s*(.+)$",line,re.I)
        if hit and hit[1].strip().casefold() in vocab:
            entry=vocab[hit[1].strip().casefold()];value=hit[2].strip()
            if not safe(value) and not re.search(r"\bIPA\s*/[^/]+/",value,re.I):continue
            meaning=next((m for m in sorted(entry["meanings"]) if m==value.strip(" .") or
                        re.search(r"(?<!\w)"+re.escape(m)+r"(?=[.;,]\s*(?:IPA|$)|\s+IPA|$)",value,re.I)),None)
            if meaning or re.search(r"\bIPA\s*/[^/]+/",value,re.I):parts.extend(_term_parts(entry["word"],meaning))
            continue
        hit=re.match(r"([^:]{1,80}?)\s+nghĩa là\s+(.+)$",line,re.I)
        if hit and hit[1].casefold() in vocab:
            entry=vocab[hit[1].casefold()];meaning=hit[2].strip(" .")
            if meaning in entry["meanings"]:parts.extend(_term_parts(entry["word"],meaning))
            continue
        hit=re.match(r"Câu hỏi trong sách(?: \(trang PDF \d+\))?:\s*(.+)$",line,re.I)
        if hit:
            item=_literal_sentence(hit[1],rows)
            if item:parts.append(item)
    return bounded(parts)

_SCOPE_ROUTES={"learning_grade_conflict","learning_grade_retained","learning_scope_selected",
               "learning_scope_prompt","verified_followup_scope_clarification","deictic_without_verified_word",
               "learning_unit_conflict","learning_unit_retained","learning_scope_status"}

def scope_parts(result,display):
    if (result.get("intent") not in {"CLARIFICATION_NEEDED","LEARNING_SCOPE_SELECTED","LEARNING_SCOPE_RETAINED","LEARNING_SCOPE_STATUS"}
            or result.get("route") not in _SCOPE_ROUTES or result.get("error") or result.get("evidence")):return []
    return bounded([part(display)])

def guarded_notice_parts(result):
    # A rejected physical citation must be acknowledged, not read as fact.
    # This is a fixed learner notice, never arbitrary errored answer prose.
    if (result.get("error")=="source_identity_unverified"
            and result.get("route") in {"kb_only","kb_rag"}
            and not result.get("evidence") and not result.get("rows")):
        return bounded([part("Mình cần đối chiếu thêm tài liệu trước khi trả lời. Bạn cho mình biết sách, lớp hoặc Unit nhé.","vi")])
    if (result.get("route")=="source_bound_grammar_unverified" and not result.get("error")
            and not result.get("evidence")):
        return bounded([part("Mình chưa có lời giải thích đáng tin cậy cho chủ điểm này. Em hỏi rõ hơn nhé.","vi")])
    return []


def coursework_notice_parts(result,display):
    # Exercise layouts, blanks, picture tasks and complete keys are kept on
    # screen. However, the robot should acknowledge a successful grounded
    # lookup rather than remain silent. Never read an unverified solution.
    if result.get("intent") not in {"GET_EXERCISE","GET_ACTIVITY","GET_REVIEW","GET_TEST","SAMPLE_EXERCISES","GET_CURRICULUM_SECTION"}:
        return []
    if result.get("error") or not result.get("evidence"):return []
    answer=str(result.get("answer_text") or "")
    if not re.search(r"(?m)^## (?:Bài tập và thực hành|Ôn tập và thực hành)\s*$",answer):return []
    for ev in result["evidence"]:
        raw=ev.get("raw") if isinstance(ev,dict) else None
        if not isinstance(raw,dict):return []
        if raw.get("source_type")=="kb_canonical_source_block":
            graph=raw.get("source_graph");page=raw.get("pdf_page")
            blocks=raw.get("source_block_ids") or []
            unit=raw.get("unit_number")
        else:
            graph=raw.get("graph");page=raw.get("page")
            blocks=[raw.get("block")]
            unit=raw.get("unit",raw.get("unit_number"))
        g=_GRAPH.fullmatch(str(graph or ""))
        try:
            grade=int(raw.get("grade"));volume=int(raw.get("volume"));page=int(page)
            if not g or not 1<=grade<=12 or volume not in (1,2) or page<1 or not blocks:return []
            if result.get("grade_scope") is not None and grade!=int(result["grade_scope"]):return []
            if result.get("unit_scope") is not None and (unit is None or int(unit)!=int(result["unit_scope"])):return []
            if result.get("graph") and graph!=result.get("graph"):return []
            for block in blocks:
                b=_BLOCK.fullmatch(str(block or ""))
                if not b or not g[1].startswith(b[1]) or int(b[2])!=page:return []
        except (TypeError,ValueError):return []
    items=[part("Mình đã đưa bài tập lên màn hình.","vi")]
    if re.search(r"(?m)^\*\*(?:Đáp án suy ra từ nguồn sách|Đáp án phần có đủ căn cứ|Đáp án in trong sách):\*\*",answer):
        items.append(part("Các đáp án có căn cứ được ghi cùng bài tập. Em xem phần lời giải nhé.","vi"))
    elif "**Đáp án:** Chưa đủ căn cứ" in answer:
        items.append(part("Một số câu chưa có lời giải đáng tin cậy, nên mình không đoán đáp án.","vi"))
    # Mention only a Track appearing in the Core's exact linked-track block;
    # never read the transcript unsolicited or claim the printed number was
    # checked if the link is based solely on aligned activity text.
    links=re.findall(r"(?m)^\*\*Bản nghe bằng văn bản:\*\* Track (\d{1,3})\b",answer)
    if len(set(links))==1:
        items.append(part("Em có thể yêu cầu phát bài nghe số "+links[0]+".","vi"))
    return bounded(items)
