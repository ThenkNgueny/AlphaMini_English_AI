"""Student-facing Markdown for verified coursework rows.

Presentation only: no answer generation, OCR repair, new blanks or new facts.
Keep original row metadata and source text separate from display formatting.
"""
from __future__ import annotations
import re
from .semantic_facets_v3 import fold
from .coursework_spacing_v1 import display_row
from .coursework_learner_notes_v1 import pdf_location,compact_generated_lines,task_requirements
from .coursework_student_format_v2 import dialog_turns,complete_instruction,geometry_matching

FACETS={"vocabulary":"Từ vựng","grammar":"Ngữ pháp","pronunciation":"Phát âm",
        "reading":"Đọc hiểu","listening":"Nghe","speaking":"Nói","writing":"Viết",
        "language":"Kiến thức ngôn ngữ","skills":"Kỹ năng","skills1":"Đọc và nói","skills2":"Nghe và viết"}
SECTIONS={"review":"Ôn tập kiến thức","selfcheck":"Tự kiểm tra","funtime":"Trò chơi và luyện tập",
          "extensionactivities":"Hoạt động mở rộng","looking_back":"Củng cố cuối Unit",
          "project":"Dự án vận dụng","language":"Kiến thức ngôn ngữ","lesson":"Nội dung bài học",
          "skills":"Luyện kỹ năng","skills1":"Luyện đọc và nói","skills2":"Luyện nghe và viết",
          "closer1":"Từ vựng và phát âm","closer2":"Ngữ pháp","getting_started":"Khởi động"}
NUMBER=re.compile(r"^(\d{1,3})[.)]\s*(\S.*)$")
OPTION=re.compile(r"^([A-D])[.)]\s*(\S.*)$")
MATCH_LEFT=re.compile(r"^\d{1,2}[.)]\s*\S")
MATCH_RIGHT=re.compile(r"^[a-zA-Z][.)]\s*\S")
def compact(s):
    return " ".join(str(s).split())
def key(s):
    return re.sub(r"[^a-z0-9]","",fold(str(s)))
def page_span(a,b=None):
    return str(a) if b is None or a==b else f"{a}–{b}"
def source_line(r,start=None,end=None):
    p=r["page"] if start is None else start
    return f"*Nguồn: Global Success lớp {r['grade']}, tập {r['volume']}, trang PDF {page_span(p,end)}.*"
def task_title(r):
    q=key(r.get("label",""))
    # Only broad task categories, never infer answers or exact subject.
    for pattern,label in [
        (r"^\d*puttheverbsinbrackets","Chia động từ"),
        (r"^\d*underlinethemistakes","Sửa lỗi"),
        (r"^\d*(?:sort|order|reorder|arrange)","Sắp xếp"),
        (r"^\d*match","Nối"),(r"^\d*(?:choose|circle|select)","Chọn đáp án"),
        (r"^\d*(?:fill|complete)","Hoàn thành"),
        (r"^\d*listen","Luyện nghe"),(r"^\d*(?:read|lookandread)","Luyện đọc"),
        (r"^\d*(?:write|rewrite)","Luyện viết"),(r"^\d*(?:letstalk|talk|speak|ask|discuss)","Luyện nói"),
        (r"^\d*(?:look|draw|colour|color|trace)","Quan sát và thực hành"),
        (r"^\d*(?:play|letsplay)","Trò chơi")]:
        if re.search(pattern,q):return label
    return "Hoạt động" if r.get("kind")=="activity" else "Thực hành"

# The layout decision uses patterns and source geometry, not book/Unit IDs.
SUPPORT_HEADING=re.compile(r"^(?:useful\s+(?:expressions|language|phrases|words)|suggested\s+ideas|word\s+bank|examples?|hints?|tips?|notes?|remember)(?:\s*:)?$",re.I)
def _table_cell(text):
    return text.replace("|",r"\|")

def _marker_spacing(text):
    return re.sub(r"^(\d{1,3}[.)])(?=\S)",r"\1 ",text)

def _aligned_table(lines,blocks):
    """Only infer a response grid when header and numbered labels align.
    Empty cells mean no OCR text, never an answer or a verified blank."""
    if len(lines)<4 or not blocks:return None
    headers=lines[0].split(" | ")
    if not 2<=len(headers)<=5 or any(not h or len(h)>45 or NUMBER.match(h) or re.search(r"[.!?:]",h) for h in headers):return None
    items=[]
    for line in lines[1:]:
        if not NUMBER.match(line) or " | " in line:break
        items.append(line)
    if len(items)<3 or [int(NUMBER.match(x).group(1)) for x in items]!=list(range(1,len(items)+1)):return None
    def box(text):
        found=[b["bbox"] for b in blocks if compact(b.get("text",""))==text and len(b.get("bbox",[]))==4]
        return found[0] if len(found)==1 else None
    h=[box(x) for x in headers]; b=[box(x) for x in items]
    if any(x is None for x in h+b):return None
    if any(a[2]>z[0] or abs(a[1]-z[1])>max(4,(a[3]-a[1])*.55) for a,z in zip(h,h[1:])):return None
    height=max(1,h[0][3]-h[0][1])
    if any(abs(x[0]-b[0][0])>height*.55 or x[2]>(h[1][0]+h[1][2])/2 for x in b):return None
    if b[0][1]<h[0][3]-height*.3 or any(not 0<z[1]-a[1]<height*2.8 for a,z in zip(b,b[1:])):return None
    if not b[0][0]<=((h[0][0]+h[0][2])/2)<=max(x[2] for x in b):return None
    table=["| "+" | ".join(_table_cell(x) for x in headers)+" |","| "+" | ".join("---" for _ in headers)+" |"]
    for item in items:table.append("| "+_table_cell(_marker_spacing(item))+" | "+" | ".join("" for _ in headers[1:])+" |")
    return table,len(items)+1

def _support_lines(values):
    """Join only obvious wrapped sentence fragments inside a support section."""
    out=[]; current=""; orphan=False
    for value in values:
        if SUPPORT_HEADING.fullmatch(value):
            if current:out.append("- "+current);current=""
            out.extend(["","#### "+value.rstrip(":") ,""]);continue
        if " | " in value:
            if current:out.append("- "+current);current=""
            out.append("- "+value.replace(" | "," · "));continue
        if current and not re.search(r"[.!?:]$",current) and re.match(r"^[a-z(]",value) and not NUMBER.match(value):
            current+=" "+value
        else:
            if current:
                out.append("- "+current)
                if re.search(r"[.!?]$",current) and re.match(r"^[a-z]",value):
                    orphan=True
            current=_marker_spacing(value)
    if current:out.append("- "+current)
    if orphan:out.append("Chưa đủ nội dung đề bài.")
    return out

def body_lines(values,label,missing,blocks=None):
    """Use a two-column layout only for explicit numbered/lettered matching.

    Never join uncertain OCR columns into a sentence. A plain list is the
    fallback. Numbered question continuations are kept within the same item
    only with sequential printed markers and no mixed cells/options.
    """
    lines=[compact(s) for s in values if compact(s)]
    visible=lines[:180]
    if not visible:return []
    dialogue=dialog_turns(visible,label)
    if dialogue:return dialogue
    # Explicit option markers across the same row remain independent.
    expanded=[]
    for line in visible:
        parts=line.split(" | ")
        if len(parts)>1 and all(OPTION.match(p) for p in parts):expanded.extend(parts)
        else:expanded.append(line)
    visible=expanded
    if visible[0].startswith("Word bank:"):
        return ["**Từ cho sẵn:** "+visible[0].split(":",1)[1].strip(),""]+body_lines(visible[1:],label,missing,blocks)
    # Split auxiliary headings before question grouping; do not turn hints
    # into numbered questions or attach them to the final item.
    cut=next((i for i,v in enumerate(visible) if SUPPORT_HEADING.fullmatch(v)),len(visible))
    main=visible[:cut]; extra=visible[cut:]
    table=_aligned_table(main,blocks) if not any(x in missing for x in ("source_readback_gap","layout_unverified")) else None
    if table:
        out,n=table
        if main[n:]:out+=[""]+body_lines(main[n:],label,missing,blocks)
        if extra:out+=_support_lines(extra)
        return out+(["","*Còn nội dung trong trang PDF gốc.*"] if len(lines)>180 else [])
    if extra:
        return body_lines(main,label,missing,blocks)+_support_lines(extra)+(["","*Còn nội dung trong trang PDF gốc.*"] if len(lines)>180 else [])
    split=[s.split(" | ") for s in visible]
    if ("match" in key(label) and len(split)>=2 and
        all(len(x)==2 and MATCH_LEFT.match(x[0]) and MATCH_RIGHT.match(x[1]) for x in split)
        and all("|" not in y for x in split for y in x)):
        left=[x[0] for x in split];right=[x[1] for x in split]
        # Separate lists prevent the visual rows being mistaken for solutions.
        if len({NUMBER.match(x).group(1) for x in left if NUMBER.match(x)})==len(left) and len({x[0].lower() for x in right})==len(right):
            out=["**Cột A**",""]+["- "+s for s in left]+["","**Cột B**",""]+["- "+s for s in right]
            return out+(["","*Còn nội dung trong trang PDF gốc.*"] if len(lines)>180 else [])
    matched=geometry_matching(blocks,label)
    if matched:return compact_generated_lines(matched)
    # Recognise explicitly numbered consecutive items. Keep the printed
    # numbering. Do not treat dialogue speaker A/B as options.
    marks=[(i,NUMBER.match(s)) for i,s in enumerate(visible) if NUMBER.match(s)]
    safe=not any(" | " in s for s in visible) and "source_readback_gap" not in missing
    if safe and marks and marks[0][0]>0 and re.search(r"from\s*the\s*box|fromthebox",label,re.I):
        n=marks[0][0];prefix=visible[:n]
        if n<=12 and all(len(x)<=70 and not re.search(r"[.!?]$",x) for x in prefix):
            return ["**Từ cho sẵn:** "+", ".join(prefix),""]+body_lines(visible[n:],label,missing,blocks)
    if safe and len(marks)>=2 and marks[0][0]==0 and all(int(b.group(1))==int(a.group(1))+1 for (_,a),(_,b) in zip(marks,marks[1:])):
        out=[]
        for j,(i,m) in enumerate(marks):
            end=marks[j+1][0] if j+1<len(marks) else len(visible)
            out+=["",f"**Câu {m.group(1)}.** {m.group(2)}"]
            tail=visible[i+1:end]
            if tail and all(OPTION.match(s) for s in tail):
                out+=[""]+["- "+s for s in tail]
            elif tail:
                # For a clearly numbered, exclusive question, join a printed
                # wrapped line if it continues the sentence. Do not merge
                # independently labelled options or ambiguous columns.
                for part in tail:
                    if out[-1] and not re.search(r"[.!?]$",out[-1]) and re.match(r"^[a-z]",part) and not OPTION.match(part):
                        out[-1]+=" "+part
                    else:
                        out.append(part)
        return out+(["","*Còn nội dung trong trang PDF gốc.*"] if len(lines)>180 else [])
    if not marks and not any(" | " in x for x in visible) and re.search(r"read\s*(?:the\s*)?(?:text|passage)|write\s*(?:a\s*)?paragraph",label,re.I):
        return [" ".join(visible)]
    out=["- "+_marker_spacing(s).replace(" | "," · ") for s in visible]
    if len(lines)>180:out+=["","*Còn nội dung trong trang PDF gốc.*"]
    return out

def exercise_block(r,index,scope,translation,missing_labels,*,student_format=False):
    r=display_row(r)
    label,values,recovered=complete_instruction(r,r.get("content_lines") or [])
    if recovered:r=dict(r,label=label,missing=[m for m in r.get("missing",[]) if m!="ocr_instruction"])
    from .student_activity_summary_v1 import activity_vi
    translation=activity_vi(label) or translation
    # The PDF location is visible immediately at the exercise heading.
    # Use physical source blocks for any known continuation across pages.
    lines=["",f"### Bài {index} – {task_title(r)} ({pdf_location(r)})"]
    clean_scope=re.sub(r"\s*·\s*PDF trang\s*[\d,– -]+$","",scope).strip()
    if clean_scope and not (student_format and re.fullmatch(r"Unit\s+\d+",clean_scope)):
        lines.append(f"*{clean_scope}*")
    lines.append("")
    if r.get("number") is not None:lines.append(f"**Số bài trong sách:** {r['number']}")
    if translation:
        lines.append("**Yêu cầu:** "+translation.rstrip(".")+".")
        lines.append("**Đề tiếng Anh:** "+r["label"])
    else:
        lines.append("**Yêu cầu:** "+r["label"])
        if translation:lines.append("**Nghĩa:** "+translation.rstrip(".")+".")
    if values:
        dialogue=dialog_turns(values,r["label"])
        heading="**Hội thoại**" if dialogue else "**Câu hỏi / nội dung cần làm**" if student_format else "**Nội dung bài tập**"
        lines+=["",heading,""]+(dialogue if dialogue else body_lines(values,r["label"],r.get("missing",[]),r.get("content_blocks",[])))
    lines=compact_generated_lines(lines,has_audio=bool(r.get("audio_links")))
    for status in task_requirements(r):
        if status not in lines:lines.append(status)
    return lines

def overview_blocks(rows,*,section_name,source_kind):
    """Group sibling regions into one review/lesson header and facet sections."""
    groups={}
    for r in rows:
        k=(r["graph"],r["unit"],r["curriculum_section"],r["section_number"])
        groups.setdefault(k,[]).append(r)
    lines=[]
    for group in groups.values():
        a=group[0];kind=a["curriculum_section"]
        title=section_name(dict(kind=kind,number=a["section_number"],facet=None))
        title+=" – "+SECTIONS[kind] if kind in SECTIONS else ""
        scope=f"Lớp {a['grade']} · Tập {a['volume']}"+(f" · Unit {a['unit']}" if a["unit"] is not None else "")
        lines+=["",f"### {title}",f"*{scope}*",""]
        children=any(r.get("curriculum_facet") for r in group)
        shown=0
        for raw in group:
            r=display_row(raw)
            facet=r.get("curriculum_facet")
            blocks=r.get("content_blocks",[])
            activities=r.get("activities",[])
            task_keys={key(x) for x in activities}
            instruction_ids={b["block"] for b in r.get("activity_blocks",[]) if "block" in b}
            snippets=[b["text"] for b in blocks if b.get("block") not in instruction_ids and key(b["text"]) not in task_keys and key(b["text"])!=key(r["label"])]
            if children and not facet and not snippets and not activities:continue
            shown+=1
            if facet:lines+=["",f"#### {FACETS.get(facet,facet)} ({section_name(dict(kind=facet,number=None,facet=None))})"]
            elif children:lines+=["","#### Nội dung chung"]
            if activities:
                lines+=["","**Nội dung luyện tập**",""]+["- "+t for t in activities]
            if snippets:
                lines+=["","**Trích đoạn từ sách**",""]+["- "+s for s in snippets]
            if not snippets and not activities:lines.append("Chưa có nội dung ngoài tiêu đề được xác minh.")
            notes=r.get("presentation_notes") or []
            if notes:lines+=["","**Lưu ý:** "+"; ".join(dict.fromkeys(notes))+"."]
        if not shown:lines.append("Chưa có nội dung ngoài tiêu đề được xác minh.")
        lines+=["",source_line(a,min(r["page"] for r in group),max(r["end_page"] for r in group))]
    lines+=["",f"*Trích đoạn OCR đã đối chiếu {source_kind}; chưa kiểm định trực quan từng trang.*"]
    return lines
