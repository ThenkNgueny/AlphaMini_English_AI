"""Answer named curriculum sections using physical OCR regions and RDF readback."""
from __future__ import annotations
import re
from collections import defaultdict
from .curriculum_sections_v1 import section_index,parse_section,matches,TITLES
from .coursework_index_v1 import book_index,GRAPH,NOISE
from .coursework_answer_v1 import MISSING,TRANSLATIONS
from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .source_exercise_v3 import _exercise_blocks_query
from .service import QAResult
from .semantic_facets_v3 import fold
from .coursework_presentation_v1 import exercise_block, overview_blocks, key, SECTIONS
from .coursework_enrichment_v1 import enrich_task, support_lines, wants_answers, wants_explanations, wants_text_only, text_candidate_row, text_structure_eligible
from .coursework_content_enrichment_v1 import is_section_heading, is_learning_outcome

def name(r):
    title=TITLES.get(r["kind"],r["kind"])
    if r["kind"]=="selfcheck" and r["number"] is not None:title=f"Review {r['number']} · Self-check"
    elif r["number"] is not None:title+=f" {r['number']}"
    if r["facet"]:title+=" · "+TITLES.get(r["facet"],r["facet"])
    return title

def answer_section(service,question,req,*,reader=None,selected_graph=None,study_grade=None,study_volume=None,study_unit=None):
    e=link_entities(question)
    named=bool(e.grades or e.volumes or e.pages)
    named_unit=bool(e.units)
    if service is not None:e=service._apply_context(e)
    else:
        if not e.grades and study_grade:e.grades=[study_grade]
        if not e.volumes and not named and study_volume:e.volumes=[study_volume]
        if not e.units and not named and study_unit:e.units=[study_unit]
    if named and not named_unit:e.units=[]
    if req["lesson"] is not None:e.lessons=[req["lesson"]]
    else:e.lessons=[]
    # A named grade without volume should search all physical volumes.
    explicit=link_entities(question)
    if explicit.grades and not explicit.volumes:e.volumes=[]
    if explicit.pages:e.pages=explicit.pages
    physical={}
    if reader is None:
        idx=service._graph_index()
        graphs=sorted(g for g in idx.dataset_graphs if re.fullmatch(GRAPH+r"[0-9a-f]{64}",g) and
            any((not e.grades or b.grade in e.grades) and (not e.volumes or b.volume in e.volumes)
                for b in idx.dataset_books.get(g,[])))
    else:
        for grade in (e.grades or range(1,13)):
            for volume in (e.volumes or (1,2)):
                try:
                    book=reader.registered_source(grade,volume)
                    graph=GRAPH+book.source_sha256
                    if selected_graph and selected_graph!=graph:continue
                    d=reader._dataset(book)
                    physical[graph]=(book,{p["page_number"]:{b["block_id"]:str(b.get("normalized_text") or "").strip() for b in p.get("blocks",[]) if b.get("block_id")} for p in d["pages"]})
                except (OSError,ValueError,KeyError):continue
        graphs=sorted(physical)
    intent=IntentDecision("GET_CURRICULUM_SECTION",.96,"source_heading_regions",
        action="count" if req["count"] else "list",content_type="exercise" if req["exercise"] else "lesson")
    queries=[];cache={}
    def source(g,n):
        if reader is not None:return physical[g][1].get(n,{})
        key=(g,n)
        if key not in cache:
            query=_exercise_blocks_query(n,[g]);queries.append(query)
            result=service.fuseki.query(query)
            cache[key]={x.get("blockId"):x.get("label") for x in service._bindings_to_rows(result.get("results",{}).get("bindings",[])) if x.get("g")==g}
        return cache[key]
    def exact(g,b,t,n=None):
        if n is None:
            m=re.search(r"-p(\d+)-b\d+$",b)
            if not m:return False
            n=int(m.group(1))
        return source(g,n).get(b)==t
    def response(lines,rows,error=None):
        return QAResult(question=question,intent=intent,entities=e,planned=None,sparql_query=queries[0] if queries else None,
            rows=rows,answer_text="\n".join(lines),error=error,graphs=graphs,context=service.context if service is not None else None,source_queries=queries)
    regs=[];gaps=0
    for g in graphs:
        try:
            regs.extend(r for r in section_index(g)["regions"] if matches(r,req,e))
        except (OSError,ValueError,TypeError,KeyError):gaps+=1
    regs.sort(key=lambda r:(r["grade"],r["volume"],r["start"],r["block"],r["facet_block"] or ""))
    if not regs:
        return response(["Chưa nhận diện được mục "+", ".join(TITLES.get(k,k) for k in req["kinds"])+" trong phạm vi sách được hỏi. Các lớp không có cùng cấu trúc; không tự tạo mục hoặc bài tập không có nguồn."],[],"curriculum_section_not_found")
    # Source validation of every displayed heading, including parent and child.
    regs=[r for r in regs if exact(r["graph"],r["block"],r["heading"]) and
        (not r["facet_block"] or exact(r["graph"],r["facet_block"],r["facet_heading"]))]
    if not regs:return response(["Tiêu đề OCR chưa khớp với RDF nguồn."],[],"curriculum_source_gap")
    q=fold(question)
    show_answers=wants_answers(question)
    text_only=wants_text_only(question)
    amount=re.search(r"\b(\d{1,2})\s+(?:bai\s+(?:tap|nghe|doc|viet|luyen|on tap|cung co)|hoat dong|(?:review\s+|revision\s+)?exercises?|tasks?|tu vung|tu moi)\b",q)
    part=max(1,e.list_part)
    explicit_item=re.search(r"\b(?:bai tap|exercise|cau)\s+(?:so\s+)?(\d{1,2})\b",q)
    # A section's body is limited to the exact source-block membership.
    block_region={(r["graph"],b["block"]):r for r in regs for b in r["blocks"]
                  if not e.pages or b["page"] in e.pages}
    # New source-bound structural renderer: select printed tasks from the
    # physical PDF page geometry, not from scattered OCR fragments.
    # It applies to every review-style section, not a specific Unit/page.
    if req["exercise"] and any(r["kind"] in {
        "looking_back","review","selfcheck","funtime",
        "extensionactivities"} for r in regs):
        from .coursework_layout_v2 import extract_review_tasks, format_exercise
        verified=extract_review_tasks(regs,readback=exact)
        if text_only:
            raw_map={(g,t["block"]):t for g in graphs for t in book_index(g)["items"]}
            verified=[r for r in verified if text_structure_eligible(r,raw_map)]
        if explicit_item:
            verified=[r for r in verified if r.get("number")==int(explicit_item.group(1))]
        if verified:
            size=min(30,max(1,int(amount.group(1)) if amount else
                              (30 if re.search(r"\b(?:tat ca|toan bo|all|every)\b",q)
                               else 12)))
            start=(part-1)*size
            page=verified[start:start+size]
            if req["count"]:
                return response([f"Nhận diện {len(verified)} bài/hoạt động theo "
                    "chỉ dẫn và bố cục của PDF gốc; không tự suy ra đáp án."],[])
            lines=["## Ôn tập và thực hành","",
                   f"Đã trích xuất {len(verified)} bài có chỉ dẫn từ PDF. "
                   "Dưới đây là các bài theo thứ tự in trong sách.",""]
            # Preserve the originating section title for RAG citation
            # and its exact RDF SourceBlock readback.
            region_by_page={}
            for reg in regs:
                for pn in range(int(reg["start"]),int(reg["end"])+1):
                    region_by_page.setdefault((reg["graph"],pn),reg)
            for i,r in enumerate(page,start+1):
                reg=region_by_page.get((r["graph"],r["page"]))
                if reg is None:
                    continue
                r["section_heading_block"]=reg["block"]
                r["section_heading"]=reg["heading"]
                r["curriculum_section"]=reg["kind"]
                r["curriculum_facet"]=reg.get("facet")
                enriched=enrich_task(r,readback=exact,show_answers=show_answers,section=reg,allow_content=False)
                r.update(enriched)
                lines.extend([format_exercise(r,i),*support_lines(r,show_answers,explain=wants_explanations(question)),""])
            if len(verified)>start+size:
                lines.append(f"Còn {len(verified)-start-size} bài; "
                             f"hỏi 'phần {part+1}' để xem tiếp.")
            return response(lines,page,None)
    task_rows=[]
    for g in graphs:
        if not any(r["graph"]==g for r in regs):continue
        for t in book_index(g)["items"]:
            if is_section_heading(t) or is_learning_outcome(t):continue
            if text_only:
                t=text_candidate_row(t)
                if t is None:continue
            r=block_region.get((g,t["block"]))
            if not r:continue
            if (not r["heading_inferred"] and t["block"]==r["block"]) or t["block"]==r["facet_block"]:continue
            if explicit_item and t["number"]!=int(explicit_item.group(1)):continue
            task_rows.append((r,t))
    if req["exercise"] and "looking_back" in req["kinds"] and not explicit_item and not text_only:
        covered={(r["graph"],r["block"],r["facet_block"]) for r,t in task_rows}
        from .coursework_index_v1 import VISUAL
        for r in regs:
            if r["kind"]!="looking_back" or not r["facet"] or (r["graph"],r["block"],r["facet_block"]) in covered:continue
            # Never use a neighboring page, inferred heading or another facet.
            bs=[b for b in r["blocks"] if b["page"]==r["start"] and b["block"] not in {r["block"],r["facet_block"]}]
            if not bs:continue
            # A first-line OCR prefix may corrupt the instruction verb, or
            # the instruction may start with a declarative problem statement.
            # Detect these as candidates, retaining exact raw OCR strings.
            def instructionish(text):
                compact=re.sub(r"\s+","",text.casefold())
                return bool(re.match(r"^(?:[a-z0-9]{0,3})(?:listenand|listenagain|readand|readthe|write|complete|choose|match|fill|putthe|findthe|correctthe|thereisamistake|therearemistakes|eachsentence)",compact))
            if not instructionish(bs[0]["text"]):continue
            inst=[]
            for b in bs[:4]:
                if re.match(r"^\d{1,3}[.)]",b["text"]):break
                inst.append(b)
                if re.search(r"[.!?]$",b["text"]):
                    # A following explicit instruction may be a second line.
                    nxt=bs[len(inst)] if len(inst)<len(bs) else None
                    if not nxt or not re.match(r"^(?:then\s+|find\s+|correct\s+|use\s+|practise\s+)",nxt["text"],re.I):break
            if not inst or len(inst)==len(bs):continue
            label=" ".join(b["text"] for b in inst)
            body=bs[len(inst):]
            if not any(re.match(r"^\d{1,3}[.)]",b["text"]) for b in body):continue
            missing=["layout_unverified"]
            if r["facet"]=="pronunciation" and re.search(r"listen",label,re.I):missing.append("audio")
            if VISUAL.search(label):missing.append("image")
            task_rows.append((r,dict(graph=r["graph"],grade=r["grade"],volume=r["volume"],unit=r["unit"],
                page=r["start"],lesson=r.get("lesson"),section="unit",section_id=f"unit-{r['unit']}",
                number=None,label=label,kind="exercise",status="partial",missing=missing,
                block=inst[0]["block"],instruction_blocks=inst,content_blocks=body,
                content_lines=[b["text"] for b in body],source="EXACT_SOURCEBLOCK_OCR",answer_key_verified=False)))
    if req["count"]:
        n=len(task_rows) if req["exercise"] else len({(r["graph"],r["block"],r["kind"],r["number"]) for r in regs})
        return response([f"Nhận diện {n} "+("bài tập/hoạt động" if req["exercise"] else "mục")+" theo tiêu đề và OCR nguồn. Đây không phải số lượng đã kiểm định trực quan từng trang."],[])
    if req["exercise"]:
        size=min(30,max(1,int(amount.group(1)) if amount else (30 if re.search(r"\b(?:tat ca|toan bo|all|every)\b",q) else 12)))
        if amount and not explicit_item:
            task_rows.sort(key=lambda rt:(rt[1]["status"]!="text_candidate","audio" in rt[1]["missing"],"task_content" in rt[1]["missing"],not bool(rt[1]["content_lines"]),len(rt[1]["missing"]),rt[1]["page"],rt[1]["block"]))
        else:task_rows.sort(key=lambda rt:(rt[1]["grade"],rt[1]["volume"],rt[1]["page"],rt[1]["block"]))
        first=(part-1)*size
        lines=["## Bài tập và thực hành"]
        if any(r["kind"] in {"review","selfcheck","looking_back"} for r in regs):lines=["## Ôn tập và thực hành"]
        lines.extend(["",f"Nhận diện {len(task_rows)} bài tập/hoạt động trong mục được hỏi."])
        out=[]
        for i,(r,t) in enumerate(task_rows[first:first+size],first+1):
            g=t["graph"];page=t["page"]
            if not all(exact(g,b["block"],b["text"],page) for b in t["instruction_blocks"]):continue
            missing=list(t["missing"]);body=t["content_blocks"]
            # Never show neighboring text from another section or unverified OCR.
            filtered=[b for b in body if block_region.get((g,b["block"])) is r and exact(g,b["block"],b["text"],page)]
            if len(filtered)!=len(body):missing.append("layout_unverified")
            if not filtered and "task_content" not in missing:missing.append("task_content")
            if r["facet"]=="listening" and "audio" not in missing:missing.append("audio")
            excerpts=t["content_lines"] if len(filtered)==len(body) else [b["text"] for b in filtered]
            title=f"Lớp {r['grade']}, tập {r['volume']}"+(f" · Unit {r['unit']}" if r["unit"] is not None else "")+" · "+name(r)
            if r["heading_inferred"]:
                title+=(" (Lesson suy ra từ vị trí trang)" if r["kind"]=="lesson" else " (mục xác định từ tiêu đề kỹ năng và trang kế tiếp)")
            tr=TRANSLATIONS.get(fold(re.sub(r"^\d{1,2}[.)]?\s*","",t["label"])))
            display=dict(t,missing=list(dict.fromkeys(missing)),content_lines=excerpts,content_blocks=filtered)
            display=enrich_task(display,readback=lambda gg,b,txt,p: block_region.get((gg,b)) is r and exact(gg,b,txt,p),show_answers=show_answers,section=r)
            lines.extend(exercise_block(display,i,title,tr,MISSING));lines.extend(support_lines(display,show_answers,explain=wants_explanations(question)))
            out.append(dict(display,lesson=r.get("lesson"),curriculum_section=r["kind"],curriculum_facet=r["facet"],
                section_heading_block=r["block"],section_heading=r["heading"],facet_block=r["facet_block"],facet_heading=r["facet_heading"]))
        if len(task_rows)>first+size:lines.append(f"Còn {len(task_rows)-first-size} mục; thêm 'phần {part+1}' vào câu hỏi để xem tiếp.")
        if not out:lines.append("Có tiêu đề nguồn nhưng chưa nhận diện được đề bài đủ chứng cứ trong mục này.")
        return response(lines,out,None if out else "curriculum_exercise_gap")
    # Content mode: show an overview of the actual headings, followed by
    # exact source excerpts, not a generated lesson summary or answer key.
    # Paginate per region rather than dumping every book's source blocks.
    size=12;first=(part-1)*size
    lines=["## Ôn tập kiến thức" if any(r["kind"] in {"review","selfcheck","looking_back"} for r in regs) else "## Nội dung học theo cấu trúc sách",""]
    if any(r["kind"] in {"closer1","closer2"} for r in regs) and "language" in req["kinds"]:
        lines.append("Ở sách này, phần ngôn ngữ được trình bày trong A closer look 1/2, không nhất thiết có tiêu đề Language riêng.")
    out=[]
    for r in regs[first:first+size]:
        g=r["graph"]
        notes=[]
        if r["heading_inferred"]:
            notes.append("Số Lesson suy ra từ vị trí trang; tiêu đề OCR chưa rõ" if r["kind"]=="lesson" else "Mục Skills 1 suy ra từ tiêu đề Reading/Speaking và Skills 2 trang kế tiếp; không khẳng định nhãn OCR bị thiếu")
        candidates=[b for b in r["blocks"] if (not e.pages or b["page"] in e.pages) and b["block"] not in {r["block"],r["facet_block"]} and len(b["text"])>=3 and not NOISE.fullmatch(b["text"])]
        if r["facet"] in {"grammar","pronunciation","vocabulary"}:
            # Preserve physical order while favoring typed evidence and heading
            # content. Do not call isolated OCR words a verified Wordlist entry.
            preferred=[b for b in candidates if b["content_type"] in {"grammar","vocabulary","sentence_pattern","example_sentence","heading"}]
            if preferred:candidates=preferred
        sample=[]
        for b in candidates:
            if len(sample)>=min(12,int(amount.group(1)) if amount else 8):break
            if exact(g,b["block"],b["text"],b["page"]):sample.append(b)
        tasks=[t for rr,t in task_rows if rr is r]
        verified_tasks=[]
        for t in tasks[:5]:
            if all(exact(g,b["block"],b["text"],t["page"]) for b in t["instruction_blocks"]):
                verified_tasks.append(t)
        if r["facet"]=="listening" or any("audio" in t["missing"] for t in verified_tasks):notes.append("Cần audio gốc")
        if any("image" in t["missing"] or "possible_image" in t["missing"] for t in verified_tasks):notes.append("Cần hoặc có thể cần hình minh họa gốc")
        if any("layout_unverified" in t["missing"] for t in verified_tasks):notes.append("Bố cục bài tập chưa được đối chiếu PDF")
        # Parent section headings can be printed on the preceding page when
        # a Grammar/Pronunciation facet continues on the next page. Cite the
        # actual heading's page, not the facet's start, for the source row.
        # The region start remains separate; child excerpts keep their pages.
        heading_page=re.search(r"-p(\d+)-b\d+$",r["block"])
        if heading_page is None:continue
        out.append(dict(graph=g,grade=r["grade"],volume=r["volume"],unit=r["unit"],lesson=r.get("lesson"),
            page=int(heading_page[1]),start_page=r["start"],end_page=r["end"],section=r["kind"],curriculum_section=r["kind"],curriculum_facet=r["facet"],
            block=r["block"],label=r["heading"],facet_block=r["facet_block"],facet_heading=r["facet_heading"],section_number=r["number"],
            heading_inferred=r["heading_inferred"],content_blocks=sample,activities=[t["label"] for t in verified_tasks],activity_blocks=[b for t in verified_tasks for b in t["instruction_blocks"]],
            status="source_excerpt",missing=["audio"] if r["facet"]=="listening" else [],presentation_notes=notes))
    lines.extend(overview_blocks(out,section_name=name,source_kind="Dataset JSON (RAG, chưa đối chiếu RDF)" if reader is not None else "RDF"))
    if len(regs)>first+size:lines.append(f"Còn {len(regs)-first-size} vùng nội dung; thêm 'phần {part+1}' vào câu hỏi.")
    if gaps:lines.append("Một số sách chưa đọc được chỉ mục.")

    return response(lines,out,None if out else "curriculum_section_page_empty")

def answer_section_rag(question,req,reader,selected_graph=None,**study):
    """Independent physical Dataset retrieval; never calls Fuseki."""
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    result=answer_section(None,question,req,reader=reader,selected_graph=selected_graph,**study)
    sources=[];seen=set()
    for r in result.rows:
        book=reader.registered_source(r["grade"],r["volume"])
        if GRAPH+book.source_sha256!=r["graph"]:continue
        if "instruction_blocks" in r:
            anchors=list(r["instruction_blocks"])+list(r.get("content_blocks",[]))
            anchors.append({"block":r["section_heading_block"],"text":r["section_heading"]})
        else:
            anchors=[{"block":r["block"],"text":r["label"]}]+r.get("content_blocks",[])+r.get("activity_blocks",[])
        if r.get("facet_block"):anchors.append({"block":r["facet_block"],"text":r["facet_heading"]})
        anchors.extend(r.get("exercise_reference_blocks",[]))
        anchors.extend(r.get("exercise_continuation_blocks",[]))
        anchors.extend(r.get("source_answer_key",{}).get("evidence",[]))
        for b in anchors:
            bid=b["block"];m=re.search(r"-p(\d+)-b\d+$",bid)
            key=(r["graph"],bid)
            if not m or key in seen:continue
            seen.add(key)
            sources.append(_citation(book,int(m.group(1)),bid,b["text"],unit=r.get("unit"),role="pdf_page_text",number=len(sources)+1))
    answer=result.answer_text
    return KBRagResult(question,"answered" if sources else "insufficient_evidence","GET_CURRICULUM_SECTION",
        answer,sources,[],{},{"route":"curriculum_exact_source","embedding_executed":False},[],answer,"rag_exact_source",{"validation_status":"source_bound_no_generation"})

