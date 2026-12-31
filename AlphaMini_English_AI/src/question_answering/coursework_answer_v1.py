"""Structured coursework response using registered source graphs and OCR geometry."""
from __future__ import annotations
import re
from .service import QAResult
from .coursework_index_v1 import book_index
from .source_exercise_v3 import _exercise_blocks_query
from .semantic_facets_v3 import interpret,fold
from .coursework_presentation_v1 import exercise_block, key, SECTIONS
from .coursework_enrichment_v1 import enrich_task, support_lines, wants_answers, wants_explanations, wants_text_only, text_candidate_row, text_structure_eligible, unique_text_rows
from .coursework_content_enrichment_v1 import is_section_heading, is_learning_outcome

MISSING={
    "audio":"Cần audio/bản ghi âm gốc",
    "image":"Cần hình ảnh hoặc sơ đồ trong sách",
    "possible_image":"Có thể cần hình minh họa để xác định đáp án",
    "referenced_context":"Cần nội dung được đề bài dẫn chiếu",
    "task_content":"Chưa nhận diện đủ nội dung câu hỏi",
    "ocr_instruction":"Chỉ dẫn OCR có thể bị cắt",
    "layout_unverified":"Bố cục và các lựa chọn chưa được đối chiếu PDF",
    "ocr_spacing":"OCR có dấu hiệu mất khoảng trắng",
    "formatting":"Cần định dạng gốc (chữ gạch chân/in đậm/đánh dấu)",
    "partner":"Cần bạn học hoặc hoạt động nhóm theo đề bài",
    "long_excerpt":"Nội dung dài, cần xem đầy đủ trang PDF",
    "source_readback_gap":"Một số block không khớp RDF nguồn",
}
TITLES={"review":"Review","selfcheck":"Self-check","funtime":"Fun time",
        "extensionactivities":"Extension activities","revision":"Revision","test":"Test"}
# Controlled translation of instructional action vocabulary, not textbook answers.
TRANSLATIONS={
    "listen and repeat":"Nghe và lặp lại",
    "listen and tick":"Nghe và đánh dấu",
    "listen and circle":"Nghe và khoanh tròn",
    "listen and read":"Nghe và đọc",
    "listen and chant":"Nghe và đọc theo nhịp",
    "look and write":"Nhìn và viết",
    "look and trace":"Nhìn và tô theo nét",
    "write and say":"Viết và nói",
    "write the words":"Viết các từ",
    "read and tick":"Đọc và đánh dấu",
    "read and circle":"Đọc và khoanh tròn",
    "read and match":"Đọc và nối",
    "look again and circle":"Nhìn lại và khoanh tròn",
    "find and circle the words then say":"Tìm và khoanh tròn các từ, sau đó đọc",
    "point and say":"Chỉ và nói",
    "let s play":"Cùng chơi",
    "let s sing":"Cùng hát",
    "let s write":"Cùng viết",
    "let s talk":"Cùng nói",
}

def _label(row):
    kind=row["section"]
    if kind=="unit":
        return f"Unit {row['unit']}" + (f" · Lesson {row['lesson']}" if row.get("lesson") else "")
    title=TITLES.get(kind,kind)
    num=row.get("section_number")
    if kind=="selfcheck" and num is not None:return f"Review {num} · Self-check"
    if num is not None:
        return f"{title} {num}" if kind in {"review","test"} else f"{title} (mục {num})"
    return title

def _match_section(s,kind,num):
    if kind=="review" and s["kind"]=="selfcheck":pass
    elif s["kind"]!=kind:return False
    return num is None or s["number"]==num

def answer_indexed(service,question,entities,intent,selected,*,physical=None):
    semantic=interpret(question);q=fold(question)
    show_answers=wants_answers(question,semantic)
    text_only=wants_text_only(question)
    indexed=[];sections=[];gaps=[]
    for graph in selected:
        try:
            book=book_index(graph)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            gaps.append(graph);continue
        # Same physical book as the registered graph, not a similar title.
        if not book["items"]:gaps.append(graph)
        indexed.extend(r for r in book["items"] if not (is_section_heading(r) or is_learning_outcome(r)));sections.extend(book["sections"])
    section_map={(s["graph"],s["id"]):s for s in sections}
    for row in indexed:
        sec=section_map.get((row["graph"],row["section_id"]))
        # Do not mutate cached rows; the section lookup remains local.
        if sec is not None and sec["graph"]!=row["graph"]:raise ValueError("section graph mismatch")
    rows=[dict(r,section_number=section_map.get((r["graph"],r["section_id"]),{}).get("number"))
          for r in indexed]
    rows=[r for r in rows if (not entities.pages or r["page"] in entities.pages)
          and (not entities.units or r["unit"] in entities.units)
          and (not entities.lessons or r["lesson"] in entities.lessons)]
    review_mode=intent.intent in ("GET_REVIEW","GET_TEST")
    chosen_sections=[]
    fallback=False
    if review_mode:
        sub=(semantic.review_subtype if semantic else None) or "review"
        target={"self_check":"selfcheck","fun_time":"funtime","extension":"extensionactivities","review":"review"}.get(sub,"review")
        if intent.intent=="GET_TEST":target="test"
        num=semantic.review_number if semantic else None
        chosen_sections=[s for s in sections if _match_section(s,target,num)
                         and (not entities.pages or any(s["start"]<=p<=s["end"] for p in entities.pages))]
        if intent.intent=="GET_TEST" and not chosen_sections:
            fallback=True;chosen_sections=[s for s in sections if s["kind"] in {"review","selfcheck"}]
        keys={(s["graph"],s["id"]) for s in chosen_sections}
        rows=[r for r in rows if (r["graph"],r["section_id"]) in keys]
    elif intent.intent in ("GET_EXERCISE","SAMPLE_EXERCISES"):
        exercises=[r for r in rows if r["kind"]=="exercise"]
        if exercises:rows=exercises
    skills=semantic.skills if semantic and not text_only else ()
    if skills:
        def has_skill(r):
            t=fold(r["label"])
            compact=t.replace(" ","")
            patterns={"listen":("listen","chant","audio"),"read":("read",),"write":("write","complete","fill"),"speak":("talk","say","speak","ask","discuss")}
            return any(any(re.search(r"\b"+a,t) or compact.startswith(a) for a in patterns.get(skill,())) for skill in skills)
        rows=[r for r in rows if has_skill(r)]
    # Explicit exercise number is not a request count (e.g. "lấy 1 bài tập").
    number=re.search(r"\b(?:bai tap|exercise|cau)\s+(?:so\s+)?(\d{1,2})\b",q)
    if number:rows=[r for r in rows if r["number"]==int(number.group(1))]
    if text_only:
        rows=[r for row in rows if (r:=text_candidate_row(row)) is not None]
    ordered=sorted(unique_text_rows(rows) if text_only else rows,key=lambda r:(r["grade"],r["volume"],r["page"],r["block"]))
    # Preserve printed order for section and explicit page lists.
    # For a free choice rank text candidates first; if there is no candidate,
    # prioritize usable visible text over instructions with missing audio.
    if not review_mode and not entities.pages and not number:
        def rank(r):
            meaningful=sum(len(s) for s in r["content_lines"])
            return (r["status"]!="text_candidate","audio" in r["missing"],
                    "task_content" in r["missing"],r["kind"]!="exercise",
                    not bool(r["content_lines"]),
                    not bool(re.search(r"\b(?:choose|circle|match|complete|fill|write)\b",r["label"],re.I)),
                    not bool(re.search(r"_{1,}|\.{3,}|\b[a-d][.)]\s|\w\s*/\s*\w"," ".join(r["content_lines"]),re.I)),
                    len(r["missing"]),abs(meaningful-180),
                    r["grade"],r["volume"],r["page"],r["block"])
        ordered=sorted(ordered,key=rank)
    if intent.intent=="SAMPLE_EXERCISES":
        import secrets
        rng=secrets.SystemRandom();groups={}
        for r in ordered:groups.setdefault(r["grade"],[]).append(r)
        for group in groups.values():
            rng.shuffle(group)
            group.sort(key=lambda r:(r["status"]!="text_candidate", "audio" in r["missing"],not bool(r["content_lines"]),len(r["missing"])))
        sequence=[]
        while any(groups.values()):
            for g in sorted(groups):
                if groups[g]:sequence.append(groups[g].pop(0))
        ordered=sequence
    part=max(1,entities.list_part)
    amount=re.search(r"\b(\d{1,2})\s+(?:bai\s+(?:tap|nghe|doc|viet|luyen)|hoat dong|exercises?|tasks?)\b",q)
    size=min(30,max(1,int(amount.group(1)) if amount else entities.requested_count or (20 if review_mode else 8)))
    # A Review number is an ordinal, not the requested count. The entity
    # linker may reuse that number; only an explicit preceding count limits.
    if review_mode and not re.search(r"\b\d+\s+(?:bai tap|hoat dong|cau hoi|exercises?|tasks?)\b",q):
        size=20
    first=(part-1)*size
    selected_rows=ordered[first:first+size]
    page_cache={};queries=[]
    def source(graph,page):
        if physical is not None:return physical.get(graph,{}).get(page,{})
        key=(graph,page)
        if key not in page_cache:
            query=_exercise_blocks_query(page,[graph]);queries.append(query)
            payload=service.fuseki.query(query)
            raw=service._bindings_to_rows(payload.get("results",{}).get("bindings",[]))
            page_cache[key]={r.get("blockId"):r.get("label") for r in raw if r.get("g")==graph}
        return page_cache[key]
    def exact(g,b,t,p):return source(g,p).get(b)==t
    # Physical-page review mode: one authentic instruction = one exercise.
    # SourceBlock readback is mandatory; do not merge options by OCR row.
    # Use the same task identities for count and content questions.
    if intent.intent=="GET_REVIEW" and chosen_sections:
        from .coursework_layout_v2 import extract_review_tasks, format_exercise
        structured=extract_review_tasks(
            chosen_sections,
            readback=lambda g,b,t,p: source(g,p).get(b)==t,
        )
        if text_only:
            raw_map={(r["graph"],r["block"]):r for r in rows}
            structured=[r for r in structured if text_structure_eligible(r,raw_map)]
        if number:
            structured=[r for r in structured if r.get("number")==int(number.group(1))]
        if structured and semantic and semantic.operation=="count":
            return QAResult(
                question=question,intent=intent,entities=entities,
                planned=None,sparql_query=queries[0] if queries else None,
                rows=[],answer_text=(
                    f"Nhận diện {len(structured)} bài/hoạt động có chỉ dẫn "
                    "và bố cục xác minh qua SourceBlock PDF, "
                    "không phải số lượng các dòng OCR rời."
                ),
                error=None,graphs=selected,context=service.context if service is not None else None,
            )
        if structured:
            size=min(30,max(1,int(amount.group(1)) if amount
                              else entities.requested_count or 12))
            page_rows=structured[(part-1)*size:part*size]
            lines=["## Ôn tập và thực hành","",
                   f"Đã nhận diện {len(structured)} bài có chỉ dẫn trên PDF. "
                   "Mỗi bài là một nhóm riêng theo bố cục nguồn.",""]
            for n,r in enumerate(page_rows,(part-1)*size+1):
                anchor=next((sec for sec in chosen_sections
                             if sec["graph"]==r["graph"] and
                             sec["start"]<=r["page"]<=sec["end"]),None)
                if anchor:
                    r["section_heading_block"]=anchor["block"]
                    r["section_heading"]=anchor["heading"]
                page_rows[n-(part-1)*size-1]=r=enrich_task(r,readback=exact,show_answers=show_answers,section=anchor,allow_content=False)
                lines.extend([format_exercise(r,n),*support_lines(r,show_answers,explain=wants_explanations(question)),""])
            if len(structured)>part*size:
                lines.append(f"Còn {len(structured)-part*size} bài; "
                             f"hỏi phần {part+1} để tiếp tục.")
            return QAResult(
                question=question,intent=intent,entities=entities,
                planned=None,sparql_query=queries[0] if queries else None,
                rows=page_rows,answer_text="\\n".join(lines),
                error=None,graphs=selected,context=service.context if service is not None else None,
            )
    out=[];readback_drops=0
    for row in selected_rows:
        actual=source(row["graph"],row["page"])
        if not all(actual.get(x["block"])==x["text"] for x in row["instruction_blocks"]):
            readback_drops+=1;continue
        row=dict(row)
        if any(actual.get(x["block"])!=x["text"] for x in row["content_blocks"]):
            row["content_blocks"]=[]
            row["content_lines"]=[]
            row["missing"]=list(dict.fromkeys([*row["missing"],"source_readback_gap"]))
            row["status"]="partial"
        row=enrich_task(row,readback=exact,show_answers=show_answers)
        row["context"]=[] # legacy context must not be rendered as actual questions
        row["related_activities"]=[]
        out.append(row)
    lines=[]
    if semantic and semantic.operation=="count":
        lines.append(f"Nhận diện {len(ordered)} mục phù hợp từ dữ liệu OCR. Đây không phải số bài tập đã kiểm định đầy đủ.")
        return QAResult(question=question,intent=intent,entities=entities,planned=None,sparql_query=None,
            rows=[],answer_text="\n".join(lines),error=None,graphs=selected,context=service.context if service is not None else None)
    if fallback:lines.append("Không tìm thấy tiêu đề Test riêng. Dưới đây là phần ôn tập trong sách, không phải đề thi chính thức.")
    if review_mode and chosen_sections:
        lines.extend(["## Ôn tập và thực hành","", "**Phạm vi ôn tập**",""])
        for s in chosen_sections:
            # Check the heading against the exact graph before displaying it.
            match=re.search(r"-p(\d+)-b\d+$",s["block"])
            p=int(match.group(1)) if match else s["start"]
            if source(s["graph"],p).get(s["block"])!=s["heading"]:continue
            title=TITLES.get(s["kind"],s["kind"])
            if s["number"] is not None:title=(f"Review {s['number']} · Self-check" if s["kind"]=="selfcheck" else f"{title} {s['number']}")
            lines.append(f"- Lớp {s['grade']}, tập {s['volume']} · {title} · trang PDF {s['start']}–{s['end']}")
    if text_only:lines.append("Chỉ lấy bài có thể làm bằng văn bản, không cần nghe hoặc nhìn hình.")
    if not out:
        lines.append("Chưa tìm được bài tập có nguồn khớp trong phạm vi được hỏi. Không khẳng định sách không có bài đó.")
    else:
        if not review_mode:lines.append("## Bài tập và thực hành")
        lines.extend(["",f"Hiển thị {len(out)} bài trong {len(ordered)} mục nhận diện.",""])
        if not review_mode and not any(r["status"]=="text_candidate" for r in out):
            lines.append("Chưa tìm được bài có đủ dấu hiệu làm độc lập bằng văn bản trong phạm vi này. Dưới đây là nội dung trích được, có ghi rõ phần còn thiếu.")
        for i,r in enumerate(out,first+1):
            label=r["label"]
            trans=TRANSLATIONS.get(fold(re.sub(r"^\d{1,2}[.)]?\s*","",label)))
            scope=f"Lớp {r['grade']} · Tập {r['volume']} · {_label(r)}"
            lines.extend(exercise_block(r,i,scope,trans,MISSING))
            lines.extend(support_lines(r,show_answers,explain=wants_explanations(question)))
        if len(ordered)>first+size:lines.append(f"\nCòn {len(ordered)-first-size} mục nhận diện. Hỏi 'phần {part+1}' để xem tiếp.")
    if gaps or readback_drops:lines.append("Một số đề bài chưa có đủ nội dung.")
    if show_answers and not out:lines.append("Chưa có đủ căn cứ để cung cấp đáp án.")
    return QAResult(question=question,intent=intent,entities=entities,planned=None,
        sparql_query=queries[0] if queries else None,rows=out,answer_text="\n".join(lines),
        error=None if out or chosen_sections else "coursework_source_mapping_gap",
        graphs=selected,context=service.context if service is not None else None)
