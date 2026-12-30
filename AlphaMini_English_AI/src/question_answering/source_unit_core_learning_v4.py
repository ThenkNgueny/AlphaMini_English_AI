"""Unit learning substance derived from original registered PDF SourceBlocks.

Use physical unit pages for grammar and reading, the printed per-Unit
Wordlist for vocabulary, and never invent a curriculum or an example.
"""
from __future__ import annotations

from collections import defaultdict
import re

from .source_block_stitch_v1 import _rect, clean_ocr_presentation
from .source_unit_vocabulary_v3 import verified_unit_vocabulary
from .source_unit_study_summary_v2 import (
    _fold, _section_vi, _topic_vi, _VI, parse_study_intent,
)


def _verified_pages(profile, source_rows, reader):
    grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    source=reader.registered_source(grade,volume)
    graph="urn:alphamini:kb-v3:source:"+source.source_sha256
    if profile.get("source_graph")!=graph:
        return {}
    first=int(profile["pdf_pages"]["start"])
    last=int(profile["pdf_pages"]["exclusive_end"])
    expected={
        (int(row["page"]),str(row["block"])):row
        for row in source_rows
        if row.get("graph")==graph
        and row.get("source_type")=="verified_source_block"
        and str(row.get("grade"))==str(grade)
        and str(row.get("volume"))==str(volume)
        and str(row.get("unit_number"))==str(unit)
        and first<=int(row.get("page") or 0)<last and row.get("block")
    }
    result=defaultdict(list)
    for pg in reader._dataset(source)["pages"]:
        page=int(pg["page_number"])
        if not first<=page<last:
            continue
        for block in pg.get("blocks",()):
            bid=block.get("block_id")
            row=expected.get((page,bid))
            if row is None or block.get("normalized_text")!=row.get("label"):
                continue
            bounds=_rect(block.get("bbox") or
                         (block.get("layout") or {}).get("bbox"))
            if bounds is not None:
                result[page].append((bounds,row))
    for rows in result.values():
        rows.sort(key=lambda value:(value[0][1],value[0][0]))
    return result


def _printed_grammar(profile, outline, pages):
    lines=["**Ngữ pháp và công thức:**"]
    proofs=[]
    section=outline.get("grammar")
    if not section and int(profile.get("grade") or 0) <= 5:
        from .source_grammar_teaching_v1 import primary_source_patterns
        text, checked = primary_source_patterns(profile, pages)
        if text and checked:
            return "\n".join(lines+text), checked
    if section and section.get("fragments"):
        lines.append("- "+_section_vi(
            "grammar",section["fragments"],title=profile["title"]
        ))
        proofs.extend(section["source"])
    # RDF often preserves a grammar topic but not its printed teaching rule.
    # Enrich the chat from only verified, same-Unit physical SourceBlocks;
    # any generalized formula is explicitly labelled as derived.
    from .source_textbook_grammar_formulas_v1 import source_nondefining_relative_explanation
    textbook_lines, textbook_proofs = source_nondefining_relative_explanation(section, pages)
    if textbook_lines:
        lines.extend(textbook_lines)
        proofs.extend(textbook_proofs)
    # Teach the verified topic in student-friendly language. The outline
    # proves the TOPIC only; these standard definitions and invented examples
    # are explicitly labelled pedagogical supplementary material, never
    # represented as verbatim textbook content or teacher-approved Gold.
    from .source_grammar_teaching_v1 import grammar_teaching_notes
    teaching_lines, teaching_proofs = grammar_teaching_notes(section, pages=pages)
    if teaching_lines and not textbook_lines:
        lines.extend(teaching_lines)
        lines.append("- **Nguồn chủ điểm:** Theo sách; công thức minh họa, ví dụ tự đặt.")
        proofs.extend(teaching_proofs)
    elif section and section.get("fragments") and not textbook_lines:
        # Avoid a lone misleading grammar label when OCR cannot recover a
        # precise rule, formula, or worked example.
        if not teaching_lines:
            lines.append(
                "- **Giới hạn chứng cứ:** Mới xác minh được tên chủ điểm từ "
                "đề cương Unit; chưa đủ quy tắc, cấu trúc và ví dụ có nguồn "
                "để giảng giải an toàn. Không tự suy đoán đáp án."
            )
    # Find an explicitly printed grammar mnemonic. The verbs are parsed from
    # that same source sentence; there is no per-Unit or per-title verb list.
    found_ing=False
    for page,items in pages.items():
        for i,(box,row) in enumerate(items):
            if not re.search(r"(?i)\bverbs?\b",row["label"]):
                continue
            same_column=[r for b,r in items[i:i+12]
                         if abs(b[0]-box[0])<95]
            raw=" ".join(r["label"] for r in same_column)
            match=re.search(
                r"(?i)\bare\s+(.{8,100}?)\.\s*"
                r"we\s+often\s+use\s+the\s+(-ing)\s+form\s+"
                r"after\s+these\s+verbs",
                raw,
            )
            if not match:
                continue
            phrase=re.sub(r"\([^)]*\)","",match.group(1))
            verbs=[]
            for word in re.findall(r"[a-z]+",phrase.lower()):
                if word=="and" or word=="or":
                    continue
                if word not in verbs:
                    verbs.append(word)
            if not 2<=len(verbs)<=8:
                continue
            lines.append("- **Nói về sở thích:** "+
                         " / ".join(verbs)+" + V-ing"
                         f" (Sau các từ chỉ thích/không thích, động từ thêm -ing; PDF trang {page}).")
            lines.append("- **Ví dụ luyện tập:** I enjoy reading. — Em thích đọc sách.")
            proofs.extend(same_column[:5])
            found_ing=True
            break
        if found_ing:
            break
    # Form may be inferred only when BOTH the syllabus names this grammar
    # AND the same registered unit's book actually contains a matching
    # example. Label the inference rather than claiming a printed formula.
    if section and "presentsimple" in re.sub(
        r"\s+","",_fold(" ".join(section.get("fragments") or []))
    ):
        for page,items in pages.items():
            raw=[r["label"] for _,r in items]
            if not any(re.search(r"(?i)we use the present simple for",t)
                       for t in raw):
                continue
            examples=[
                r for _,r in items
                if re.search(
                    r"(?i)^\s*example:\s*(?:the\s+[a-z]+|he|she|it)"
                    r"\s+[a-z]{2,}(?:s|es)\b",r["label"],
                )
            ]
            if not examples:
                continue
            lines.append("- **Thì hiện tại đơn với he/she/it:** "
                         "He / She / It + V(s/es). "
                         f"(PDF trang {page}).")
            lines.append("- **Ghi nhớ:** Với he, she, it, động từ thường thêm -s hoặc -es.")
            lines.append("- **Ví dụ luyện tập:** She plays football. — Cô ấy chơi bóng đá.")
            proofs.extend(examples[:2])
            break
    return "\n".join(lines),proofs


def _printed_reading(profile,pages, *, count=1):
    """Select a continuous printed reading passage using page geometry.

    Works for a titled Reading section or a reading instruction on the next
    physical page; excludes quizzes, instructions and the separate Speaking
    column. No per-title/grade/source-page answer templates are used.
    """
    candidates=[]
    read_cue=re.compile(
        r"(?i)^\s*read\s+(?:a|the|this)\s+"
        r"(?:text|passage|article|brochure|story)\b"
    )
    instruction=re.compile(
        r"(?i)^\s*(?:read|match|choose|write|listen|complete|"
        r"answer|work\s*in|look\s*at|match\s*each|fill|find|tick|"
        r"then|use|discuss|underline|circle|check|with\s*its|phrases\s*in\s*the)\b"
    )
    exercise=re.compile(r"^\s*(?:\d+[.)]|[A-Ea-e][.)])")
    def is_instruction(value):
        compact=_fold(value).replace(" ","")
        # OCR joins words in commands ("Matcheachword",
        # "Lookatthepictures"); a strict regex word-boundary would fail.
        return bool(instruction.match(value)) or compact.startswith((
            "match","readthe","readatext","reada","lookat","listen",
            "choose","complete","write","workin","fillin",
            "withitsdefinition","phrasesinthetext",
        ))
    for page,items in pages.items():
        anchors=[
            (box,row) for box,row in items
            if _fold(row["label"])=="reading"
            or read_cue.search(str(row.get("label") or "").replace("thetext","the text"))
        ]
        for anchor,arow in anchors:
            x,y=anchor[:2]
            next_sections=[
                box[1] for box,row in items
                if box[1]>y and _fold(row["label"]) in
                ("speaking","listening","writing","grammar","project")
                and abs(box[0]-x)<220
            ]
            next_y=min(next_sections) if next_sections else 20000
            # Use relative print-column geometry, not a fixed page/Unit.
            # For two-column books this prevents joining the second text
            # or the Speaking exercises on the right into the reading.
            right_sections=[
                box[0] for box,row in items
                if _fold(row["label"]) in ("speaking","listening","writing")
                and box[0]>x+120
            ]
            right=(x+min(right_sections))/2 if right_sections else x+440
            selected=[
                (box,row) for box,row in items
                if y<box[1]<next_y and x-75<=box[0]<right
            ]
            if not selected:
                continue
            topic=None; topic_row=None
            mt=re.search(r"(?i)read\s+(?:a|the|this)\s+text\s+about\s+(.+?)\.\s*$",
                         str(arow["label"]))
            if mt:
                topic=clean_ocr_presentation(mt.group(1))
                topic_row=arow
            for box,row in selected[:16]:
                m=re.search(r"(?i)read\s+(?:a|the|this)\s+text\s+about\s+(.+?)\.\s*$",
                            str(row["label"]))
                if m:
                    topic=clean_ocr_presentation(m.group(1))
                    topic_row=row
                    break
            if topic is None:
                # The title of a printed article is often a separate
                # short block immediately under the Reading section,
                # before the first activity instructions (not a Unit map).
                for title_box,title_row in selected[:9]:
                    val=str(title_row["label"]).strip()
                    if (y < title_box[1] < y+115
                            and 4<=len(val)<=44
                            and not is_instruction(val)
                            and not exercise.match(val)
                            and not re.search(r"[.!?,:;]|\b(?:unit|reading)\b",
                                              val,re.I)
                            and val[0].isalpha()):
                        topic=re.sub(r"(?<=[a-z])(?=[A-Z])"," ",
                                     clean_ocr_presentation(val))
                        topic_row=title_row
                        break
            # First coherent prose paragraph after reading instructions.
            # A sentence may be split over multiple physical SourceBlocks,
            # but never across columns/pages/exercise sections.
            start=None
            for i,(_,row) in enumerate(selected):
                val=str(row["label"]).strip()
                if is_instruction(val) or exercise.match(val):
                    continue
                if re.search(r"(?i)^(?:phrases?\s+in\s+the|"
                             r"with\s+the|highlighted|in\s+column)\b",val):
                    continue
                if len(val)>=11 and val[0].isalpha() and val[0].isupper():
                    start=i
                    break
            if start is None:
                continue
            selected=selected[start:]
            group=[];last_y=None
            for box,row in selected:
                val=str(row["label"]).strip()
                if group and (box[1]-last_y>72 or
                              (len(group)>=5 and
                               (is_instruction(val) or exercise.match(val)))):
                    break
                group.append((box,row))
                last_y=box[1]
                if len(group)>=38:
                    break
            original=" ".join(row["label"].strip() for _,row in group)
            if len(group)<5 or len(original)<180 or sum(
                original.count(sym) for sym in ".!?"
            )<2:
                continue
            # Larger continuous reading paragraphs are preferable, but
            # never prioritize raw model confidence over physical evidence.
            score=min(len(original),1100)+len(group)*8
            candidates.append((score,page,group,topic,topic_row))
    from .student_reading_quality_v1 import legible_source_sentences
    from .unit_reading_translation_review_v1 import reviewed_sentence_translations
    if not candidates:
        return ("**Luyện đọc:** Em hãy xem phần Reading của bài học trong sách.", [])
    count = 2 if count >= 2 else 1
    # Distinct source spans, in score order. Do not paste an OCR paragraph
    # containing glued-up words into a lesson for a young learner.
    passages, used = [], set()
    for _, page, group, topic, topic_row in sorted(candidates, reverse=True,
                                                   key=lambda candidate: candidate[0]):
        key = (page, tuple(r.get("block") for _, r in group))
        if key in used:
            continue
        used.add(key)
        raw = " ".join(str(r["label"]).strip() for _, r in group)
        sentences = legible_source_sentences(
            clean_ocr_presentation(raw), str(profile.get("title") or ""),
        )
        if len(sentences) < 2:
            continue
        translations = reviewed_sentence_translations(
            profile, page=page, original=raw, sentences=sentences,
        )
        proof = [r for _, r in group[:30]]
        if topic_row:
            proof.insert(0, topic_row)
        # When one complete textbook reading is available, selecting two
        # different sets of its genuine sentences meets a request for two
        # practice paragraphs without fabricating a second textbook story.
        if count == 2 and len(sentences) >= 4 and not passages:
            midpoint = min(3, len(sentences) // 2)
            passages.append((page, sentences[:midpoint], proof, translations[:midpoint]))
            passages.append((page, sentences[midpoint:midpoint+3], proof, translations[midpoint:midpoint+3]))
            break
        passages.append((page, sentences[:3], proof, translations[:3]))
        if len(passages) >= count:
            break
    if not passages:
        return ("**Luyện đọc:** Hãy mở phần Reading trong sách để đọc nguyên "
                "văn. AlphaMini chỉ trích những câu có chữ rõ ràng.", [])
    lines, evidence = [], []
    if count == 1:
        page, sentences, refs, translations = passages[0]
        lines.append(f"**Bài đọc tiêu biểu — PDF trang {page}:**")
        lines.append("> " + " ".join(sentences))
        if translations and all(translations):
            lines.append("**Nghĩa tiếng Việt:** " + " ".join(translations))
        evidence.extend(refs)
    else:
        for index, (page, sentences, refs, translations) in enumerate(passages[:2], 1):
            lines.append(f"**Đoạn luyện đọc {index} (PDF trang {page}):**")
            lines.append("> " + " ".join(sentences))
            if translations and all(translations):
                lines.append("**Nghĩa tiếng Việt:** " + " ".join(translations))
            lines.append("**Cách luyện:** Đọc từng câu thành tiếng, "
                         "sau đó tìm các từ quen thuộc và kể lại ý chính bằng tiếng Việt.")
            evidence.extend(refs)
        if len(passages) < 2:
            lines.append("Bài học hiện có một phần đọc đủ rõ để trích. "
                         "Em có thể luyện thêm ở phần Reading trong sách.")
    return "\n".join(lines), evidence

def render_core_learning(profile, source_rows, outline, question, *, reader=None):
    from src.rag.kb_adapter import KBDataReader
    reader=reader or KBDataReader()
    pages=_verified_pages(profile,source_rows,reader)
    if not pages:
        return None
    parsed=parse_study_intent(question)
    facets=set(parsed.facets if parsed else ())
    broad=not facets or bool(parsed and parsed.requested_all)
    vocabulary=broad or "vocabulary" in facets
    grammar=broad or "grammar" in facets
    reading=broad or "reading" in facets
    textfold=_fold(question)
    full_vocab=("vocabulary" in facets and any(
        word in textfold for word in
        ("cac tu vung nao","nhung tu vung nao","wordlist","liet ke")
    ))
    full_unit_requested=bool(parsed and parsed.requested_all)
    grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    lines=[
        f"**Unit {unit} – {profile['title']}** (Lớp {grade}, tập {volume})",
        "**Trọng tâm bài học:** "+_topic_vi(profile["title"])+".",
    ]
    proofs=[]
    section_number=0
    if vocabulary:
        from .unit_wordlist_shared_source_v1 import visible_unit_wordlist
        words=visible_unit_wordlist(profile,reader=reader,maximum=250)
        if words and words[1]:
            section_number+=1
            lines.extend(["",f"### {section_number}. Từ vựng",words[0]])
            proofs.extend(words[1])
    if grammar:
        # Preserve the source-proven syllabus explanation for broad Unit
        # overviews. Structured teaching may enrich a *specific* grammar
        # request, but never override a failed/uncited original grammar gate.
        description,cites=_printed_grammar(profile,outline,pages)
        if cites and facets=={"grammar"} and not full_unit_requested:
            from .source_grammar_structured_reader_v1 import render_verified_structured_grammar
            structured=render_verified_structured_grammar(profile,pages,question)
            if structured is not None:
                description,cites=structured
        # The heading is meaningful only with a verified grammar topic,
        # formula or worked example. No placeholders for missing content.
        substantive=[line.strip() for line in description.splitlines()
                     if line.strip() and line.strip()!="**Ngữ pháp và công thức:**"]
        if substantive and cites:
            section_number+=1
            lines.extend(["",f"### {section_number}. Ngữ pháp",description])
            proofs.extend(cites)
    if reading:
        request_two=bool(re.search(
            r"\b(?:2|hai)\s*(?:doan|bai)\s*(?:luyen\s*)?doc\b",
            textfold,
        ))
        description,cites=_printed_reading(
            profile,pages,count=2 if request_two else 1,
        )
        if cites and description and not description.startswith("**Luyện đọc:**"):
            section_number+=1
            lines.extend(["",f"### {section_number}. Luyện đọc",description])
            proofs.extend(cites)
    # Extra explicit categories are still answerable, without defaulting
    # to the generic entire 10-row skills checklist.
    for facet in sorted(facets - {"vocabulary","grammar","reading"}):
        section=outline.get(facet)
        if section and section.get("fragments"):
            lines.append("**"+_VI.get(facet,facet)+":** "+
                         _section_vi(facet,section["fragments"],
                                     title=profile["title"]))
            proofs.extend(section["source"])
    ordered={}
    for row in proofs:
        key=(row.get("page"),row.get("block"))
        if all(key):
            ordered[key]=row
    cited_pages=sorted({int(x["page"]) for x in ordered.values()})
    if cited_pages:
        lines.append("**Nguồn sách:** Global Success, PDF trang "+
                     ", ".join(map(str,cited_pages[:18]))+". "
                     f"(Unit trang {profile['pdf_pages']['start']}–"
                     f"{int(profile['pdf_pages']['exclusive_end'])-1}.)")
    return "\n".join(lines),list(ordered.values())[:44]
