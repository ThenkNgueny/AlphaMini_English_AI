"""Source-grounded, layout-aware exercise renderer for physical PDF pages.

Task identity is the printed instruction position, NOT the order of isolated
OCR SourceBlocks or a guessed answer key. Works with matching, multiple choice,
gap fill, writing, sorting, true/false and open activities. All rendered source
tokens originate in the registered physical Dataset, with independent RDF
readback when used on the KB path.

Never infer A=1 from a physical table row. Independent columns are choices.
When text/image/audio is absent or OCR is torn, say so; do not make up text.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import json
import re

from src.data_source import source_dataset_path
from .coursework_index_v1 import Cell, cells

_GRAPH=re.compile(r"^urn:alphamini:kb-v3:source:([0-9a-f]{64})$")
_ITEM=re.compile(r"^\s*(\d{1,2})[.)]\s*(.*)$")
_LETTER=re.compile(r"^\s*([a-e])[.)]\s*(.*)$")
_CHOICE=re.compile(r"^\s*([A-D])[.)]\s*(.*)$")
_HEADING=re.compile(r"^(?:vocabulary|grammar|language|pronunciation|reading|"
                    r"writing|speaking|listening|looking\s*back|project|"
                    r"remember!?|skills\s*[12]?)$",re.I)
_LEAD=re.compile(r"(?i)^(?:\d{1,2}[.)]?\s*)?"
                 r"(?:match|choose|select|circle|fill|complete|write|rewrite|"
                 r"give|read|listen|look|sort|order|reorder|arrange|put|"
                 r"correct|change|find|underline|tick|check|draw|label|number|"
                 r"work|discuss|talk|ask|answer|make|use|compare|join|"
                 r"decide|think|play|sing|chant|identify)")
_DIGIT_CHAR=re.compile(r"^\s*\d{1,2}[.)]")
_FOOTER=re.compile(r"(?i)^(?:\d+\s*(?:ti[eêế]ng\s*anh|english)|"
                   r"(?:ti[eêế]ng\s*anh|english)\s*\d+|unit\s*\d+\b)")
_STOP_CONTEXT=re.compile(r"(?i)^(?:examples?:|word\s*bank|helpful\s*words|"
                         r"useful\s*(?:expressions|language)|tip[s]?:|"
                         r"remember!?|grammar|vocabulary|looking\s*back)$")
_GENERIC_WORDS={
    "match":"Nối hai danh sách theo yêu cầu trong sách",
    "choose":"Chọn phương án đúng cho từng câu",
    "select":"Chọn phương án đúng cho từng câu",
    "circle":"Khoanh tròn phương án theo yêu cầu",
    "fill":"Điền từ/cụm từ vào chỗ trống",
    "complete":"Hoàn thành câu hoặc đoạn văn",
    "write":"Viết nội dung theo yêu cầu",
    "rewrite":"Viết lại câu theo yêu cầu",
    "give":"Cho ví dụ theo yêu cầu",
    "read":"Đọc và làm các yêu cầu đi kèm",
    "listen":"Nghe và thực hiện yêu cầu (cần bản ghi âm)",
    "look":"Quan sát và thực hiện yêu cầu (cần hình minh họa nếu có)",
    "sort":"Phân loại các mục theo yêu cầu",
    "order":"Sắp xếp theo thứ tự phù hợp",
    "reorder":"Sắp xếp lại các thành phần",
    "arrange":"Sắp xếp theo yêu cầu",
    "put":"Đặt nội dung vào vị trí thích hợp",
    "correct":"Sửa lỗi trong các câu",
    "change":"Biến đổi câu theo yêu cầu",
    "find":"Tìm nội dung được hỏi",
    "underline":"Gạch chân nội dung theo yêu cầu",
    "tick":"Đánh dấu vào phương án phù hợp",
    "check":"Kiểm tra và đánh dấu",
    "draw":"Vẽ theo yêu cầu",
    "label":"Điền nhãn vào hình/bảng",
    "number":"Đánh số theo yêu cầu",
    "work":"Thực hành theo cặp/nhóm",
    "discuss":"Thảo luận theo yêu cầu",
    "talk":"Thảo luận theo yêu cầu",
    "ask":"Hỏi và trả lời",
    "answer":"Trả lời câu hỏi",
    "make":"Tạo nội dung theo yêu cầu",
    "use":"Sử dụng tư liệu cho bài tập",
    "compare":"So sánh theo yêu cầu",
    "join":"Nối hai vế theo yêu cầu",
    "decide":"Lựa chọn theo yêu cầu",
    "think":"Suy nghĩ và trả lời",
    "play":"Thực hiện trò chơi học tập",
    "sing":"Hát theo bài học (cần âm thanh nếu có)",
    "chant":"Đọc theo nhịp (cần âm thanh nếu có)",
    "identify":"Nhận diện nội dung theo yêu cầu",
}


@lru_cache(maxsize=20)
def _source_pages(path:str, mtime:int, sha:str):
    data=json.loads(Path(path).read_text("utf8"))
    if data.get("source_sha256")!=sha:
        raise ValueError("Registered PDF Dataset source SHA mismatch")
    return {int(p["page_number"]):p for p in data.get("pages",[])}


def _source_page(graph:str,number:int):
    m=_GRAPH.fullmatch(str(graph))
    if not m:
        return None
    path=source_dataset_path(m.group(1))
    if not path.is_file():
        return None
    return _source_pages(str(path),path.stat().st_mtime_ns,m.group(1)).get(number)


def _action(text:str):
    """Recognize task-leading action even when adjacent OCR words join."""
    raw=str(text or "").strip()
    heading_action=re.match(
        r"(?i)^let['’]?s\s+(write|read|talk|sing|play|chant|draw|make)\b",
        raw
    )
    if heading_action:
        return heading_action.group(1).lower()
    if not raw or not (raw[0].isupper() or raw[0].isdigit()):
        # Fragments inside a printed exercise ("drawing pictures",
        # "correct words", "number of people") are not new instructions.
        return None
    compact=re.sub(r"[\s:]+","",raw).lower()
    compact=re.sub(r"^\d{1,2}[.)]","",compact)
    m=_LEAD.match(compact)
    if not m:
        return None
    verb=m.group(0).lower()
    rest=compact[len(verb):]
    # The verb must be imperative, not the start of a noun/gerund:
    # "Drawing", "Reading", "Matching", "Chooseable" are not headings.
    if rest.startswith(("ing","ed","able","ment")):
        return None
    # Too-short heading or a verb inside a fragment is not an exercise.
    short_composite=(verb in ("read","look","listen","write","ask",
                              "talk","work","check","use")
                     and rest.startswith(("and","the","this","your","a")))
    minimum=11 if short_composite or verb in (
        "ask","tick","talk","draw","play","sing","chant") else 14
    if len(compact)<minimum:
        return None
    if verb=="give" and not re.search(r"(?i)(?:example|opinion|reason)",compact):
        return None
    if (verb in ("read","listen","look","use","make","work")
            and len(compact)<20 and not short_composite):
        return None
    if verb=="read" and rest.startswith("andmatch"):
        return "match"
    if verb=="read" and rest.startswith("andcomplete"):
        return "complete"
    return verb


def _lane(c:Cell,mid:float):
    return 0 if c.x<mid else 1


def _joined(cs):
    # Preserve source characters; add ONLY separation where physical blocks
    # are distinct. Never alter a word or invent a missing answer.
    return " ".join(c.text.strip() for c in cs if c.text.strip()).strip()


def _visible_lines(cs):
    """Group vertically aligned OCR fragments then sort each line by x."""
    rows=[]
    for c in sorted(cs,key=lambda z:(z.y,z.x)):
        if rows and abs(rows[-1][0].y-c.y)<=11:
            rows[-1].append(c)
        else:
            rows.append([c])
    return [sorted(row,key=lambda c:c.x) for row in rows]


def _task_title(action):
    return {
        "match":"Nối","join":"Nối",
        "choose":"Chọn đáp án","select":"Chọn đáp án",
        "circle":"Khoanh đáp án","fill":"Điền từ",
        "complete":"Hoàn thành","rewrite":"Viết lại câu",
        "write":"Viết","give":"Cho ví dụ",
        "read":"Đọc hiểu","listen":"Luyện nghe",
        "look":"Quan sát","sort":"Phân loại","order":"Sắp xếp",
        "reorder":"Sắp xếp","arrange":"Sắp xếp",
        "correct":"Sửa lỗi","change":"Biến đổi câu",
        "tick":"Đánh dấu",
        "underline":"Gạch chân","ask":"Hỏi đáp",
        "discuss":"Thảo luận","answer":"Trả lời",
    }.get(action,"Thực hành")


def _marked_items(cs,letter=False):
    """Independently combine wrapped cells within one physical table column."""
    pattern=_LETTER if letter else _ITEM
    groups=[];cur=None
    for c in sorted(cs,key=lambda z:(z.y,z.x)):
        t=c.text.strip()
        if re.fullmatch(r"\d{1,2}",t):
            # A standalone exercise number at the next printed heading
            # is NOT part of the final matching item.
            continue
        m=pattern.match(t)
        if m:
            if cur is not None:
                groups.append(cur)
            cur=[m.group(1),[c]]
        elif cur is not None:
            prev=cur[1][-1]
            # Some OCR drops a printed letter marker altogether. Preserve
            # that option as UNCERTAIN rather than silently append it
            # to d. or silently invent the letter e.
            if (letter and t[:1].isupper()
                    and cur[1][-1].text.rstrip().endswith((".", "!", "?"))
                    and c.y-prev.y >= max(30,1.15*(prev.bottom-prev.y))
                    and abs(c.x-cur[1][0].x)<42):
                groups.append(cur)
                cur=["?",[c]]
            else:
                cur[1].append(c)
    if cur is not None:
        groups.append(cur)
    out=[]
    for key,blocks in groups:
        first=blocks[0].text.strip()
        m=pattern.match(first)
        remainder=m.group(2) if m else first
        val=" ".join([remainder,*[b.text.strip() for b in blocks[1:]]]).strip()
        if val:
            out.append((key,val,blocks))
    return out


def _matching(body:list[Cell],action:str):
    if action not in ("match","join") or len(body)<5:
        return None
    numbers=[c for c in body if _ITEM.match(c.text)]
    letters=[c for c in body if _LETTER.match(c.text)]
    if len(numbers)<2 or len(letters)<2:
        return None
    n_x=[c.x for c in numbers]
    l_x=[c.x for c in letters]
    if min(l_x)-max(n_x)<80:
        return None
    mid=(max(n_x)+min(l_x))/2
    left=[c for c in body if c.x<mid]
    right=[c for c in body if c.x>=mid]
    a=_marked_items(left)
    b=_marked_items(right,letter=True)
    if len(a)<2 or len(b)<2:
        return None
    # Source-independent lists; their same-row placement NEVER means
    # correspondence. Duplicated printed markers are uncertain.
    if len({key for key,_,_ in a})!=len(a):
        return None
    if len({key for key,_,_ in b})!=len(b):
        return None
    lines=["**Cột A — Các mục cần nối**",""]
    lines.extend(f"- {num}. {content}" for num,content,_ in a)
    lines.extend(["","**Cột B — Các lựa chọn**",""])
    lines.extend(("- [Không rõ ký hiệu OCR] "+content)
                 if letter=="?" else f"- {letter}. {content}"
                 for letter,content,_ in b)
    lines.extend(["","*Hai cột là danh sách độc lập; vị trí cùng hàng không phải đáp án.*"])
    return lines


def _choices(body:list[Cell], action:str):
    if action not in ("choose","select","circle","tick"):
        return None
    # Each numbered prompt begins a new question; uppercase A/B/C/D are
    # its options. Preserve the printed order within every PDF reading lane.
    blocks=[c for row in _visible_lines(body) for c in row]
    has_questions=sum(1 for c in blocks if _ITEM.match(c.text))
    has_opts=sum(1 for c in blocks if _CHOICE.match(c.text))
    if has_questions<1 or has_opts<2:
        return None
    # Only a conspicuous horizontal gap WITHIN a single printed question
    # line denotes a possible OCR-missed blank. It is a display placeholder,
    # NEVER a textbook word or a proposed answer. The gap threshold scales
    # to the printed glyph height and excludes A/B/C choice columns.
    inferred_gaps={}
    for physical_row in _visible_lines(body):
        if len(physical_row)<2 or not _ITEM.match(physical_row[0].text):
            continue
        for prior,later in zip(physical_row,physical_row[1:]):
            gap=later.x-prior.right
            lineheight=max(1.,prior.bottom-prior.y,later.bottom-later.y)
            if (gap>=max(55.,lineheight*1.7)
                    and not _CHOICE.match(later.text)
                    and not _ITEM.match(later.text)
                    and not _LETTER.match(later.text)):
                inferred_gaps[later.id]="____ "
    questions=[];question=None;opt=None
    for c in blocks:
        text=inferred_gaps.get(c.id,"")+c.text.strip()
        number=_ITEM.match(text)
        choice=_CHOICE.match(text)
        if number:
            if question:
                questions.append(question)
            question=dict(number=number.group(1),words=[number.group(2)],options=[])
            opt=None
        elif choice and question is not None:
            opt=dict(label=choice.group(1),words=[choice.group(2)])
            question["options"].append(opt)
        elif question:
            if opt:
                opt["words"].append(text)
            else:
                question["words"].append(text)
    if question:
        questions.append(question)
    if not questions:
        return None
    if len({q["number"] for q in questions})!=len(questions):
        return None
    # A task may flow from the bottom of the left page column to the
    # TOP of the right column. Printed question numbers (not PDF y)
    # establish the order, only when unique and consecutive.
    seq=sorted(int(q["number"]) for q in questions)
    if seq==list(range(seq[0],seq[-1]+1)):
        questions.sort(key=lambda q:int(q["number"]))
    lines=[]
    for q in questions:
        prompt=' '.join(q["words"]).strip()
        # Fix punctuation adjacency in a DISPLAY string only; never write
        # these changes back into a dataset or SourceBlock.
        prompt=re.sub(r"____\s+\.",r"____.",prompt)
        prompt=re.sub(r"\.(?=[A-Z])",r". ",prompt)
        lines+=["",f"**Câu {q['number']}.** "+prompt]
        for option in q["options"]:
            lines.append(f"- **{option['label']}.** "+' '.join(option["words"]).strip())
        if len(q["options"])<2:
            lines.append("*Chưa nhận diện đủ lựa chọn của câu này từ OCR.*")
    if inferred_gaps:
        lines+=["","*Dấu ____ là vị trí trống nhận diện theo khoảng cách "
                "giữa các khối chữ trên PDF; không phải đáp án.*"]
    return lines


def _listening_choices(body:list[Cell],action:str):
    """Render a/b/c audio options without pretending to hear the audio."""
    if action!="listen":
        return None
    numbered=re.compile(r"^\s*(\d{1,2})[.)]\s*([a-d])[.)]\s*(.*)$",re.I)
    letters=re.compile(r"^\s*([a-d])[.)]\s*(.+)$",re.I)
    blocks=[b for line in _visible_lines(body) for b in line]
    items=[];cur=None
    for b in blocks:
        val=b.text.strip()
        q=numbered.match(val)
        m=letters.match(val)
        if q:
            if cur is not None:
                items.append(cur)
            cur=dict(number=q.group(1),options=[(q.group(2),q.group(3))])
        elif m and cur is not None:
            cur["options"].append((m.group(1),m.group(2)))
    if cur:
        items.append(cur)
    if len(items)<2 or len({x["number"] for x in items})!=len(items):
        return None
    if any(len(x["options"])<2 for x in items):
        return None
    items.sort(key=lambda x:int(x["number"]))
    lines=["**Các phương án nghe và chọn**",""]
    for item in items:
        lines.append(f"**Câu {item['number']}.**")
        for letter,phrase in item["options"]:
            lines.append(f"- {letter.lower()}. {phrase}")
        lines.append("")
    lines.append("*Cần bản ghi âm để xác định phương án đúng; "
                 "không suy đáp án từ văn bản OCR.*")
    return lines


def _speaking_questions(body:list[Cell],action:str):
    """Extract printed questions while suppressing OCR image noise."""
    if action not in ("ask","talk","discuss","answer"):
        return None
    qs=[]
    for b in body:
        val=b.text.strip()
        if (val.endswith("?") and 10<=len(val)<190
                and not re.search(r"^\s*(?:[a-d][.)]|\d+[.)]\s*[a-d][.)])",val,re.I)):
            qs.append(val)
    if len(qs)<2:
        return None
    # Physical review activities often print questions 1/2, 3/4
    # side by side. OCR reading order is unreliable; group by row
    # and show left before right without inventing speaker order.
    scored=[b for b in body if b.text.strip() in set(qs)]
    rows=[]
    for b in sorted(scored,key=lambda c:(c.y,c.x)):
        if rows and abs(rows[-1][0].y-b.y)<50:
            rows[-1].append(b)
        else:
            rows.append([b])
    ordered=[b.text.strip() for row in rows
             for b in sorted(row,key=lambda c:c.x)]
    return ["**Các câu hỏi cần thực hành**",""]+[
        "- "+q for q in dict.fromkeys(ordered)
    ]+["", "*Nếu bài có tranh hoặc biểu tượng, cần đối chiếu hình PDF "
        "để trả lời đúng ngữ cảnh.*"]


def _numbered(body):
    items=_marked_items(body)
    if len(items)>=2 and len({n for n,_,_ in items})==len(items):
        return [f"- **Câu {n}.** {val}" for n,val,_ in items]
    return None


def _examples(body:list[Cell],action:str):
    if action!="give":
        return None
    labels=[];samples=[]
    for c in body:
        value=c.text.strip()
        if re.match(r"(?i)^examples?\s*:",value):
            samples.append(value)
        elif len(value)<=52 and not _ITEM.match(value) and not _CHOICE.match(value):
            labels.append(value)
    if len(labels)<2:
        return None
    out=["**Các mục cần lấy ví dụ**",""]
    out.extend("- "+value for value in labels)
    if samples:
        out+=["","**Ví dụ in trong sách:** "+" ".join(samples)]
    return out


def _reading_form(body:list[Cell],action:str):
    if action!="complete":
        return None
    ordered=sorted(body,key=lambda b:(b.y,b.x))
    prompts=[b for b in ordered
             if re.search(r"\(\d{1,2}\)",b.text)
             and re.search(r"[A-Za-z][^:]{0,40}:\s*\(\d{1,2}\)",b.text)]
    if len(prompts)<2:
        return None
    first_y=min(b.y for b in prompts)
    prose=[b.text.strip() for b in ordered
           if b.y<first_y-8 and len(b.text.strip())>34
           and not re.match(r"(?i)^(?:\w+\s*){0,3}:$",b.text)]
    fields=[b.text.strip() for b in ordered
            if b.y>=first_y-8 and ":" in b.text
            and len(b.text.strip())<=75]
    if len(prose)<2 or len(fields)<2:
        return None
    return (["**Đoạn văn dùng để làm bài**","",
             "> "+" ".join(prose),
             "","**Các thông tin cần hoàn thành**",""]
            +["- "+f for f in fields]
            +["","*Vị trí (1), (2)... là ô cần điền trong sách; "
              "không tự suy đáp án.*"])


def _plain(body):
    rows=_visible_lines(body)
    lines=[]
    for line in rows[:24]:
        text=_joined(line)
        if text:
            lines.append("- "+text)
    if len(rows)>24:
        lines.append("*Còn nội dung chưa trình bày đủ; xem trang PDF gốc.*")
    return lines


def _instruction(anchor:Cell, lane_cells:list[Cell], next_anchor:Cell|None):
    followers=sorted(
        (c for c in lane_cells
         if c.id!=anchor.id and c.y>anchor.y and c.y<anchor.y+150
         and abs(c.x-anchor.x)<65 and
         (next_anchor is None or c.y<next_anchor.y)),
        key=lambda z:(z.y,z.x),
    )
    chosen=[anchor]
    for c in followers:
        if len(chosen)>=4 or _ITEM.match(c.text) or _CHOICE.match(c.text):
            break
        if _action(c.text) or _HEADING.fullmatch(c.text.strip()):
            # "Let's write. Write about..." is one activity with a
            # heading + a detailed continuation, not two new exercises.
            if not (re.match(r"(?i)^let['’]?s\s+",anchor.text)
                    and _action(c.text)==_action(anchor.text)):
                break
        last=chosen[-1]
        if c.y-last.y>53 or last.text.strip().endswith((".","!","?")):
            break
        chosen.append(c)
    return chosen


def reconstruct_page(page:dict, *, graph:str, grade:int, volume:int,
                     unit:int|None=None, section="looking_back",
                     source_check=None):
    """Return ordered, independently source-checked task records.

    Generic 1/2-column page reading order: a left-column task may continue
    in the right column until the first right-column task begins. Source
    labels and all content are immutable; only presentation can reorder
    their physical fragments into the correct printed columns.
    """
    if page is None:
        return []
    original={
        b["block_id"]:str(b.get("normalized_text") or "").strip()
        for b in page.get("blocks",[]) if b.get("block_id")
    }
    pg=int(page["page_number"])
    cs=cells(page)
    if not cs:
        return []
    height=max(c.bottom for c in cs)
    cs=[c for c in cs if c.y<height*.965 and not _FOOTER.match(c.text)]
    origin_x=min(c.x for c in cs)
    span_x=max(c.right for c in cs)-origin_x
    # Avoid independent surrounding page content being mistaken for the
    # requested section. These section headers are source positions.
    normalized=lambda s: re.sub(r"[^a-z]","",s.lower())
    heading={
        "looking_back":"lookingback",
        "review":"review","selfcheck":"selfcheck",
        "funtime":"funtime","extensionactivities":"extensionactivities",
    }.get(section,normalized(section))
    top_heading=[c for c in cs if normalized(c.text)==heading]
    if top_heading:
        heading_y=min(c.y for c in top_heading)
        cs=[c for c in cs if c.y>=heading_y-3]
    # Use a true two-column layout only if there are sustained blocks in
    # the left and right lanes. This is geometry detection, not grade checks.
    preliminary=origin_x+span_x*.50
    nleft=sum(c.x<preliminary for c in cs)
    nright=sum(c.x>=preliminary for c in cs)
    # Horizontal option tables (A/B/C) can occupy both halves of a page
    # without two independent exercise columns. Demand an actual task
    # heading in the right half before enabling left-then-right reading.
    right_task=any(
        c.x>=preliminary and c.x-preliminary<span_x*.24
        and _action(c.text) is not None for c in cs
    )
    two=nleft>=6 and nright>=6 and right_task
    mid=preliminary if two else origin_x+span_x+1
    anchors=[]
    for c in cs:
        action=_action(c.text)
        if not action or _HEADING.fullmatch(c.text.strip()):
            continue
        # A task-level imperative must start near the beginning of its
        # page column; the right sides of tables are body, not new tasks.
        if two:
            local=c.x-origin_x if c.x<mid else c.x-mid
            if local>span_x*.21:
                continue
        elif c.x-origin_x>span_x*.30:
            continue
        if _DIGIT_CHAR.match(c.text) and not re.match(
            r"^\s*\d{1,2}[.)]\s*(?:match|choose|write|fill|read|listen|"
            r"complete|give|draw|circle|rewrite)\b",c.text,re.I
        ):
            continue
        anchors.append((c,action))
    anchors.sort(key=lambda item:(_lane(item[0],mid),item[0].y,item[0].x))
    filtered=[]
    for c,action in anchors:
        if (filtered and _lane(c,mid)==_lane(filtered[-1][0],mid)
                and action==filtered[-1][1]
                and re.match(r"(?i)^let['’]?s\s+",filtered[-1][0].text)
                and 0<c.y-filtered[-1][0].y<105
                and abs(c.x-filtered[-1][0].x)<70):
            continue
        filtered.append((c,action))
    anchors=filtered
    # Correct only strong duplicated anchor identification (same id).
    seen=set()
    anchors=[(c,action) for c,action in anchors
             if not (c.id in seen or seen.add(c.id))]
    if not anchors:
        return []
    per_lane=defaultdict(list)
    for c,a in anchors:
        per_lane[_lane(c,mid)].append(c)
    ordered_cs=sorted(cs,key=lambda c:(_lane(c,mid),c.y,c.x))
    # Keep task identity in geometric order, not fragile OCR block order.
    indices={}
    instructions={}
    for c,action in anchors:
        lane=_lane(c,mid)
        sibs=per_lane[lane]
        position=sibs.index(c)
        nxt=sibs[position+1] if position+1<len(sibs) else None
        ins=_instruction(c,[x for x in cs if _lane(x,mid)==lane],nxt)
        instructions[c.id]=ins
        indices[c.id]=min(ordered_cs.index(x) for x in ins)
    tasks=[]
    all_ins={b.id for values in instructions.values() for b in values}
    for index,(c,action) in enumerate(anchors):
        start=indices[c.id]
        end=indices[anchors[index+1][0].id] if index+1<len(anchors) else len(ordered_cs)
        body=[x for x in ordered_cs[start:end]
              if x.id not in all_ins and not _HEADING.fullmatch(x.text.strip())
              and x.id!=c.id]
        # Some OCR exercise body blocks precede the last instruction line
        # by 2-5 px; keep them only when not from the previous task.
        # Prevent false task splitting due to nearby repeated instructions.
        inst=instructions[c.id]
        verified=inst+body
        if source_check is not None and not all(
            source_check(graph,b.id,b.text,pg) for b in verified
        ):
            continue
        if any(original.get(b.id)!=b.text for b in verified):
            continue
        if not body and action not in ("give","write","talk","discuss","draw"):
            continue
        structured=_matching(body,action)
        display_kind="matching" if structured else None
        if structured is None:
            structured=_choices(body,action)
            if structured:display_kind="choice"
        if structured is None:
            structured=_listening_choices(body,action)
            if structured:display_kind="audio_choice"
        if structured is None:
            structured=_speaking_questions(body,action)
            if structured:display_kind="speaking_questions"
        if structured is None:
            structured=_examples(body,action)
            if structured:display_kind="examples"
        if structured is None:
            structured=_reading_form(body,action)
            if structured:display_kind="reading_form"
        if structured is None:
            structured=_numbered(body)
            if structured:display_kind="numbered"
        if structured is None:
            structured=_plain(body)
            display_kind="plain"
        if not structured:
            structured=["*Bố cục OCR chưa đủ để dựng bài tập này; xem PDF gốc.*"]
        task_text=_joined(inst)
        if "columns" in task_text.lower() or "column" in task_text.lower() or (
            "column" in re.sub(r"\s+","",task_text.lower())
        ):
            task_vi="Nối các mục của cột A với mô tả/đáp án thích hợp ở cột B."
        else:
            task_vi=_GENERIC_WORDS.get(action,"Thực hiện yêu cầu trong sách")
        if action=="give" and re.search(r"(?i)(?:example|vi\s*du)",task_text):
            task_vi="Nêu ví dụ theo các mục được liệt kê trong sách."
        missing=[]
        if action in ("listen","chant","sing"):
            missing.append("Cần âm thanh gốc để hoàn thành bài nghe.")
        if re.search(r"(?i)\b(?:pictures?|images?|photos?|diagrams?)\b",
                     task_text) and "Cần hình" not in " ".join(missing):
            missing.append("Có thể cần hình gốc để làm bài.")
        if display_kind=="plain" and len(body)>20:
            missing.append("Một số dòng OCR chưa xác định được vai trò trong bố cục.")
        row=dict(graph=graph,grade=grade,volume=volume,unit=unit,
                 section=section,kind="exercise",page=pg,number=len(tasks)+1,
                 action=action,layout_kind=display_kind,label=task_text,
                 instructions=[dict(block=b.id,text=b.text) for b in inst],
                 instruction_blocks=[dict(block=b.id,text=b.text) for b in inst],
                 content_blocks=[
                     dict(block=b.id,text=b.text,bbox=[b.x,b.y,b.right,b.bottom])
                     for b in body
                 ],
                 content_lines=[b.text for b in body],
                 structured_lines=structured,
                 task_vi=task_vi,
                 missing_notes=missing,
                 source_type="verified_source_block_layout",
                 answer_key_verified=False)
        tasks.append(row)
    return tasks


def extract_review_tasks(regions:list[dict], *, readback=None):
    """Rebuild all physical section exercises without per-Unit mappings."""
    output=[]
    seen=set()
    for r in regions:
        g=str(r["graph"])
        for n in range(int(r["start"]),int(r["end"])+1):
            identity=(g,n,r["kind"])
            if identity in seen:
                continue
            seen.add(identity)
            pg=_source_page(g,n)
            if pg is None:
                continue
            tasks=reconstruct_page(
                pg,graph=g,grade=int(r["grade"]),volume=int(r["volume"]),
                unit=r.get("unit"),section=r["kind"],source_check=readback,
            )
            for task in tasks:
                task["section_anchor"]=r["block"]
            output.extend(tasks)
    output.sort(key=lambda r:(r["grade"],r["volume"],r["page"],r["number"]))
    counters=defaultdict(int)
    for row in output:
        key=(row["graph"],row["section"],row.get("section_anchor"),
             row.get("unit"))
        counters[key]+=1
        row["number"]=counters[key]
    return output


def format_exercise(row,number:int):
    from .coursework_spacing_v1 import display_row
    row=display_row(row)
    from .coursework_student_format_v2 import dialog_turns
    from .coursework_learner_notes_v1 import pdf_location,compact_generated_lines,task_requirements
    from .coursework_presentation_v1 import task_title
    heading=f"### Bài {number} – {task_title(row)} ({pdf_location(row)})"
    scope=f"*Lớp {row['grade']}, tập {row['volume']}"
    if row.get("unit") is not None:
        scope+=f" · Unit {row['unit']}"
    scope+=f" · {row['section'].replace('_',' ').title()}*"
    lines=[heading,scope,"",f"**Yêu cầu:** {row['task_vi']}",
           "", "**Nội dung bài tập**",""]
    from .student_activity_summary_v1 import activity_vi
    # Keep the source instruction visible, then the same Vietnamese form
    # and visual layout that direct Unit exercise requests use.
    lines[3]=f"**Yêu cầu:** {activity_vi(row['label']) or row['task_vi']}"
    if row.get("label"):lines.insert(4,"**Đề tiếng Anh:** "+row["label"])
    dialogue=dialog_turns(row.get("content_lines") or [],row.get("label",""))
    if row.get("student_layout_reviewed") or dialogue:
        from .coursework_presentation_v1 import body_lines
        lines.extend(dialogue or body_lines(row.get("content_lines",[]),row["label"],row.get("missing",[]),row.get("content_blocks",[])))
    elif row.get("audio_links"):
        lines.extend(re.sub(r"Cần (?:bản ghi âm|âm thanh)(?: gốc)?", "Nghe bản TXT liên kết", x, flags=re.I) for x in row["structured_lines"])
    else:
        lines.extend(row["structured_lines"])
    lines=compact_generated_lines(lines,has_audio=bool(row.get("audio_links")))
    for status in task_requirements(row):
        if status not in lines:lines.append(status)
    return "\n".join(lines)
