"""Full-unit study dossier composed from registered book proof and text coursework."""
from __future__ import annotations
import re,json,hashlib
from pathlib import Path
from collections import defaultdict
from .source_unit_study_summary_v2 import parse_study_intent,_fold,_topic_vi,_section_vi,_VI,extract_printed_outline
from .source_unit_core_learning_v4 import _verified_pages,_printed_grammar,_printed_reading
from .source_grammar_structured_reader_v1 import render_verified_structured_grammar
from .unit_wordlist_shared_source_v1 import visible_unit_wordlist
from .curriculum_sections_v1 import section_index,TITLES
from .coursework_index_v1 import book_index
from .coursework_enrichment_v1 import text_candidate_row,unique_text_rows,enrich_task,support_lines,wants_answers,wants_explanations
from .coursework_presentation_v1 import exercise_block
from .coursework_answer_v1 import MISSING,TRANSLATIONS
from .semantic_facets_v3 import fold

def is_full_dossier(question):
    r=parse_study_intent(question)
    if not r or not r.requested_all:return False
    q=_fold(question)
    return bool(re.search(r"\b(?:toan bo|tron bo|day du|tat ca|entire|whole|full|all)\s+(?:noi dung|cac phan|unit|the unit|content|sections)\b",q) and
                (not r.facets or len(set(r.facets))>=3 or re.search(r"\b(?:bai tap|exercises?|mau cau|sentence patterns?|cac phan|sections)\b",q)))

def _source_text(row):
    return str(row.get("label") or "").strip()


def _wordlist_pos(text,refs):
    from .source_wordlist_pos_v1 import annotate_wordlist
    return annotate_wordlist(text,refs)

def _visual_pronunciation(profile,exact,local):
    path=Path(__file__).resolve().parents[2]/"data/reviewed/unit_pronunciation_visual_v1.json"
    if not path.is_file():return None
    try:
        data=json.loads(path.read_text(encoding="utf8"))
        for rec in data.get("records",{}).values():
            if any(rec.get(k)!=profile.get(k) for k in ("grade","volume","unit")) or rec.get("graph")!=profile.get("source_graph"):continue
            if rec.get("review")!="MODEL_VISUAL_PDF_SOUND_TABLE_NOT_HUMAN_GOLD":continue
            sha=rec["source_sha256"];p=int(rec["page"])
            if rec["graph"].rsplit(":",1)[-1]!=sha:continue
            from .coursework_content_enrichment_v1 import _source_pdf_ok
            if not _source_pdf_ok(sha):continue
            if not all(exact(rec["graph"],b["block"],b["text"],p) for b in rec["proof_blocks"]):continue
            if not exact(rec["graph"],rec["anchor"],rec["anchor_text"],p):continue
            if not all(re.fullmatch(r"/[A-Za-zɐ-ʯˈˌːˑæðθŋʃʒəɪʊɒ]+/",g["sound"]) and
                       all(exact(rec["graph"],x["block"],x["word"],p) for x in g["examples"]) for g in rec["groups"]):continue
            rows=[local[(p,b["block"])] for b in rec["proof_blocks"]]
            text=[f"- **{g['sound']}**: "+", ".join(x["word"] for x in g["examples"]) for g in rec["groups"]]
            return text,rows
    except (OSError,KeyError,ValueError,TypeError):return None
    return None


def _reviewed_communication(profile,exact,local):
    path=Path(__file__).resolve().parents[2]/"data/reviewed/unit_communication_visual_v1.json"
    if not path.is_file():return None
    try:
        for rec in json.loads(path.read_text(encoding="utf8")).get("records",{}).values():
            if any(rec.get(k)!=profile.get(k) for k in ("grade","volume","unit")) or rec.get("graph")!=profile.get("source_graph"):continue
            if rec.get("review")!="MODEL_VISUAL_PDF_COMMUNICATION_AND_TRANSLATION_NOT_HUMAN_GOLD":continue
            from .coursework_content_enrichment_v1 import _source_pdf_ok
            if rec["graph"].rsplit(":",1)[-1]!=rec["source_sha256"] or not _source_pdf_ok(rec["source_sha256"]):continue
            pg=int(rec["page"]);items=rec["items"]
            letters=lambda t:re.sub(r"[^a-z]","",str(t).casefold())
            if not all(exact(rec["graph"],x["block"],x["source_text"],pg) and letters(x["en"]) in letters(x["source_text"]) and x["vi"] for x in items):continue
            return rec,[local[(pg,x["block"])] for x in items]
    except (OSError,KeyError,ValueError,TypeError):return None
    return None

def render_full_dossier(profile,source_rows,question,*,reader=None):
    from src.rag.kb_adapter import KBDataReader
    reader=reader or KBDataReader()
    grade,vol,u=(int(profile[k]) for k in ("grade","volume","unit"))
    graph=profile["source_graph"];span=profile["pdf_pages"]
    start,stop=int(span["start"]),int(span["exclusive_end"])
    book=reader.registered_source(grade,vol)
    if graph!="urn:alphamini:kb-v3:source:"+book.source_sha256:return None
    physical={int(p["page_number"]):{b["block_id"]:str(b.get("normalized_text") or "").strip() for b in p.get("blocks",[]) if b.get("block_id")} for p in reader._dataset(book)["pages"]}
    local={(int(r["page"]),r["block"]):r for r in source_rows if r.get("graph")==graph and str(r.get("unit_number"))==str(u) and str(r.get("page","")).isdigit()}
    def exact(g,b,t,p):
        return g==graph and start<=int(p)<stop and physical.get(int(p),{}).get(b)==t and _source_text(local.get((int(p),b),{}))==t
    proof={}
    def add(rows):
        for r in rows or []:
            if r.get("graph")==graph and str(r.get("unit_number"))==str(u) and r.get("block") and str(r.get("page","")).isdigit():
                proof[(int(r["page"]),r["block"])]=r
    def citations(rows):
        pp=sorted({int(r["page"]) for r in rows if str(r.get("page","")).isdigit()})
        return "PDF trang "+", ".join(map(str,pp)) if pp else "Chưa đủ chứng cứ trang"
    outline,outline_rows=extract_printed_outline(profile,source_rows,reader=reader)
    pages=_verified_pages(profile,source_rows,reader)
    if not pages:return None
    lines=[f"**Unit {u} – {profile['title']}** (Lớp {grade}, tập {vol})",
           f"Phạm vi: PDF trang {start}–{stop-1}. Nội dung dưới đây chỉ thuộc Unit đã chọn.",
           "### 1. Chủ đề và mục tiêu học tập",f"Chủ đề: {_topic_vi(profile['title'])}."]
    # The original syllabus proves goals; primary textbooks may not print
    # the same explicit outline. Do not invent absent objectives.
    if outline:
        for cat,section in outline.items():
            if section.get("fragments"):
                lines.append(f"- **{_VI.get(cat,cat)}:** "+_section_vi(cat,section["fragments"],title=profile["title"]))
        add(outline_rows);lines.append(f"*Nguồn mục tiêu: {citations(outline_rows)}.*")
    else:
        lines.append("Sách chưa có mục tiêu riêng được xác minh; các mục thực tế ở phần 6.")
    title=[r for r in source_rows if int(r.get("page") or 0)==start and _fold(profile["title"]) in _fold(_source_text(r))]
    add(title[:2])
    comm_review=_reviewed_communication(profile,exact,local)
    lines.append("### 2. Toàn bộ từ vựng trong Wordlist")
    vocab=visible_unit_wordlist(profile,reader=reader,maximum=250)
    if vocab and vocab[1]:
        # Wordlist's primary published anchors may be in the book map or
        # appendix. Ancillary context cells outside this Unit aren't valid
        # standalone citation cards; retain the exact published word anchor.
        from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
        word_anchors={(int(x["source"]["page"]),x["source"]["block"]) for x in fetch_unit_words(profile)}
        vrefs=[r for r in vocab[1] if start<=int(r["page"])<stop or (int(r["page"]),r["block"]) in word_anchors or r.get("kind")!="lesson_example"]
        lines.append(_wordlist_pos(vocab[0],vrefs));add(vrefs);lines.append(f"*Nguồn Wordlist: {citations(vrefs)}.*")
    else:lines.append("Chưa đủ dữ liệu Wordlist có căn cứ; không tự tạo nghĩa hoặc IPA.")
    lines.append("### 3. Ngữ pháp, công thức và ví dụ")
    grammar=render_verified_structured_grammar(profile,pages,"")
    if not grammar:
        grammar=_printed_grammar(profile,outline,pages)
    if grammar and grammar[1]:
        lines.append(grammar[0]);add(grammar[1]);lines.append(f"*Nguồn ngữ pháp: {citations(grammar[1])}.*")
        if comm_review:
            for pair in comm_review[0].get("derived_grammar_example_translations",[]):
                if pair["en"] in grammar[0]:lines.append(f"- **Nghĩa ví dụ tự đặt:** {pair['en']} — {pair['vi']}")
    else:lines.append("Chưa đủ căn cứ giảng giải cấu trúc ngữ pháp của Unit.")
    regs=[r for r in section_index(graph)["regions"] if r.get("unit")==u and r.get("grade")==grade and r.get("volume")==vol and start<=r["start"]<=r["end"]<stop]
    # Explicit physical section memberships, not global text search.
    def region_rows(reg):
        return [local[(int(b["page"]),b["block"])] for b in reg["blocks"] if exact(graph,b["block"],b["text"],b["page"])]
    # Representative complete lines in the actual communication heading.
    lines.append("### 4. Mẫu câu giao tiếp tiêu biểu")
    if comm_review:
        for item in comm_review[0]["items"]:
            lines.append(f"- **{item['en']}** — {item['vi']}")
        add(comm_review[1]);lines.append(f"*Câu tiếng Anh đối chiếu ảnh PDF trang {comm_review[0]['page']}; nghĩa tiếng Việt biên soạn để học, không phải bản dịch in sẵn.*")
    elif grade<=5:
        from .source_primary_pedagogy_v1 import render_primary_pedagogy
        ll,rr,examples=render_primary_pedagogy(profile,_fold(question))
        if examples:
            for sentence,p in examples:lines.append(f"- {sentence} (PDF trang {p})")
            add(rr)
        elif ll:lines.extend(ll);add(rr)
        else:lines.append("Chưa xác minh đủ mẫu câu giao tiếp trọn vẹn.")
    else:
        comm=[x for x in regs if x["kind"]=="communication" or x.get("facet")=="speaking"]
        used=[]
        for reg in comm:
            for r in region_rows(reg):
                s=_source_text(r);m=re.match(r"^[A-Za-z][A-Za-z ]{0,18}:\s*(.+[.!?])$",s)
                if m and len(s)<=155:
                    if (int(r["page"]),r["block"]) not in {(int(x["page"]),x["block"]) for x in used}:
                        used.append(r)
        if used:
            for r in used[:8]:lines.append("- "+_source_text(r)+f" (PDF trang {r['page']})")
            add(used[:8])
            sec=outline.get("everyday english")
            if sec and sec.get("fragments"):
                lines.append("Chức năng giao tiếp: "+_section_vi("everyday english",sec["fragments"],title=profile["title"]));add(sec["source"])
            lines.append("Chỉ ghi các mẫu câu có nguồn; bản dịch từng câu chưa được xác minh nếu không có sẵn.")
        else:lines.append("Chưa nhận diện đủ mẫu giao tiếp trọn vẹn có nguồn.")
    lines.append("### 5. Phát âm")
    ph=outline.get("pronunciation")
    if ph and ph.get("fragments"):
        lines.append(_section_vi("pronunciation",ph["fragments"],title=profile["title"]));add(ph["source"])
    visual=_visual_pronunciation(profile,exact,local)
    if visual:
        lines.extend(visual[0]);add(visual[1]);lines.append(f"*Bảng âm và từ ví dụ đã đối chiếu ảnh gốc: {citations(visual[1])}.*")
    else:
        # Do not treat OCR slashes/track numbers as phoneme evidence.
        phonics=[]
        for reg in regs:
            for r in region_rows(reg):
                text=_source_text(r)
                if re.fullmatch(r"[A-Z][a-z]",text) and grade<=5:phonics.append(r)
        for r in phonics[:4]:lines.append(f"- Chữ cái {r['label']} (PDF trang {r['page']})")
        add(phonics[:4])
        if not phonics:lines.append("Ký hiệu âm hoặc từ minh họa chưa đủ chứng cứ rõ ràng; không đọc phiên âm OCR bị lỗi.")
    from .student_activity_summary_v1 import activity_vi,project_vi
    from .coursework_answer_v1 import TRANSLATIONS
    from .semantic_facets_v3 import fold
    topic=_topic_vi(profile["title"])
    if topic.casefold()==profile["title"].casefold():
        from .unit_topic_translator_v1 import translate_topic_title
        parts=re.split(r"\s+in\s+",profile["title"],maxsplit=1,flags=re.I)
        translated=[translate_topic_title(part) for part in parts]
        if len(parts)==2 and all(x and x.get("text") for x in translated):
            topic=" ở ".join(x["text"].lower() for x in translated)
        else:topic="chủ đề của bài"
    lines.append("### 6. Nội dung từng phần trong Unit")
    raw=[r for r in book_index(graph)["items"] if r.get("unit")==u and start<=int(r["page"])<stop]
    groups=defaultdict(list)
    for reg in regs:groups[(reg["kind"],reg.get("number"),reg["block"])].append(reg)
    labels={"getting_started":"Getting Started","closer1":"A Closer Look 1","closer2":"A Closer Look 2","communication":"Communication","skills1":"Skills 1","skills2":"Skills 2","looking_back":"Looking Back","project":"Project","lesson":"Lesson","language":"Language","skills":"Skills","culture":"Culture/CLIL"}
    for (kind,num,anchor),regions in groups.items():
        head=regions[0];label=labels.get(kind,TITLES.get(kind,kind))+(f" {num}" if num is not None and kind=="lesson" else "")
        from .coursework_presentation_v1 import SECTIONS,page_span
        section_vi=SECTIONS.get(kind,{"communication":"Giao tiếp","culture":"Văn hóa"}.get(kind,"Nội dung bài học"))
        lines.append(f"**{label} – {section_vi}** (PDF trang {page_span(min(x['start'] for x in regions),max(x['end'] for x in regions))})")
        anchor_row=next((r for r in source_rows if r.get("block")==anchor and exact(graph,anchor,_source_text(r),r["page"])),None)
        if anchor_row:add([anchor_row])
        for reg in regions:
            blockrows=region_rows(reg);facet=reg.get("facet")
            if kind=="project":
                project_rows=[]
                for r in sorted(blockrows,key=lambda r:(int(r["page"]),r["block"])):
                    if re.match(r"(?i)^now\s*i\s*can",_source_text(r)):break
                    project_rows.append(r)
                blockrows=project_rows
                recap=project_vi(" ".join(_source_text(r) for r in project_rows),topic)
                if recap:
                    lines.extend("- "+x for x in recap);add(project_rows);continue
            membership={r["block"] for r in blockrows}
            task_labels=[]
            for task in raw:
                if task["block"] not in membership:continue
                ins=task.get("instruction_blocks",[])
                if not ins or not all(b["block"] in membership and exact(graph,b["block"],b["text"],task["page"]) for b in ins):continue
                label=" ".join(b["text"] for b in ins).strip()
                if not re.search(r"[.!?]$",label) or len(label)>250:continue
                if not re.match(r"(?i)^(?:\d+[.)]?\s*)?(?:listen|read|look|write|match|choose|circle|complete|work|talk|ask|find|put|discuss|underline|make|give|present|let)",label):continue
                task_labels.append((label,[local[(task["page"],b["block"])] for b in ins]))
            # Whole, source-verified instructions only; never print half a
            # sentence because OCR separated a continuation into another cell.
            summaries=[]
            for label,rr in task_labels:
                text=activity_vi(label,topic)
                if text and text not in summaries:summaries.append(text)
                if text:add(rr)
            # Prefer the actual verified activities to an English/OCR outline.
            # An unrecognized instruction is never rendered as a guessed translation.
            if summaries:
                if facet:lines.append("- **"+_VI.get(facet,facet)+":** "+" ".join(summaries))
                else:lines.extend("- "+text for text in summaries)
            elif facet:
                desc=outline.get(facet)
                if desc and desc.get("fragments"):
                    summary=_section_vi(facet,desc["fragments"],title=profile["title"])
                    if "“" not in summary:lines.append("- **"+_VI.get(facet,facet)+":** "+summary);add(desc["source"])
                    else:lines.append("- **"+_VI.get(facet,facet)+":** Xem các mục kiến thức và bài tập có nguồn ở trên và dưới.")
                else:lines.append("- **"+_VI.get(facet,facet)+":** Nội dung chi tiết chưa đủ căn cứ để trình bày.")
        if not any(region_rows(r) for r in regions):lines.append("- Chưa đủ trích đoạn xác minh.")
    if not groups:lines.append("Chưa nhận diện được cấu trúc từng phần có nguồn.")
    read=_printed_reading(profile,pages,count=2)
    if read and read[1]:
        lines.extend(["**Đọc hiểu tiêu biểu từ sách:**",read[0]]);add(read[1])
    lines.append("### 7. Bài tập chỉ làm bằng văn bản và đáp án")
    eligible=unique_text_rows([y for r in raw if (y:=text_candidate_row(r)) is not None])
    eligible.sort(key=lambda r:(r["page"],r["block"]))
    show=wants_answers(question)
    displayed=0
    answer_sections=[]
    for row in eligible:
        if not all(exact(graph,b["block"],b["text"],row["page"]) for b in [*row.get("instruction_blocks",[]),*row.get("content_blocks",[])]):continue
        r=enrich_task(row,readback=exact,show_answers=show)
        displayed+=1
        translation=TRANSLATIONS.get(fold(re.sub(r"^\d{1,2}[.)]?\s*","",r["label"]))) or activity_vi(r["label"])
        lines.extend(exercise_block(r,displayed,f"Unit {u} · PDF trang {r['page']}",translation,MISSING,student_format=True))
        context_lines=support_lines(r,False)
        lines.extend(context_lines)
        if show:
            answer_sections.extend(["",f"**Bài {displayed} · PDF trang {r['page']}**",*support_lines(r,True,explain=wants_explanations(question))[len(context_lines):]])
        for b in [*r.get("instruction_blocks",[]),*r.get("content_blocks",[]),*r.get("exercise_reference_blocks",[]),*r.get("exercise_continuation_blocks",[]),*r.get("source_answer_key",{}).get("evidence",[])]:
            p=int(b.get("page",r["page"]));bid=b["block"]
            if exact(graph,bid,b["text"],p):add([local[(p,bid)]])
    if show and answer_sections:lines.extend(["","### Đáp án đối chiếu sau khi làm bài",*answer_sections,""])
    if not displayed:lines.append("Chưa có bài văn bản độc lập đủ chứng cứ trong phạm vi này.")
    return re.sub(r"\n{3,}","\n\n","\n".join(lines)),list(proof.values())

def answer_full_dossier_rag(question,reader,selected_graph=None,*,study_grade=None,study_volume=None,study_unit=None):
    from .entity_linker import link_entities
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    ent=link_entities(question);req=parse_study_intent(question)
    choices=[]
    if req:
        for grade in ent.grades or ([study_grade] if study_grade else range(1,13)):
            for vol in ent.volumes or ([study_volume] if study_volume and not ent.grades else (1,2)):
                try:
                    src=reader.registered_source(int(grade),int(vol))
                    g="urn:alphamini:kb-v3:source:"+src.source_sha256
                    if selected_graph and g!=selected_graph:continue
                    for f in (reader.profiles_root/src.source_sha256).glob("unit-*.json"):
                        p=json.loads(f.read_text(encoding="utf8"))
                        if p["unit"]==req.unit_number and p["source_graph"]==g and int(p["grade"])==int(grade) and int(p["volume"])==int(vol):choices.append((src,p))
                except (OSError,ValueError,KeyError):continue
    intent="GET_UNIT_INFO";answer="Chưa xác định được duy nhất sách và Unit. Em hãy ghi rõ lớp, tập và Unit.";sources=[]
    if len(choices)==1:
        src,p=choices[0];g=p["source_graph"];start=int(p["pdf_pages"]["start"]);stop=int(p["pdf_pages"]["exclusive_end"]);rows=[]
        for page in reader._dataset(src)["pages"]:
            n=int(page["page_number"])
            if not start<=n<stop:continue
            for b in page.get("blocks",[]):
                t=str(b.get("normalized_text") or "").strip()
                if not t or not b.get("block_id"):continue
                rows.append(dict(graph=g,block=b["block_id"],grade=str(src.grade),volume=str(src.volume),unit_number=str(p["unit"]),unit_title=p["title"],page=str(n),kind=b.get("content_type","other"),label=t,source_type="verified_source_block"))
        rendered=render_full_dossier(p,rows,question,reader=reader)
        if rendered:
            answer,proofs=rendered
            for row in proofs:
                sources.append(_citation(src,int(row["page"]),row["block"],_source_text(row),unit=int(p["unit"]),role="pdf_page_text",number=len(sources)+1))
    return KBRagResult(question,"answered" if sources else "insufficient_evidence",intent,answer,sources,[],{},{"route":"full_unit_dossier_exact_source","embedding_executed":False},[],answer,"rag_exact_source",{"validation_status":"source_bound_no_generation"})
