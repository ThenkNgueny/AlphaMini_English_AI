"""Data-driven, source-scoped Unit comparison, shared by Web and Robot Chat."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

from .semantic_facets_v3 import fold
from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .unit_answer_layout_v1 import SectionSources, verified_example_set


@dataclass(frozen=True)
class UnitComparison:
    units: tuple[int, ...]


def parse_unit_comparison(question: str) -> UnitComparison | None:
    normalized = fold(question or "")
    if not re.search(
        r"\b(?:so sanh|doi chieu|khac nhau|giong nhau|compare|comparison|difference|differences|versus|vs|phan biet)\b",
        normalized,
    ):
        return None
    units = list(dict.fromkeys(int(x) for x in re.findall(r"\bunits?\s*(\d{1,2})\b", normalized)))
    if len(units) == 1:
        match = re.search(r"\bunits?\s*\d{1,2}\s*(?:va|voi|and|&|vs|versus|,)\s*(\d{1,2})\b", normalized)
        if match:
            units.append(int(match.group(1)))
    if len(units) < 2:
        return None
    return UnitComparison(tuple(units))


def _page(item: dict) -> int | None:
    for evidence in item.get("evidence") or []:
        try:
            return int(evidence.get("page"))
        except (ValueError, TypeError, AttributeError):
            continue
    return None


def _detail(row: dict) -> dict:
    """Reject profiles not matching the exact approved source graph, grade, volume, Unit."""
    from .source_unit_keyword_v3 import _SOURCE
    graph = row["graph"]
    if not _SOURCE.fullmatch(graph):
        return {}
    root = Path(os.getenv("ALPHAMINI_UNIT_PROFILE_DIR", "data/working/unit_profiles_v1"))
    path = root / graph.rsplit(":", 1)[-1] / f"unit-{int(row['unit_number']):02d}.json"
    if not path.is_file() or path.stat().st_size > 150000:
        return {}
    try:
        p = json.loads(path.read_text(encoding="utf-8"))
        if (p.get("source_graph") != graph
                or int(p["grade"]) != int(row["grade"])
                or int(p["volume"]) != int(row["volume"])
                or int(p["unit"]) != int(row["unit_number"])
                or str(p.get("title", "")).casefold() != str(row["unit_title"]).casefold()
                or len(p.get("content_sha256", "")) != 64):
            return {}
        return p
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _clean_vocab(profile: dict) -> list[dict]:
    seen = set()
    result = []
    for v in profile.get("vocabulary") or []:
        word = str(v.get("word") or "").strip()
        if (not re.fullmatch(r"[A-Za-z][A-Za-z '\-]{1,45}", word)
                or re.search(r"[a-z][A-Z]|[A-Z][a-z][A-Z]", word)
                or word.casefold() in seen or _page(v) is None):
            continue
        seen.add(word.casefold())
        result.append(v)
    return result


def _comparison_example_count(normalized: str) -> int:
    """Only add a separate example section when the learner requests it."""
    if re.search(r"\b(?:khong|ko|k)\s+(?:can|muon|dua|lay|cho|them|liet ke)(?:\s+(?:dua|lay|cho|them|liet ke))?\s*(?:\d+\s*)?vi du\b|\b(?:no|without)\s+examples?\b|\b(?:do not|don't)\s+(?:give|include|provide|add)\s+(?:any\s+)?examples?\b",normalized):
        return 0
    if not re.search(r"\b(?:vi du|examples?|sample sentences?)\b",normalized):
        return 0
    match = re.search(r"\b(\d{1,2}|mot|hai|ba|bon|nam|one|two|three|four|five)\s+(?:vi du|(?:english\s+)?examples?|sample sentences?)\b",normalized)
    if not match:return 3
    numbers = {"mot":1,"hai":2,"ba":3,"bon":4,"nam":5,"one":1,"two":2,"three":3,"four":4,"five":5}
    return max(1,min(5,int(match[1]) if match[1].isdigit() else numbers[match[1]]))


def _physical_examples(profile: dict, row: dict, reader) -> list[dict]:
    """Verify exact graph, Unit page, and original SourceBlock before display.

    Profile rankings alone are not evidence. Keep typed sentence-pattern rows
    separate from ordinary dialogue/reading examples or exercise instructions.
    """
    try:
        source=reader.registered_source(int(row["grade"]),int(row["volume"]))
        graph="urn:alphamini:kb-v3:source:"+source.source_sha256
        if graph!=row["graph"] or profile.get("source_graph")!=graph:return []
        unit=int(row["unit_number"]);owners=reader._unit_pages(source)
        blocks={(int(p["page_number"]),str(b.get("block_id"))):b for p in reader._dataset(source).get("pages",[])
                if owners.get(int(p["page_number"]))==unit for b in p.get("blocks",[])}
    except (OSError,ValueError,TypeError,AttributeError,KeyError):return []
    norm=lambda v:" ".join(str(v or "").split())
    result=[]
    for item in verified_example_set(profile.get("language_examples") or [],limit=100):
        value=norm(item.get("text"))
        if (item.get("status")!="source_verbatim" or not re.match(r"^[A-Za-z]",value)
            or not value.endswith((".","?","!")) or re.match(r"^(?:Listen|Look|Point|Match|Read|Write|Circle|Complete|Then|Do the|Tick|Choose|Work in|Play the)\b",value,re.I)):
            continue
        for evidence in item.get("evidence") or []:
            try:key=(int(evidence["page"]),str(evidence["block"]))
            except (KeyError,TypeError,ValueError):continue
            block=blocks.get(key)
            if evidence.get("graph")!=graph or not block:continue
            printed=norm(block.get("normalized_text"))
            if value!=printed and not re.search(r"(?<![A-Za-z])"+re.escape(value)+r"(?![A-Za-z])",printed):continue
            result.append({**item,"text":value,"evidence":[dict(evidence)],"block_kind":block.get("content_type")})
            break
    # Recover explicit printed grammar-box examples with visually checked
    # whitespace-only display fixes. A source page must contain the printed
    # Grammar and Remember headings; other examples are not promoted.
    from .ocr_visual_presentation_v2 import checked_ocr_display
    grammar_pages={n for (n,_),b in blocks.items() if norm(b.get("normalized_text")).casefold()=="grammar"}
    remember_pages={n for (n,_),b in blocks.items() if norm(b.get("normalized_text")).casefold()=="remember!"}
    seen_text={e["text"].casefold() for e in result}
    for (n,bid),block in blocks.items():
        raw=str(block.get("normalized_text") or "")
        if n not in grammar_pages&remember_pages or not re.match(r"^Example\s*:",raw,re.I):continue
        corrected=checked_ocr_display(source_sha256=source.source_sha256,grade=int(row["grade"]),volume=int(row["volume"]),page=n,block_id=bid,original=raw)
        if not corrected:continue
        value=norm(re.sub(r"^Example\s*:\s*","",corrected,flags=re.I))
        if (not re.match(r"^[A-Za-z]",value) or not value.endswith((".","?","!")) or value.casefold() in seen_text):continue
        result.append({"text":value,"status":"source_verbatim","evidence":[{"graph":graph,"page":n,"block":bid}],"block_kind":"printed_grammar_example","presentation_provenance":"MODEL_VISUAL_SPACING_ONLY_NOT_HUMAN_GOLD"})
        seen_text.add(value.casefold())
    # The separate, source-verified primary grammar index recovers exact
    # printed communication patterns even when OCR did not classify the
    # block as sentence_pattern. Never use authored grammar examples here.
    try:
        from .source_grammar_structured_reader_v1 import get_unit_grammar
        grammar=get_unit_grammar(int(row["grade"]),int(row["volume"]),unit) or {}
        if grammar.get("source_graph")==graph:
            seen={e["text"].casefold():e for e in result}
            topic_pages={int(e["pdf_page"]) for e in grammar.get("source_evidence") or [] if e.get("source_sha256")==source.source_sha256}
            objective_keys={(int(e["page"]),str(e["block"])) for obj in profile.get("learning_objectives") or [] for e in obj.get("evidence") or [] if e.get("graph")==graph and e.get("page") and e.get("block")}
            for item in grammar.get("grammar_items") or []:
                if (item.get("type")!="PRINTED_COMMUNICATION_PATTERN" or item.get("example_provenance")!="ORIGINAL_PDF_SOURCEBLOCK" or item.get("topic_source_status")!="EXACT_SOURCE_PATTERN"):continue
                value=norm(item.get("example"))
                if not re.match(r"^[A-Za-z]",value) or not value.endswith((".","?","!")):continue
                for e in item.get("topic_source_evidence") or []:
                    if e.get("source_sha256")!=source.source_sha256:continue
                    key=(int(e["pdf_page"]),str(e["source_block"]))
                    block=blocks.get(key)
                    if not block or key[0]!=int(item["example_pdf_page"]):continue
                    printed=norm(block.get("normalized_text"))
                    if norm(e.get("source_text"))!=printed or not re.search(r"(?<![A-Za-z])"+re.escape(value)+r"(?![A-Za-z])",printed):continue
                    previous=seen.get(value.casefold())
                    if previous:
                        if previous.get("block_kind") not in ("sentence_pattern","grammar"):previous["block_kind"]="structured_pattern"
                    else:
                        selected={"text":value,"status":"source_verbatim","evidence":[{"graph":graph,"page":key[0],"block":key[1]}],"block_kind":"structured_pattern"}
                        result.append(selected);seen[value.casefold()]=selected
                    break
            for example in result:
                ev=example["evidence"][0]
                example["objective_anchor"]=(int(ev["page"]),str(ev["block"])) in objective_keys
                example["topic_page_anchor"]=int(ev["page"]) in topic_pages
    except (OSError,ValueError,TypeError,AttributeError,KeyError):pass
    return result


def _representative_patterns(examples: list[dict], *, limit: int=3) -> list[dict]:
    """Use printed pattern blocks first, deduplicating the same question shape."""
    candidates=[x for x in examples if x.get("block_kind")=="sentence_pattern"]
    if not candidates:
        candidates=[x for x in examples if x.get("block_kind") in ("grammar","structured_pattern","printed_grammar_example")]
    if not candidates:
        candidates=[x for x in examples if x.get("objective_anchor") or x.get("topic_page_anchor")]
    selected=[];seen=set()
    for e in sorted(candidates,key=lambda x:(not x.get("objective_anchor"),_page(x) or 10001,len(x["text"]))):
        v=e["text"].casefold().replace("what's","what is").replace("what’s","what is")
        key=tuple(re.findall(r"[a-z]+",v)[:(4 if v.endswith("?") else 2)])
        if key in seen:continue
        seen.add(key);selected.append(e)
        if len(selected)>=limit:break
    return selected


def answer_unit_comparison(service, question: str, request: UnitComparison) -> QAResult:
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue, _profile_context_for_unit
    entities = link_entities(question)
    normalized = fold(question)
    # A negated comparison ("không nhầm với lớp 5") does not change the primary class.
    grade_match = re.search(r"\b(?:lop|grade|class)\s*(\d{1,2})\b", normalized)
    grade = int(grade_match.group(1)) if grade_match else (
        entities.grades[0] if len(entities.grades) == 1 else None
    )
    volume_match = re.search(r"\b(?:tap|volume)\s*([12])\b", normalized)
    volume = int(volume_match.group(1)) if volume_match else (
        entities.volumes[0] if len(entities.volumes) == 1 else None
    )
    intent = IntentDecision("COMPARE_UNITS", 1.0, "source_unit_comparison")
    def result(answer, rows=None, error=None, query=None):
        rows = rows or []
        return QAResult(question=question, intent=intent, entities=entities, planned=None,
                        sparql_query=query, rows=rows,
                        graphs=sorted({r["graph"] for r in rows}),
                        answer_text=answer, error=error, context=service.context)

    if not grade or not 1 <= grade <= 12:
        return result("Bạn muốn so sánh các Unit của lớp nào?")
    if len(request.units) > 8 or any(not 1 <= u <= 30 for u in request.units):
        return result("Phạm vi Unit không hợp lệ.", error="invalid_unit_scope")

    scoped = link_entities(f"lớp {grade}" + (f" tập {volume}" if volume else ""))
    catalogue = answer_source_unit_catalogue(
        service, f"Liệt kê Unit lớp {grade}" + (f" tập {volume}" if volume else ""),
        entities=scoped, intent=intent,
    )
    if catalogue.error:
        return result(catalogue.answer_text, error=catalogue.error)
    matched = [r for r in catalogue.rows if int(r["unit_number"]) in request.units]
    missing = [u for u in request.units if u not in {int(r["unit_number"]) for r in matched}]
    if missing:
        return result(
            "Không xác minh được " + ", ".join(f"Unit {u}" for u in missing) +
            " trong sách đã chọn.", matched, "unit_comparison_source_missing",
            catalogue.sparql_query,
        )
    if any(sum(int(r["unit_number"]) == u for r in matched) != 1 for u in request.units):
        return result("Vui lòng chỉ rõ tập sách để tránh nhầm Unit.", matched, "ambiguous_unit_volume")

    lines = [f"**So sánh các Unit – Tiếng Anh lớp {grade}, Global Success**"]
    details = []
    from .source_wordlist_phrase_v1 import find_source_wordlist_entry
    from .source_lexical_unified_v1 import _qa_reader
    from .unit_student_presentation_v5 import meaningful_gloss
    from .unit_vocab_display_v1 import valid_ipa
    reader = _qa_reader()
    example_count = _comparison_example_count(normalized)
    phonics_by_unit = {}
    wants_translation = bool(re.search(r'\b(?:nghia tieng viet|dich(?:h)?(?: sang)? tieng viet|vietnamese meaning|translation|bilingual examples?|vi du anh viet)\b', normalized)) and not bool(re.search(r'\b(?:khong|ko|k)\s+(?:can\s+)?(?:dich|nghia)', normalized))

    for u in request.units:
        row = next(r for r in matched if int(r["unit_number"]) == u)
        profile = _detail(row)
        details.append((row, profile))
        note = SectionSources()
        note.add("Tiêu đề", row["page"])
        lines.extend([
            f"\n### Unit {u} – {row['unit_title']}",
            f"**Sách:** Lớp {grade}, tập {row['volume']}.",
        ])
        context = _profile_context_for_unit(row)
        # Carry only the same verified/derived learning fields that Core
        # presents, so speech and replay do not retrieve or invent content.
        oral = {"schema":"unit-comparison-readout-v1","topic":"","summary":"",
                "pattern":None,"phonics_words":[],"common_words":[]}
        row["comparison_readout"] = oral
        topic = str((context or {}).get("topic_vi") or row["unit_title"]).strip()
        lines.append(f"**1. Chủ đề:** {topic}.")
        if context and context.get("evidence"):
            oral["topic"]=topic
        if context:
            for e in context.get("evidence") or []:
                if isinstance(e, dict):
                    note.add("Chủ đề và nội dung", e.get("page"))
            if context.get("summary_vi"):
                lines.append("**2. Nội dung học:** " + str(context["summary_vi"]).strip())
                oral["summary"]=str(context["summary_vi"]).strip()
        elif profile.get("learning_objectives"):
            description = [str(o["description_vi"]).strip() for o in profile["learning_objectives"]
                           if o.get("description_vi")]
            if description:
                lines.append("**2. Nội dung học:** " + " ".join(description[:3]))
        else:
            lines.append("**2. Nội dung học:** Chưa có mô tả được đối chiếu cho Unit này.")

        lines.append("**3. Từ vựng trọng tâm:**")
        vocab = _clean_vocab(profile)
        # Use the same verified Wordlist policy as the single-Unit lesson;
        # the OCR profile list alone may contain fragments/proper names.
        try:
            from .source_scoped_learning_v1 import collect,LearningRequest
            enriched,_=collect(LearningRequest("vocab",grade,int(row["volume"]),u,True,True),reader,selected_graph=row["graph"])
            enriched=[x for x in enriched if x.get("word") and meaningful_gloss(x.get("meaning"))]
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            enriched=[]
        verified_words = []
        for x in enriched[:8]:
            w=x["word"];gloss=meaningful_gloss(x.get("meaning"));ipa=valid_ipa(x.get("pronunciation"))
            lines.append(f"- {w}: {gloss}"+(f" — IPA {ipa}" if ipa else ""))
            verified_words.append(w)
            note.add("Từ vựng",x["page"])
            m=re.fullmatch(r"trang PDF (\d+)",str(x.get("glossary_source") or ""))
            if m:note.add("Nghĩa và IPA",int(m[1]))
        for v in ([] if enriched else vocab[:8]):
            word = v["word"]
            note.add("Từ vựng", _page(v))
            meaning = None
            ipa = None
            proof_page = None
            try:
                hits = find_source_wordlist_entry(
                    word, grade=grade, volume=int(row["volume"]), unit=u,
                    reader=reader, client=service.fuseki, selected_graph=row["graph"],
                )
                hit = next((h for h in hits if h.grade == grade and h.unit == u and
                            h.graph == row["graph"] and meaningful_gloss(h.meaning_vi)), None)
                if hit:
                    meaning = meaningful_gloss(hit.meaning_vi)
                    ipa = valid_ipa(hit.ipa)
                    proof_page = hit.page
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            if meaning:
                line = f"- {word}: {meaning}"
                if ipa:
                    line += f" — IPA {ipa}"
                verified_words.append(word)
                note.add("Nghĩa và IPA", proof_page)
            else:
                line = f"- {word} (chưa đối chiếu được nghĩa trong Wordlist)"
            lines.append(line)
        if not vocab:
            lines.append("- Chưa xác minh được từ vựng riêng của Unit.")

        example_pool = _physical_examples(profile, row, reader)
        patterns = _representative_patterns(example_pool)
        # A verified contextual sentence is representative dialogue, not an
        # explicitly printed pattern; distinguish the two without boilerplate.
        heading = "Mẫu câu tiêu biểu" if not patterns or all(x.get("block_kind") in ("sentence_pattern","grammar","structured_pattern","printed_grammar_example") for x in patterns) else "Câu giao tiếp tiêu biểu"
        lines.append(f"**4. {heading}:**")
        for item in patterns:
            lines.append("- " + item["text"])
            note.add("Mẫu câu", _page(item))
        if patterns:
            # _physical_examples already checked graph, page owner and
            # original block. Store one exact, visible example for speech.
            best=next((x for x in patterns if x["text"].endswith("?")),patterns[0])
            oral["pattern"]={"text":best["text"],"evidence":best["evidence"]}
        if not patterns:
            lines.append("- Chưa xác minh được mẫu câu tiêu biểu từ nguồn bài học.")
        # A separately requested example list is not a second copy of the
        # patterns. Honor the learner's number and translation choice.
        if example_count:
            pattern_texts = {x["text"].casefold() for x in patterns}
            examples = [x for x in example_pool if x["text"].casefold() not in pattern_texts][:example_count]
            quantity = "Ba" if example_count == 3 else str(example_count)
            lines.append(f"**5. {quantity} ví dụ tiếng Anh từ sách:**")
            for i, e in enumerate(examples, 1):
                lines.append(f"{i}. {e['text']}")
                if wants_translation:
                    translation = str(e.get('translation_vi') or e.get('meaning_vi') or '').strip()
                    if not translation:
                        from .source_glossary_v3 import _source_example_translations
                        proof=e["evidence"][0]
                        key=(row["graph"].rsplit(":",1)[-1],proof["block"],e["text"])
                        translation=(_source_example_translations().get(key) or _source_example_translations(Path("data/derived/source_example_translation_additions_v1.json")).get(key) or "")
                    lines.append(f"   Dịch nghĩa (bổ sung): {translation}" if translation else "   Nghĩa tiếng Việt: Chưa có bản dịch được xác minh; không tự suy đoán.")
                note.add("Ví dụ", _page(e))
            if len(examples)<example_count:
                lines.append(f"Chỉ tìm được {len(examples)}/{example_count} ví dụ khác mẫu câu có nguồn.")
        phonics_number = 6 if example_count else 5
        phonics = [x for x in profile.get('phonics', []) if isinstance(x, dict) and _page(x)]
        if phonics:
            phonics_label = "; ".join(str(x.get('text') or x.get('description') or '').strip() for x in phonics[:4] if x.get('text') or x.get('description'))
            lines.append(f"**{phonics_number}. Phát âm (Phonics):** " + phonics_label)
            if phonics_label:phonics_by_unit[u]=phonics_label
            for x in phonics[:4]:
                note.add("Phát âm", _page(x))
        else:
            # Extract only explicit Lesson 3 "Listen and repeat" printed
            # letter/word pairs, with exact same-page text evidence.
            found=[]
            try:
                src=reader.registered_source(grade,int(row["volume"]))
                if "urn:alphamini:kb-v3:source:"+src.source_sha256==row["graph"]:
                    bounds=profile.get("pdf_pages") or {}
                    for page in reader._dataset(src).get("pages",[]):
                        n=page["page_number"]
                        if not bounds.get("start",0)<=n<bounds.get("exclusive_end",0):continue
                        blocks=page.get("blocks",[])
                        texts=[str(b.get("normalized_text","")).strip() for b in blocks]
                        if not any(re.fullmatch(r"lesson\s*3",t,re.I) for t in texts[:4]):continue
                        for i,t in enumerate(texts):
                            if not re.match(r"listen and repeat\b",t,re.I):continue
                            window=texts[i+1:i+9]
                            for j in range(len(window)-1):
                                letters,word=window[j:j+2]
                                if not re.fullmatch(r"[a-z]{1,3}",letters,re.I) or not re.fullmatch(r"[a-z]{3,30}",word,re.I):continue
                                if letters.casefold() not in word.casefold():continue
                                if j+2>=len(window) or not re.search(r"(?<![a-z])"+re.escape(word)+r"(?![a-z])",window[j+2],re.I):continue
                                if (letters,word,n) not in found:found.append((letters,word,n))
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
            if found:
                phonics_by_unit[u]="; ".join(f"{a} trong {b}" for a,b,_ in found[:4])
                oral["phonics_words"]=[b for _,b,_ in found[:2]]
                lines.append(f"**{phonics_number}. Phát âm (Phonics):** Luyện các nhóm chữ trong phần Listen and repeat: "+"; ".join(f"{a} trong {b} (PDF trang {n})" for a,b,n in found[:4])+".")
                for _,_,n in found:note.add("Phát âm",n)
            else:
                lines.append(f"**{phonics_number}. Phát âm (Phonics):** Chưa xác minh được trọng tâm phát âm của Unit từ nguồn bài học; IPA từ vựng (nếu có) được ghi riêng ở mục 3, không thay thế phần Phonics.")
        lines.append("**Dẫn chứng cuối phần:** " + note.footer().removeprefix("**Dẫn chứng PDF:** "))

    lines.append("\n### Điểm giống nhau")
    lines.append("1. Các Unit cùng thuộc chương trình Tiếng Anh lớp " + str(grade) + ".")
    lines.append("2. Cùng sử dụng từ vựng và các câu tiếng Anh phục vụ giao tiếp.")
    word_sets = [{v["word"].casefold() for v in _clean_vocab(p)} for _, p in details]
    common = set.intersection(*word_sets) if word_sets else set()
    if common:
        for row,_ in details:
            row["comparison_readout"]["common_words"]=sorted(common)[:3]
        lines.append("3. Từ xuất hiện trong cả hai bài: " + ", ".join(sorted(common)[:8]) + ".")
    else:
        lines.append("3. Các bài có từ vựng riêng gắn với chủ đề từng Unit.")

    lines.append("\n### Điểm khác nhau")
    if len(details) == 2:
        (left, lp), (right, rp) = details
        left_words = {v["word"].casefold() for v in _clean_vocab(lp)}
        right_words = {v["word"].casefold() for v in _clean_vocab(rp)}
        def aim(p):
            values = [str(x["description_vi"]).strip().rstrip(".; ") for x in p.get("learning_objectives") or [] if x.get("description_vi")]
            return "; ".join(values[:2]) or "Chưa xác minh được mục tiêu cụ thể"
        lines.extend([
            f"1. **Chủ đề:** Unit {left['unit_number']} – {left['unit_title']}; Unit {right['unit_number']} – {right['unit_title']}.",
            f"2. **Mục tiêu giao tiếp:** Unit {left['unit_number']}: {aim(lp)}; Unit {right['unit_number']}: {aim(rp)}.",
            "3. **Từ vựng riêng:** " +
            f"Unit {left['unit_number']}: " + (", ".join(sorted(left_words-right_words)[:5]) or "không có từ riêng được xác minh") +
            f"; Unit {right['unit_number']}: " + (", ".join(sorted(right_words-left_words)[:5]) or "không có từ riêng được xác minh") + ".",
        ])
        a,b=int(left["unit_number"]),int(right["unit_number"])
        if a in phonics_by_unit and b in phonics_by_unit:
            lines.append(f"4. **Trọng tâm phát âm:** Unit {a}: {phonics_by_unit[a]}; Unit {b}: {phonics_by_unit[b]}.")
    else:
        for row, profile in details:
            goals = [str(x["description_vi"]).strip() for x in profile.get("learning_objectives") or [] if x.get("description_vi")]
            lines.append(f"- Unit {row['unit_number']} – {row['unit_title']}: " + ("; ".join(goals[:2]) if goals else "chưa xác minh mục tiêu giao tiếp"))
    lines.append("**Dẫn chứng cuối phần so sánh:** Theo các trang PDF đã đối chiếu riêng ở cuối từng Unit phía trên.")
    lines.append("\n**Kết luận:** Các Unit có điểm chung về phương pháp luyện tiếng Anh, nhưng có chủ đề, hoạt động giao tiếp và từ vựng trọng tâm khác nhau. Các nội dung chưa đủ chứng cứ được nêu đúng tại phần tương ứng.")
    # Comparison establishes the verified book, never an arbitrary Unit.
    # Follow-ups may name either compared Unit without repeating its grade.
    if service.context is not None:
        service.context.grade = grade
        service.context.volume = int(matched[0]["volume"])
        service.context.unit = None
        service.context.lesson = None
        service.context.book_mentions = ["verified_unit_comparison"]
    return result("\n".join(lines), matched, query=catalogue.sparql_query)
