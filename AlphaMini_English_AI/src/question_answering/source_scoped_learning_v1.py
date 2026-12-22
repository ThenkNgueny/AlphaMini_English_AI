"""Typed, source-bound learning requests. No per-question or per-word answers.

Physical Dataset identifies candidate blocks; the KB branch independently
requires exact RDF readback of each candidate and each Wordlist cell. RAG
uses the physical source only. A missing passage is not a license to invent it.
"""
from dataclasses import dataclass
import json
import re

from .entity_linker import link_entities
from .lexical_intent_v3 import normalize_question
from .source_glossary_v3 import glossary_rows_for_term, normalize_headword, _visually_checked_overrides
from .source_typed_listing_v3 import _acceptable_label
from .source_dialogue_v3 import _find_source_exchanges, _parse_turn
from .source_sentence_quality_v3 import is_complete_english_sentence
from .unit_source_glossary_v2 import _ledger
from .unit_student_presentation_v5 import source_image_word_meanings
from .unit_lexical_facets_v1 import _verified_extra

_GRAPH=re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_BLOCK=re.compile(r"d[0-9a-z-]{10,100}\Z")
_VOCAB=re.compile(r"\b(?:từ\s*vựng|tu\s*vung|vocabulary|words?)\b",re.I)
_PRON=re.compile(r"\b(?:phát\s*âm|phat\s*am|phiên\s*âm|phien\s*am|ipa|pronunciation|cách\s*đọc)\b",re.I)
_MEAN=re.compile(r"\b(?:nghĩa|nghia|meaning|dịch\s*nghĩa)\b",re.I)
_UNIT=re.compile(r"\bunit\s*(\d{1,3})\b",re.I)
_DIALOGUE=re.compile(r"\b(?:hội\s*thoại|hoi\s*thoai|đối\s*thoại|doi\s*thoai|dialogues?|conversations?)\b",re.I)
_PASSAGE=re.compile(r"\b(?:đoạn\s*văn|doan\s*van|bài\s*đọc|bai\s*doc|passages?|paragraphs?)\b",re.I)
_FOLLOW=re.compile(r"^(?:(?:cho|lấy|thêm|còn|vậy|thế|cách)\s+)*(?:(?:phát\s*âm|phiên\s*âm|nghĩa|ipa|cách\s*đọc|meaning|pronunciation)(?:\s+(?:và|and|kèm|cách|của|chúng|là|gì|như|thế|nào|ra|sao|các|từ|này|đó|trên|những))*\s*)+[?.!]*$",re.I)
_CREATIVE=re.compile(r"\b(?:viết|tạo|sáng\s*tác|write|create|generate|compose)\b",re.I)
_MULTI=re.compile(r"\b(?:mỗi\s+lớp|từng\s+lớp|each\s+grade|per\s+grade|so\s+sánh|compare|tất\s+cả\s+(?:các\s+)?lớp|all\s+grades)\b",re.I)
_COUNT_WORDS={"một":1,"hai":2,"ba":3,"bốn":4,"năm":5,"one":1,"two":2,"three":3,"four":4,"five":5}

@dataclass(frozen=True)
class LearningRequest:
    kind: str
    grade: int | None
    volume: int | None
    unit: int | None
    meaning: bool=False
    ipa: bool=False
    count: int | None=None
    term: str | None=None
    previous: tuple=()
    pages: tuple=()
    invalid: str | None=None

def parse_learning(question, context=None):
    q=normalize_question(question)
    e=link_entities(q)
    unit=_UNIT.search(q)
    meaning,ipa=bool(_MEAN.search(q)),bool(_PRON.search(q))
    grade=e.grades[0] if len(e.grades)==1 else None
    volume=e.volumes[0] if len(e.volumes)==1 else None
    if _MULTI.search(q) or len(e.grades)>1 or len(e.volumes)>1 or len(e.units)>1:
        return None
    # Fresh explicit constraints beat conversational ellipsis.
    bare=re.sub(r"\b(?:lớp|lop|grade|tập|tap|volume)\s*\d+\b","",q,flags=re.I).strip(" ,")
    if (meaning or ipa) and not unit and _FOLLOW.fullmatch(bare):
        batch=tuple(getattr(context,"lexical_batch",None) or ())
        if batch and not getattr(context,"lexical_term",None):
            return LearningRequest("vocab",grade,volume,None,meaning,ipa,previous=batch)
        if not getattr(context,"lexical_term",None):
            return LearningRequest("vocab",grade,volume,None,meaning,ipa,
                invalid="Hãy nêu từ hoặc danh sách từ vựng cần tra nghĩa/phiên âm trước.")
    if unit and _VOCAB.search(q) and not e.lessons and not e.pages and not re.search(
            r"\b(?:ngữ\s*pháp|grammar|câu|sentences?|ví\s*dụ|examples?|bài\s*tập|exercises?|bắt\s*đầu|starts?)\b",q,re.I):
        count=re.search(r"\b(\d{1,3})\s*(?:từ\s*vựng|từ|words?)\b",q,re.I)
        return LearningRequest("vocab",grade or getattr(context,"grade",None),volume,
            int(unit.group(1)),True,True,int(count.group(1)) if count else None)
    kind="dialogue" if _DIALOGUE.search(q) else "passage" if _PASSAGE.search(q) else None
    if not kind or _CREATIVE.search(q) or re.search(r"\b(?:dịch|translate|giải\s*thích|explain|tóm\s*tắt|summarize)\b",q,re.I):
        return None
    marker=_DIALOGUE if kind=="dialogue" else _PASSAGE
    match=marker.search(q)
    before=q[:match.start()]
    c=re.search(r"\b(\d{1,3}|"+ "|".join(_COUNT_WORDS)+r")\s*(?:đoạn\s+)?$",before,re.I)
    count=(int(c.group(1)) if c.group(1).isdigit() else _COUNT_WORDS[c.group(1).casefold()]) if c else 1
    term=None;invalid=None
    tail=q[match.end():]
    target=re.search(r"\b(?:có|chứa|dùng|với|containing|with|using)\s+(?:từ\s+|word\s+)?(.+)",tail,re.I)
    if target:
        value=target.group(1).strip()
        quoted=re.match(r"""["']\s*(.*?)\s*["']""",value)
        if quoted:
            suffix=value[quoted.end():].strip(" .?!,")
            if suffix and not re.fullmatch(r"(?:(?:trong|ở|của)\s+)?(?:lớp|lop|grade|unit|tập|tap|volume|trang|page)\s+\d+(?:\s+(?:lớp|lop|grade|unit|tập|tap|volume|trang|page)\s+\d+)*",suffix,re.I):
                invalid="Chưa xác định được đầy đủ điều kiện tìm kiếm của đoạn."
            value=quoted.group(1)
        else:value=re.split(r"\s+(?:lớp|lop|grade|unit|tập|volume|trang|page)\s+\d+",value,1,flags=re.I)[0].strip(" .?!")
        term=" ".join(value.casefold().split())
        if not re.fullmatch(r"[a-z][a-z -]{0,39}",term):
            invalid="Hãy nêu rõ từ tiếng Anh cần có trong nội dung."
    if e.lessons:invalid="Hãy chọn trang PDF hoặc Unit để xác định phạm vi; chưa hỗ trợ giới hạn Lesson cho loại nội dung này."
    return LearningRequest(kind,grade,volume,int(unit.group(1)) if unit else None,
                           count=count,term=term,pages=tuple(e.pages),invalid=invalid)

def _txt(b):
    return str(b.get("normalized_text") or b.get("text") or "").strip()

def _base(source,page,block,label,kind):
    return dict(graph="urn:alphamini:kb-v3:source:"+source.source_sha256,
                grade=str(source.grade),volume=str(source.volume),page=str(page),
                block=block,label=label,kind=kind,display_label=label,
                source_type="exact_unit_learning_block",_anchors=[(page,block,label)])

# A printed speaker turn may span OCR lines. Reconstruct only adjacent,
# geometrically aligned original blocks; no spelling repair or generation.
_SPEAKER = re.compile(r"^\s*(?:\d{1,2}[.)]\s*)?(?P<name>[A-Z][a-z]{0,20}(?:\s+[a-zA-Z]{2,20}){0,2})\s*[:：]\s*(?P<body>.+)$")
_DIALOGUE_LINE_TYPES = {"dialogue", "other", "example_sentence", "sentence_pattern", "grammar", "pronunciation", "needs_review"}

def _line_box(b):
    try:
        a=[float(v) for v in b.get("bbox") or []]
        if len(a)<8:return None
        x,y=a[::2],a[1::2]
        box=(min(x),min(y),max(x),max(y))
        return box if box[2]>box[0] and box[3]>box[1] else None
    except (ValueError,TypeError):return None

def _dialogue_excerpts(scoped, term):
    from collections import defaultdict
    pages=defaultdict(list)
    for n,bid,b in scoped:
        box=_line_box(b)
        if box:pages[n].append((bid,b,_txt(b),box))
    matcher=re.compile(r"(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",re.I) if term else None
    for n,lines in sorted(pages.items()):
        lines.sort(key=lambda x:(x[3][1],x[3][0],x[0]))
        def successor(i):
            # Same left margin and same text size; do not cross columns,
            # jump over aligned blocks, or use global OCR reading order.
            _,_,_,(x,y,x2,y2)=lines[i]
            h=y2-y; choices=[]
            for j in range(i+1,len(lines)):
                xx,yy,xx2,yy2=lines[j][3]
                if yy-y2>2.0*h:break
                if yy<=y+.55*h or abs(xx-x)>1.05*h:continue
                if not .60<=((yy2-yy)/h)<=1.65:continue
                choices.append((yy,abs(xx-x),j))
            return min(choices)[2] if choices else None
        starts={}
        for i,(bid,b,t,box) in enumerate(lines):
            m=_SPEAKER.fullmatch(t)
            if not m or b.get("content_type") not in _DIALOGUE_LINE_TYPES:continue
            if not re.match(r"[A-Za-z]",m["body"]):continue
            anchors=[(n,bid,t)];body=[m["body"]];j=i
            for _ in range(7):
                k=successor(j)
                if k is None:break
                kb,block,kt,kbox=lines[k]
                if _SPEAKER.fullmatch(kt):break
                old=lines[j][3];h=old[3]-old[1]
                if kbox[1]-old[3]>.66*h:break
                if (block.get("content_type") not in _DIALOGUE_LINE_TYPES
                        or not re.match(r"[A-Za-z'’]",kt)
                        or re.search(r"[/_]|^\s*(?:[A-D][.)]|Unit\s+\d+|Lesson\s+\d+)",kt,re.I)):
                    break
                # A completed line can continue with another sentence in
                # the same printed turn, but not a short heading.
                if body[-1].endswith((".","!","?")) and len(kt.split())<3:break
                anchors.append((n,kb,kt));body.append(kt);j=k
                if len(" ".join(body))>650:break
            utterance=" ".join(body)
            if (not 1<=len(utterance.split())<=100 or len(utterance)>650
                    or not utterance.endswith((".","?","!"))
                    or utterance.endswith(("...","…")) or re.search(r"[/_]",utterance)):
                continue
            starts[i]=(j,m["name"],utterance,anchors)
        # Take consecutive, distinct speakers only. Keep excerpts nonoverlapping
        # and at most one per physical page before advancing to another page.
        # A short response (e.g. a greeting) is legitimate dialogue.
        for i,(end,name,left,la) in starts.items():
            k=successor(end)
            if k not in starts:continue
            _,other,right,ra=starts[k]
            if name.casefold()==other.casefold():continue
            if len(name)==1 or len(other)==1:
                if not (name=="A" and other=="B"):continue
            if matcher and not matcher.search(left+" "+right):continue
            evidence=la+ra
            kinds={b.get("content_type") for bid,b,_,_ in lines if any(a[1]==bid for a in evidence)}
            if "dialogue" not in kinds:continue
            yield n, f"{name}: {left}\n{other}: {right}",evidence
            break

def collect(req, reader, *, allowed=None, selected_graph=None):
    from src.ingestion.grade_collections import ALL_VOLUMES
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    if req.invalid:return [],req.invalid
    if req.count is not None and not 1<=req.count<=(40 if req.kind=="vocab" else 5):
        return [],"Số lượng vượt giới hạn mỗi lượt (40 từ hoặc 5 đoạn)."
    if req.unit is not None and not 1<=req.unit<=30:
        return [],"Số Unit không hợp lệ."
    if req.kind=="vocab" and not req.previous and not req.grade:
        return [],"Hãy chọn lớp hoặc ghi lớp của Unit cần tra từ vựng."
    previous={(str(r.get("graph")),str(r.get("block"))):r for r in req.previous}
    rows=[]; seen=set(); unit_found=False
    for g,vs in ALL_VOLUMES.items():
        if req.grade and g!=req.grade:continue
        for v in vs:
            if req.volume and v!=req.volume:continue
            try:source=reader.registered_source(g,v)
            except (ValueError,FileNotFoundError):continue
            graph="urn:alphamini:kb-v3:source:"+source.source_sha256
            if (allowed is not None and graph not in allowed) or (selected_graph and graph!=selected_graph):continue
            if previous and not any(k[0]==graph for k in previous):continue
            data=reader._dataset(source)
            owner=reader._unit_pages(source) if req.unit is not None else {}
            if req.unit is not None and req.unit not in owner.values():continue
            unit_found=True
            by_block={(int(p["page_number"]),b["block_id"]):b for p in data.get("pages",[]) for b in p.get("blocks",[]) if _BLOCK.fullmatch(str(b.get("block_id","")))}
            scoped=[(n,bid,b) for (n,bid),b in by_block.items()
                    if (req.unit is None or owner.get(n)==req.unit) and (not req.pages or n in req.pages)]
            if req.kind=="vocab":
                terms=[]; map_items={}
                if previous:
                    for (n,bid),b in by_block.items():
                        old=previous.get((graph,bid))
                        if old and normalize_headword(_txt(b))==old.get("word"):
                            terms.append((n,bid,b,old["word"]))
                else:
                    # Prefer printed Unit Wordlist where it exists; primary
                    # books without that grouping use exact Unit vocab blocks.
                    try:
                        p=json.loads((reader.profiles_root/source.source_sha256/f"unit-{req.unit:02d}.json").read_text("utf8"))
                        if (p.get("source_graph"),p.get("grade"),p.get("volume"),p.get("unit"))!=(graph,g,v,req.unit):raise ValueError("profile identity")
                        for item in unit_wordlist_terms(p,root=reader.datasets_root,maximum=100):
                            ref=item["source"];n,bid=ref["page"],ref["block"];b=by_block.get((n,bid))
                            if b and ref["graph"]==graph and item.get("bookmap_page") == n:
                                word=normalize_headword(item["word"])
                                if all((n,a) in by_block for a in item.get("bookmap_blocks",[])):
                                    terms.append((n,bid,b,word));map_items[(n,bid,word)]=item
                            elif b and ref["graph"]==graph and (normalize_headword(_txt(b))==normalize_headword(item["word"])
                                    or (item.get("geometry_recovered") and bid in item.get("source_block_ids", []))):
                                terms.append((n,bid,b,normalize_headword(item["word"])))
                    except (OSError,ValueError,KeyError,TypeError):pass
                    if not terms:
                        terms=[(n,bid,b,normalize_headword(_txt(b))) for n,bid,b in scoped
                               if b.get("content_type")=="vocabulary" and _acceptable_label(_txt(b),"GET_VOCAB")]
                # Reuse one verified-enrichment policy across KB and RAG.
                lexical_enriched={}
                pdf_bookmap_split_rows={}
                rejected_wordlist_blocks=set()
                enriched_rows=[]
                if req.unit is not None:
                    try:
                        from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
                        profile=json.loads((reader.profiles_root/source.source_sha256/f"unit-{req.unit:02d}.json").read_text('utf8'))
                        if profile.get('source_graph')==graph:
                            items=unit_wordlist_terms(profile,root=reader.datasets_root,maximum=100)
                            rejected_wordlist_blocks={
                                (int((x.get('source') or {}).get('page') or 0),
                                 str((x.get('source') or {}).get('block') or ''))
                                for x in items
                            }
                            from .unit_wordlist_shared_source_v1 import source_bound_unit_candidates
                            enriched_rows = source_bound_unit_candidates(
                                profile,reader,published=fetch_unit_words(profile),
                            )
                            for enriched in enriched_rows:
                                link=enriched.get('source') or {}
                                identity=(int(link.get('page') or 0),str(link.get('block') or ''),
                                          normalize_headword(enriched.get('word') or ''))
                                lexical_enriched[identity]=enriched
                                for old in (enriched.get('original_ocr_headword'),
                                            enriched.get('wordlist_review_original_word')):
                                    if old:
                                        lexical_enriched[(identity[0],identity[1],normalize_headword(old))]=enriched
                                if enriched.get('display_pdf_verified_split'):
                                    old_word=normalize_headword(enriched.get('display_merged_word') or '')
                                    pdf_bookmap_split_rows.setdefault(
                                        (identity[0],identity[1],old_word),[]
                                    ).append(enriched)
                    except (OSError,ValueError,KeyError,TypeError):
                        pass
                if req.unit is not None and not previous and enriched_rows:
                    # Include the remaining SHA/Unit/SourceBlock-bound printed
                    # Wordlist entries. The older Book Map selector had just
                    # 13 of 21 Hobbies words.
                    present={word for _,_,_,word in terms}
                    for enriched in enriched_rows:
                        ref=enriched.get("source") or {}
                        if ref.get("graph")!=graph:
                            continue
                        try:
                            number=int(ref.get("page"))
                            block=str(ref.get("block"))
                        except (ValueError,TypeError):
                            continue
                        word=normalize_headword(enriched.get("word") or "")
                        physical=by_block.get((number,block))
                        if (not physical or not word or word in present
                            or not re.fullmatch(r"[a-z][a-z ’'-]{0,55}",word)):
                            continue
                        terms.append((number,block,physical,word))
                        present.add(word)
                glossary={}
                if req.meaning or req.ipa:
                    for gloss in glossary_rows_for_term(data,None,grade=g,volume=v):
                        glossary.setdefault(normalize_headword(gloss.word),[]).append(gloss)
                for n,bid,b,word in terms:
                    if not re.fullmatch(r"[a-z][a-z ’'-]{0,55}",word) or (graph,word) in seen:continue
                    row=_base(source,n,bid,_txt(b),"vocabulary")
                    row.update(word=word,display_label=word,meaning="",pronunciation="",meaning_status="missing",pronunciation_status="missing")
                    map_item=map_items.get((n,bid,word))
                    if map_item:
                        row["_anchors"] += [(n,a,_txt(by_block[(n,a)])) for a in map_item["bookmap_blocks"] if a!=bid]
                        row["membership_status"]="printed_bookmap_ocr"
                    opts=glossary.get(word,[])
                    exact=[x for x in opts if any(part[1]==bid for part in x.parts)]
                    opts=exact or opts
                    # Conflicting same-book senses remain unresolved.
                    if opts and len({(x.meaning_ocr,x.ipa_ocr) for x in opts})==1:
                        gloss=opts[0]
                        if all((gloss.page,block) in by_block and _txt(by_block[(gloss.page,block)])==value for _,block,value in gloss.parts):
                            m,ipa,_=_visually_checked_overrides(gloss)
                            extra_m,extra_ipa,_,reject=_verified_extra(gloss)
                            if not reject:
                                m=m or extra_m;ipa=ipa or extra_ipa
                            head=next((bid for kind,bid,_ in gloss.parts if kind=="headword"),None)
                            model_checked=False
                            if req.meaning and not m and head and gloss.meaning_ocr:
                                for checked in _ledger(source.source_sha256).get("items",[]):
                                    if (checked.get("page"),checked.get("headword_block"),checked.get("raw_word"),checked.get("raw_meaning"))==(gloss.page,head,gloss.word,gloss.meaning_ocr):
                                        m=checked.get("meaning_vi")
                                        if m:model_checked=True;break
                                if not m:
                                    verified=source_image_word_meanings({"source_graph":graph},[{"word":word}],
                                        {word:{"wordlist_page":gloss.page,"wordlist_block":head,
                                               "meaning_vi":gloss.meaning_ocr,"status":"unreviewed_wordlist_ocr"}})
                                    m=(verified.get(word) or {}).get("meaning_vi")
                                    model_checked=bool(m)
                            row.update(meaning=m or gloss.meaning_ocr or "",pronunciation=ipa or gloss.ipa_ocr or "",
                                meaning_status="model_visual_source_not_gold" if model_checked else "source_image_checked" if m else "source_ocr_unchecked",
                                pronunciation_status="source_image_checked" if ipa else "source_ocr_unchecked",
                                glossary_graph=graph,glossary_blocks=[x[1] for x in gloss.parts],glossary_source=f"trang PDF {gloss.page}")
                            row["_anchors"]+= [(gloss.page,block,value) for _,block,value in gloss.parts]
                    enriched=lexical_enriched.get((n,bid,word))
                    if ((n,bid) in rejected_wordlist_blocks and not enriched
                            and not pdf_bookmap_split_rows.get((n,bid,word))):
                        # A printed Vietnamese gloss masquerading as an English
                        # headword was rejected by the shared lexical selector.
                        continue
                    if enriched:
                        if enriched.get('original_ocr_headword') or enriched.get('wordlist_review_original_word'):
                            row['word']=enriched['word']
                            row['wordlist_review_original_word']=enriched.get('wordlist_review_original_word')
                        from .unit_wordlist_p4_source_guard_v1 import learner_meaning
                        verified_vi, _ = learner_meaning(enriched)
                        if verified_vi:
                            row['meaning']=verified_vi
                            row['meaning_status']=(
                                'source_image_checked' if enriched.get('display_meaning_origin')=='pdf_context_visual_checked_not_gold'
                                else 'pdf_model_transcribed_not_gold' if enriched.get('display_meaning_origin')=='pdf_visual_model_transcription_not_human_approved'
                                else 'crossbook_diacritics_not_gold' if enriched.get('display_meaning_origin')=='source_crossbook_same_sense_not_human_approved'
                                else 'pdf_wordlist_checked_not_gold' if enriched.get('display_meaning_origin')=='pdf_wordlist_visual_transcription_not_teacher_gold'
                                else 'pdf_printed_gloss_not_gold' if enriched.get('display_meaning_origin') in (
                                    'pdf_glossary_visual_source_not_teacher_approved',
                                    'same_book_wordlist_visual_source_not_teacher_approved')
                                else 'ai_draft' if enriched.get('display_meaning_origin')=='ai_suggested_not_verified'
                                else 'ai_draft' if 'meaning_vi' in enriched.get('ai_draft_fields',[])
                                else enriched.get('lexical_origin') or 'printed_wordlist_ocr'
                            )
                        if enriched.get('reviewed_glossary_page'):
                                row['glossary_source'] = f"trang PDF {enriched['reviewed_glossary_page']}"
                        elif req.meaning and row.get('meaning_status') == 'source_ocr_unchecked':
                            row['meaning'] = ''
                            row['meaning_status'] = 'missing_verified_source'
                        from .unit_wordlist_p4_source_guard_v1 import learner_ipa
                        verified_ipa, ipa_status = learner_ipa(enriched)
                        if verified_ipa:
                            row['pronunciation']=verified_ipa
                            row['pronunciation_status']=(
                                'ipa_reference_en_gb_not_printed' if ipa_status=='pronunciation_reference_not_gold'
                                else 'pdf_wordlist_checked_not_gold' if enriched.get('display_ipa_origin')=='pdf_wordlist_visual_transcription_not_teacher_gold'
                                else 'source_ocr_unchecked' if enriched.get('display_ipa_origin')=='printed_wordlist_ocr'
                                else 'ai_draft' if enriched.get('display_ipa_origin')=='ai_suggested_not_verified'
                                else 'ai_draft' if 'ipa' in enriched.get('ai_draft_fields',[])
                                else enriched.get('lexical_origin') or 'same_sense_source_corroboration'
                            )
                        elif req.ipa and row.get('pronunciation_status') == 'source_ocr_unchecked':
                            row['pronunciation'] = ''
                            row['pronunciation_status'] = 'missing_verified_source'
                        if enriched.get("ipa_required") is False:
                            row["pronunciation"] = ""
                            row["pronunciation_status"] = "not_required_proper_noun"
                            row["ipa_required"] = False
                        if enriched.get("display_ocr_needs_repair"):
                            row["display_ocr_needs_repair"] = True
                    # Original PDF Book map: one OCR-joined row actually
                    # comprises two separate printed headwords. Project them
                    # as two traceable rows and never show the merged artifact.
                    children=pdf_bookmap_split_rows.get((n,bid,word),[])
                    if children:
                        for child in children:
                            child_word=normalize_headword(child['word'])
                            if (graph,child_word) in seen:continue
                            corrected=dict(row)
                            corrected['word']=child['word']
                            corrected['display_label']=child['word']
                            from .unit_wordlist_p4_source_guard_v1 import learner_ipa, learner_meaning
                            m,m_status=learner_meaning(child)
                            ipa,p_status=learner_ipa(child)
                            corrected['meaning']=m or ''
                            corrected['pronunciation']=ipa or ''
                            corrected['meaning_status']=(
                                'pdf_printed_gloss_not_gold' if m_status=='pdf_visual_not_gold'
                                else 'crossbook_diacritics_not_gold' if m_status=='source_correlated_not_gold'
                                else 'source_bound' if m else m_status
                            )
                            corrected['pronunciation_status']=(
                                'not_required_proper_noun' if child.get('ipa_required') is False
                                else 'ipa_reference_en_gb_not_printed' if p_status=='pronunciation_reference_not_gold'
                                else 'pdf_wordlist_checked_not_gold' if p_status=='pdf_visual_not_gold'
                                else 'source_bound' if ipa else p_status
                            )
                            if child.get("reviewed_glossary_page"):
                                corrected["glossary_source"]=f"trang PDF {child['reviewed_glossary_page']}"
                            if child.get('ipa_required') is False:
                                corrected['ipa_required'] = False
                            corrected['pdf_bookmap_headword_verified']=True
                            corrected['pdf_original_merged_headword']=word
                            seen.add((graph,child_word));rows.append(corrected)
                        continue
                    canonical_word=normalize_headword(row["word"])
                    # A PDF/OCR corrected headword can be present twice
                    # under its raw (e.g. ecologicalbalance) and canonical
                    # (ecological balance) spelling. Deduplicate by the
                    # final source-verified learner label, not raw OCR.
                    if (graph,canonical_word) in seen:
                        continue
                    seen.add((graph,word))
                    seen.add((graph,canonical_word))
                    rows.append(row)
            elif req.kind=="dialogue":
                # Prefer geometrically reconstructed, source-bound exchanges.
                # The old exact two-block detector remains a fallback for
                # pages lacking sufficient layout metadata.
                hits=list(_dialogue_excerpts(scoped,req.term))
                hit_pages={n for n,_,_ in hits}
                candidates=[dict(g=graph,pageNum=str(n),blockId=bid,label=_txt(b)) for n,bid,b in scoped
                            if b.get("content_type")=="dialogue" and _parse_turn(_txt(b))]
                for _,left,right in _find_source_exchanges(candidates):
                    n=int(left["pageNum"])
                    if n in hit_pages:continue
                    text=left["label"]+"\n"+right["label"]
                    if req.term and not re.search(r"(?<![A-Za-z])"+re.escape(req.term)+r"(?![A-Za-z])"," ".join(_parse_turn(x["label"])[1] for x in (left,right)),re.I):continue
                    hits.append((n,text,[(n,left["blockId"],left["label"]),(n,right["blockId"],right["label"])]))
                    hit_pages.add(n)
                for n,text,anchors in sorted(hits,key=lambda x:x[0]):
                    key=" ".join(text.casefold().split())
                    if key in seen:continue
                    seen.add(key)
                    row=_base(source,n,anchors[0][1],anchors[0][2],"dialogue")
                    row["display_label"]=text;row["_anchors"]=anchors
                    rows.append(row)
            else:
                # Never concatenate unrelated OCR lines into a paragraph.
                for n,bid,b in scoped:
                    text=_txt(b)
                    if b.get("content_type") not in ("reading","passage","paragraph","other","example_sentence"):continue
                    if not 15<=len(text.split())<=110 or len(text)>720:continue
                    parts=re.split(r"(?<=[.!?])\s+",text)
                    if len(parts)<2 or not all(is_complete_english_sentence(x) for x in parts):continue
                    if req.term and not re.search(r"(?<![A-Za-z])"+re.escape(req.term)+r"(?![A-Za-z])",text,re.I):continue
                    if text.casefold() in seen:continue
                    seen.add(text.casefold());rows.append(_base(source,n,bid,text,"passage"))
            if req.kind=="passage" and len(rows)>=(req.count or 1):
                return rows[:req.count or 1],None
    if previous:
        order={(r["graph"],r["block"]):i for i,r in enumerate(req.previous)}
        rows.sort(key=lambda r:order.get((r["graph"],r["block"]),999))
    if req.kind == "vocab" and req.term is not None:
        word = normalize_headword(req.term)
        literal = [row for row in rows if normalize_headword(row.get("word") or "") == word]
        rows = literal or [row for row in rows if row.get("wordlist_review_original_word")
                           and normalize_headword(row["wordlist_review_original_word"]) == word]
    if rows:return rows[:50 if req.kind=="dialogue" else (req.count or 40)],None
    if req.unit is not None and not unit_found:return [],"Chưa tìm thấy Unit trong phạm vi sách đã chọn."
    noun={"vocab":"từ vựng","dialogue":"đoạn hội thoại có hai lượt nói rõ ràng","passage":"đoạn văn hoàn chỉnh"}[req.kind]
    term=f' có từ “{req.term}”' if req.term else ""
    return [],f"Chưa tìm được {noun}{term} đủ bằng chứng trong dữ liệu đã trích xuất của phạm vi đang chọn. Có thể OCR hoặc phân loại nội dung còn thiếu; không tự tạo nội dung thay cho sách."

def render(req,rows):
    if req.kind=="vocab":
        title=f"Từ vựng Unit {req.unit}" if req.unit else "Từ vựng trong danh sách vừa tra"
        lines=[f"**{title} — {len(rows)} từ có nguồn**"]
        for i,r in enumerate(rows,1):
            fields=[f"{i}. **{r['word']}**"]
            for flag,key,status in [(req.meaning,"meaning","meaning_status"),(req.ipa,"pronunciation","pronunciation_status")]:
                if flag:
                    value=r.get(key)
                    note={"source_ocr_unchecked":" (OCR)","printed_wordlist_ocr":" (OCR)",
                          "model_visual_source_not_gold":" (đối chiếu nguồn bằng AI, chưa duyệt)",
                          "ai_draft":" (AI gợi ý, chưa đối chiếu sách)",
                          "pdf_model_transcribed_not_gold":" (đối chiếu ảnh PDF, chưa giáo viên duyệt)",
                          "crossbook_diacritics_not_gold":" (khôi phục dấu từ Wordlist cùng nghĩa, chưa duyệt)",
                          "pdf_printed_gloss_not_gold":" (nghĩa in trong PDF gốc, đối chiếu bằng mô hình, chưa giáo viên duyệt)"}.get(r.get(status),"")
                    if r.get(status) == "ipa_reference_en_gb_not_printed":
                        note = " (tham khảo Anh-Anh, không phải IPA in trong sách)"
                    if value:
                        fields.append(value+note)
            # Mark proper names even for plain "liệt kê từ vựng" requests,
            # which do not explicitly ask for pronunciation.
            if r.get("ipa_required") is False:
                fields.append("Tên riêng (không yêu cầu IPA)")
            if r.get("display_ocr_needs_repair"):
                fields.append("(OCR có thể ghép nhiều từ; cần tách mục từ từ PDF)")
            lines.append(" — ".join(fields))
            lines.append(f"   Nguồn: Lớp {r['grade']}, tập {r['volume']}, trang PDF {r['page']}"+(f"; Wordlist {r['glossary_source']}" if r.get("glossary_source") else "")+".")
        if req.count is None and len(rows)==40:lines.append("Hiển thị tối đa 40 từ mỗi lượt; chưa khẳng định đã đủ toàn bộ Unit.")
        if req.count and len(rows)<req.count:lines.append(f"Tìm được {len(rows)}/{req.count} từ có nguồn.")
        if req.previous and len(rows)<len(req.previous):lines.append("Một số từ trước đó chưa xác minh lại được.")
    else:
        noun="đoạn hội thoại" if req.kind=="dialogue" else "đoạn văn"
        term=f' có từ “{req.term}”' if req.term else ""
        lines=[f"**{len(rows)}/{req.count or 1} {noun}{term} từ sách**"]
        for i,r in enumerate(rows,1):
            lines.extend([f"**{i}.**",r["display_label"],f"Nguồn: Lớp {r['grade']}, tập {r['volume']}, trang PDF {r['page']}.",""])
        if req.kind=="dialogue":lines.append("Trích hai lượt nói liền nhau theo dữ liệu OCR; chưa đối chiếu toàn bộ ảnh PDF.")
        if len(rows)<(req.count or 1):lines.append(f"Chỉ tìm được {len(rows)} {noun} đủ bằng chứng; không tự tạo để bù.")
    return "\n".join(lines)

def remember(context,rows,req):
    if req.kind!="vocab" or not rows:return
    context.lexical_batch=[{k:v for k,v in r.items() if k!="_anchors"} for r in rows]
    context.lexical_term=None
    context.lexical_grade=None;context.lexical_volume=None
    context.lexical_count=len(rows)
    context.lexical_pending_spelling=[]
    context.lexical_filter_grade=req.grade
    context.lexical_filter_volume=req.volume
    if req.unit is not None:context.unit=req.unit
    if req.grade is not None:context.grade=req.grade

def answer_kb(service,question,req,reader):
    from .service import QAResult
    from .intent_classifier import IntentDecision
    allowed=set(service._graph_index().dataset_graphs)
    rows,error=collect(req,reader,allowed=allowed)
    query=None
    if rows:
        pairs={(r["graph"],bid) for r in rows for _,bid,_ in r["_anchors"]}
        assert all(_GRAPH.fullmatch(g) and _BLOCK.fullmatch(b) and g in allowed for g,b in pairs)
        values=" ".join(f"(<{g}> {json.dumps(b)})" for g,b in sorted(pairs))
        query=f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label WHERE {{
 VALUES (?g ?blockId) {{ {values} }}
 GRAPH ?g {{ ?b a ex:SourceBlock ; ex:sourceBlockId ?blockId ; ex:labelEn ?label ; ex:partOfPage ?p . ?p ex:pageNumber ?pageNum . }}
}}"""
        raw=service._bindings_to_rows(service.fuseki.query(query)["results"]["bindings"])
        proof={(r["g"],r["blockId"],int(r["pageNum"]),r["label"]) for r in raw}
        rows=[r for r in rows if all((r["graph"],bid,n,text) in proof for n,bid,text in r["_anchors"])]
        if not rows:error="Chưa xác minh lại được SourceBlock trong RDF của phạm vi đang chọn."
    if req.kind=="dialogue":rows=rows[:req.count or 1]
    intent=IntentDecision({"vocab":"GET_VOCAB","dialogue":"GET_DIALOGUE","passage":"GET_READING"}[req.kind],.99,"typed scoped learning")
    remember(service.context,rows,req)
    result_rows=[]
    for r in rows:
        clean={k:v for k,v in r.items() if k!="_anchors"}
        clean["source_blocks"]=[b for _,b,_ in r["_anchors"]]
        # collect selected this exact Unit and RDF checked the anchors.
        # The Unit guard still verifies the registered BookMap row itself.
        if req.unit is not None:
            clean["unit_number"]=str(req.unit)
        result_rows.append(clean)
    return QAResult(question,intent,link_entities(question),None,query,result_rows,
                    render(req,rows) if rows else error or "Chưa đủ bằng chứng.",
                    error=None if rows else "scoped_learning_no_evidence",graphs=sorted({r["graph"] for r in rows}),context=service.context)

def answer_rag(question,req,reader,selected_graph=None,*,primary_wordlist_only=False):
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    rows,error=collect(req,reader,selected_graph=selected_graph)
    if req.kind=="dialogue":rows=rows[:req.count or 1]
    sources=[]
    for r in rows:
        source=reader.registered_source(int(r["grade"]),int(r["volume"]))
        anchors=list(dict.fromkeys(r["_anchors"]))
        if req.kind=="vocab" and primary_wordlist_only:
            # collect has already checked the BookMap association and linked
            # glossary context. The hard Unit guard sees only the registered
            # primary Wordlist anchor per row, not auxiliary OCR cells.
            anchors=[a for a in anchors if a[:2]==(int(r["page"]),r["block"])]
            if len(anchors)!=1:
                return KBRagResult(question,"insufficient_evidence","GET_VOCAB",
                    "Chưa xác minh được nguồn từ vựng trong Unit đã chọn.",
                    [],[],{},{"route":"scoped_wordlist_primary_anchor_missing"},[],
                    "", "rag_exact_source",{"validation_status":"fail_closed"})
        for i,(n,bid,value) in enumerate(anchors):
            item=_citation(source,n,bid,value,unit=req.unit,role="pdf_page_text",number=len(sources)+1)
            if req.kind=="vocab" and (n,bid)==(int(r["page"]),r["block"]):
                # Only the selected term's physical primary block can carry
                # per-word speech proof. Auxiliary gloss/IPA citations cannot.
                item["unit_vocab_row"]={
                    **{k:v for k,v in r.items() if k!="_anchors"},
                    "source_blocks":[bid],
                    "unit_number":req.unit,
                }
            sources.append(item)
    answer=render(req,rows) if rows else error or "Chưa đủ bằng chứng."
    return KBRagResult(question,"answered" if rows else "insufficient_evidence",
        {"vocab":"GET_VOCAB","dialogue":"GET_DIALOGUE","passage":"GET_READING"}[req.kind],
        answer,sources,[],{},{"route":"scoped_learning_exact_source","embedding_executed":False},[],answer,"rag_exact_source",{"validation_status":"source_bound_no_generation"})
