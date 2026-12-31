"""Focused grammar question: only verified printed Unit headings are eligible."""
from __future__ import annotations
from pathlib import Path
import json
import re
import unicodedata
from .source_grammar_teaching_v1 import _compact, grammar_teaching_notes, TOPICS
from .source_unit_study_summary_v2 import extract_printed_outline
from .source_unit_core_learning_v4 import _verified_pages
from src.rag.kb_adapter import KBDataReader

def _is_contrast(question):
    compact=_compact(question)
    if any(x in compact for x in ("differencebetween","differencesbetween","comparisonbetween","compare",
       "contrast","distinguish","phanbiet","khacnhau","sosanh")):
        return True
    # A learner may ask to explain both coordinated concepts without
    # explicitly saying "compare". Preserve both, rather than selecting
    # the longest alias and incorrectly reporting the other topic missing.
    q=_compact_to_words(question)
    pair=r"\bcomparative\s+(?:adjectives?\s+(?:and|as well as|&)\s+(?:comparative\s+)?adverbs?|adverbs?\s+(?:and|as well as|&)\s+(?:comparative\s+)?adjectives?)\b"
    return bool(re.search(pair,q) and not re.search(r"\b(?:not|without|exclude|instead of)\s+(?:comparative\s+)?(?:adjectives?|adverbs?)\b",q))


def concepts(question):
    """Grammar concept hypotheses from the registered teaching vocabulary.

    Concept aliases are generic grammar terms: grade and Unit are resolved
    by independent PDF scope verification, never by this text recognizer.
    """
    q=_compact(question)
    if not any(x in q for x in ("lagi","giaithich","cautruc","congthuc","vidu","cachdung",
                               "explain","whatis","whatare","howtouse","example","examples","differencebetween",
                               "differencesbetween","comparisonbetween","compare","contrast","distinguish","phanbiet","khacnhau","sosanh")):
        return []
    from .source_grammar_composed_v1 import matched_slugs
    composed=matched_slugs(question)
    if composed:return composed
    names={"caughep":"compound_sentences","compoundsentence":"compound_sentences",
           "caudon":"simple_sentences","simplesentence":"simple_sentences",
           "cauphuc":"complex_sentences","complexsentence":"complex_sentences",
           "menhdequanhe":"relative_clauses","relativeclause":"relative_clauses",
           "danhdongtuhoanthanh":"perfect_gerund","perfectgerund":"perfect_gerund",
           "tudehoitoinfinitive":"wh_to_infinitive","questionwordbeforetoinfinitive":"wh_to_infinitive",
           "questionwordsbeforetoinfinitive":"wh_to_infinitive",
           "cachdungshould":"should_advice","giaithichshould":"should_advice",
           "shouldlagi":"should_advice","shouldntlagi":"should_advice",
           "mustvamustnt":"must_prohibition","mustmustnt":"must_prohibition",
           "althoughthoughhowever":"concession_connectors",
           "comparativeformsofadverbs":"comparative_adverbs",
           "comparativeadverbs":"comparative_adverbs",
           "comparativeofadverbs":"comparative_adverbs",
           "comparativesofadverbs":"comparative_adverbs",
           "comparativeadjectivesandadverbs":"comparative_adverbs",
           "comparativeadjectives":"comparative",
           "comparativeofadjectives":"comparative",
           "comparativesofadjectives":"comparative",
           "comparativeformsofadjectives":"comparative",
           "sosanhhoncuatrangtu":"comparative_adverbs",
           "sosanhhoncuatinhtu":"comparative",
           "tinhtusosanh":"comparative",
           "trangtusosanh":"comparative_adverbs",
           "phânbiệttínhtừvàtrạngtừ".replace("â","a"):"comparative_adverbs",
           "presentsimpleforfutureevents":"future_timetable",
           "modalverbsinfirstconditionalsentences":"first_conditional_modals",
           "musthavetoandshould":"obligation_advice","musthavetoshould":"obligation_advice",
           "adverbialclausesofmannerandresult":"manner_result_clauses",
           "adverbialclausesofconditionandcomparison":"condition_comparison_clauses",
           "tuongthuatyeucaudenghiloikhuyen":"reporting_requests_offers_advice",
           "reportingordersrequestsoffersandadvice":"reporting_requests_offers_advice"}
    matching=[(len(key),value) for key,value in names.items() if key in q]
    # General Vietnamese / English grammar-title aliases cover the complete
    # source-attested teaching bank, rather than hardcoding the
    # learner's exact question. Prefer the most specific heading when a
    # shorter heading is contained within a longer one (e.g. non-defining
    # relative clauses versus relative clauses).
    for slug, signals, title, *_ in TOPICS:
        for alias in signals:
            key=_compact(alias)
            if len(key)>=8 and key in q:
                matching.append((len(key),slug))
        label=title.split(" (")[0].split(" —")[0]
        term=_compact(label)
        if len(term)>=7 and term in q:
            matching.append((len(term),slug))
        english=title.partition("(")[2].partition(")")[0]
        english_key=_compact(english)
        if len(english_key)>=9 and english_key in q:
            matching.append((len(english_key),slug))
    if _is_contrast(question) and (("adjective" in q and "adverb" in q and "comparative" in q) or
                                 ("tinhtu" in q and "trangtu" in q and "sosanhhon" in q)):
        return ["comparative_adverbs","comparative"]
    if not matching:return []
    best={}
    for size,slug in matching:
        best[slug]=max(size,best.get(slug,0))
    if _is_contrast(question):
        # Explicit adjective/adverb comparison terms represent distinct
        # grammatical functions. Don't let the longer alias discard one.
        # Handle Vietnamese phrasing with shared "so sánh hơn" as well.
        # Keep other named concepts only when aliases have independent matches.
        return [slug for slug,_ in sorted(best.items(),key=lambda item:-item[1])]
    maximum=max(best.values())
    preferred=[slug for slug,size in best.items() if size==maximum]
    return preferred if len(preferred)==1 else []


def concept(question):
    found=concepts(question)
    return found[0] if found else None


def _compact_to_words(question):
    return "".join(c for c in unicodedata.normalize("NFD",question.casefold().replace("đ","d")) if unicodedata.category(c)!="Mn")

def requested_facets(question):
    """Recognize independent pedagogical requirements, not a fixed prompt."""
    raw=unicodedata.normalize("NFD", re.sub(r"\bđúng\b","chính xác",question.casefold()).replace("đ","d"))
    q="".join(c for c in raw if unicodedata.category(c)!="Mn")
    def positive(pattern):
        return any(not re.search(r"\b(?:do not|don't|without|no|khong|dung)\b[^.;!?]{0,35}$", q[max(0,m.start()-40):m.start()])
                   for m in re.finditer(pattern,q))
    return {"translation":positive(r"\b(?:vietnamese translations?|bilingual|anh[–-]viet|anh viet|translate (?:each|the|all)|dich (?:nghia|tung|cac|sang)|nghia tieng viet)\b"),
            "reason":positive(r"\b(?:explain why|why (?:each|the)|reason(?:s)?|giai thich (?:vi sao|tai sao|tung cap|moi cap)|ly do)\b"),
            "irregular":positive(r"\b(?:irregular(?: forms?)?|bat quy tac)\b"),
            "cloze":positive(r"\b(?:fill.in.the.blank|cloze|gap.fill|dien (?:tu|vao cho trong|cho trong))\b") or bool(re.search(r"\b(?:ask|give|pose) me (?:a|one|1) (?:practice )?(?:exercise|question)\b|\b(?:cho|hoi) (?:em|minh|toi) (?:mot|1) (?:bai tap|cau luyen tap)\b",q) and re.search(r"\b(?:without (?:giving|revealing|showing) (?:the )?answer|no answer|khong (?:cho|dua|tiet lo) dap an)\b",q))}

def _contrast_notes(question, supported, chosen):
    topics={row[0]:row for row in TOPICS}
    explicit=concepts(question)
    if not _is_contrast(question) or len(explicit)<2:
        return []
    if set(explicit)=={"comparative","comparative_adverbs"}:
        # Pedagogical contrast, not a claim that both rules are printed in
        # one particular Unit. Cite the exact source heading separately.
        facets=requested_facets(question)
        notes=[
            "**Phân biệt hai cách so sánh hơn:**",
            "- **Tính từ (comparative adjective):** so sánh đặc điểm của danh từ; S + be/linking verb + adjective-er hoặc more + adjective + than. Ví dụ: *taller, more careful*.",
            "- **Trạng từ (comparative adverb):** so sánh cách làm hành động; S + V + adverb-er hoặc more + adverb + than. Ví dụ: *faster, more carefully*.",
            "- **Quy tắc:** Tính từ ngắn thường thêm -er; nếu tận cùng -e thêm -r, phụ âm + y đổi thành -ier, một số từ ngắn gấp đôi phụ âm cuối (big → bigger). Tính từ dài thường dùng more. Trạng từ ngắn như fast, hard thường thêm -er; với trạng từ tận cùng -ly thường dùng more.",
        ]
        if facets["irregular"]:
            notes.append("- **Bất quy tắc:** Tính từ good → better, bad → worse, far → farther/further; trạng từ well → better, badly → worse, far → farther/further.")
        q=_compact_to_words(question)
        number={"one":1,"two":2,"three":3,"four":4,"five":5,"mot":1,"hai":2,"ba":3,"bon":4,"nam":5}
        count_match=re.search(r"\b(\d{1,2}|one|two|three|four|five|mot|hai|ba|bon|nam) (?:pairs?|cap)\b",q)
        requested=(int(count_match[1]) if count_match[1].isdigit() else number[count_match[1]]) if count_match else 3
        excluded=bool(re.search(r"\b(?:no|without|do not|don.t|khong|dung)\s+(?:(?:give|include|provide|show|cho|dua|them)\s+)?(?:any\s+)?(?:examples?|vi du)\b",q))
        if excluded:requested=0
        pairs=[
            ("Lan is faster than Mai.","Lan runs faster than Mai.",
             "Lan nhanh hơn Mai.","Lan chạy nhanh hơn Mai.",
             "Faster sau is mô tả Lan; faster sau runs bổ nghĩa cách Lan chạy."),
            ("Nam is more careful than Minh.","Nam works more carefully than Minh.",
             "Nam cẩn thận hơn Minh.","Nam làm việc cẩn thận hơn Minh.",
             "More careful sau is mô tả Nam; more carefully sau works bổ nghĩa cách Nam làm việc."),
            ("Her answer is better than mine.","She answers better than I do.",
             "Câu trả lời của cô ấy tốt hơn của tôi.","Cô ấy trả lời tốt hơn tôi.",
             "Better sau is là dạng so sánh của tính từ good; better sau answers là dạng so sánh của trạng từ well."),
        ]
        if requested:
            label={1:"Một",2:"Hai",3:"Ba"}.get(min(requested,len(pairs)),str(min(requested,len(pairs))))
            notes.append(f"- **{label} cặp ví dụ tự đặt (không trích sách):**")
        for i,(adj,adv,adj_vi,adv_vi,why) in enumerate(pairs[:requested],1):
            notes.append(f"  {i}. {adj} / {adv}")
            if facets["translation"]:notes.append(f"     - **Dịch:** {adj_vi} / {adv_vi}")
            if facets["reason"]:notes.append(f"     - **Vì sao:** {why}")
        if requested>len(pairs):notes.append(f"- Mình có {len(pairs)}/{requested} cặp minh họa đã kiểm tra.")
        if re.search(r"\b(?:common mistakes?|common errors?|loi thuong gap|loi hay gap)\b",_compact_to_words(question)):
            notes.append("- **Lỗi thường gặp:** Không dùng *more careful* để bổ nghĩa động từ hành động: She works more careful than me → She works more carefully than me. Không dùng *more faster* vì faster đã là dạng so sánh.")
        notes.append("**Đối chiếu bổ sung:** ngữ pháp chung; nguồn sách ghi bên dưới.")
        return notes
    # Other pairs: render the actual two concept definitions from the
    # pedagogical bank, without inventing source claims for unsupported terms.
    rows=[topics[x] for x in explicit[:3] if x in topics]
    if len(rows)<2:return []
    notes=["**Phân biệt các chủ điểm em hỏi (giải thích bổ sung):**"]
    for slug,_,title,definition,pattern,usage,example in rows:
        notes.extend([f"- **{title}:** {definition}",f"  - Cấu trúc: {pattern}",f"  - Cách dùng: {usage}",f"  - Ví dụ tự đặt: {example}"])
    notes.append("Chỉ chủ điểm có bằng chứng PDF trong phần nguồn được xác nhận thuộc Unit này; các ví dụ trên là minh họa tự đặt.")
    return notes


# Reviewed general-language pedagogy for an attested grammar heading;
# examples are explicitly authored practice, never printed book citations.
_EXAMPLE_SUPPLEMENTS={
    "wh_to_infinitive":("I don't know what to do.","We need to know where to meet.",
                         "She knows when to leave.","Please show me how to open the door."),
}
_COMMON_MISTAKES={
    "wh_to_infinitive":"Không giữ chủ ngữ và động từ tình thái của câu hỏi trực tiếp trong cụm từ để hỏi + to: I don't know what should I do → I don't know what to do.",
    "first_conditional_modals":"Không tự động thêm will vào mệnh đề if; dùng hiện tại đơn cho điều kiện có khả năng xảy ra.",
}

def _focused_facets(lines,slug,question,supplements=()):
    """Honor explicit example counts and exclusions for verified topic notes."""
    if _is_contrast(question):
        if re.search(r"\b(?:\d+|one|two|three|four|five|mot|hai|ba|bon|nam) (?:pairs?|cap)\b",_compact_to_words(question)):
            # The contrast renderer owns the requested paired examples; do not
            # also emit the unrelated topic's default single examples.
            return [line for line in lines if "**Ví dụ tự đặt:**" not in line]
        return lines
    q=unicodedata.normalize("NFD",question.casefold().replace("đ","d"))
    q="".join(c for c in q if unicodedata.category(c)!="Mn")
    number={"one":1,"two":2,"three":3,"four":4,"five":5,"mot":1,"hai":2,"ba":3,"bon":4,"nam":5}
    excluded=bool(re.search(r"\b(?:no|without|do not|don't|khong|dung)\s+(?:(?:give|include|provide|show|cho|dua|them)\s+)?(?:any\s+)?(?:examples?|vi du)\b",q))
    count=re.search(r"\b(\d{1,2}|one|two|three|four|five|mot|hai|ba|bon|nam)\s+(?:original\s+|self.made\s+|english\s+|new\s+|tu dat\s+)*(?:examples?|vi du)\b",q)
    original=next((t for t in TOPICS if t[0]==slug),None)
    translate=requested_facets(question)["translation"]
    if (excluded or count or translate) and original:
        result=[line for line in lines if "**Ví dụ tự đặt:**" not in line]
        if not excluded:
            samples=[x.strip() for x in re.split(r"(?<=[.!?])\s+(?:/\s*)?",original[-1]) if x.strip()]
            translated={}
            for obj in supplements:
                raw=str(obj.get("example_authored") or "")
                en,sep,vi=raw.partition(" — ")
                en=en.strip();vi=vi.strip()
                # Use only a complete, single English example from the verified
                # authored note. Its Vietnamese gloss is optional and separately
                # rendered only when explicitly requested.
                if (3<=len(en.split())<=35 and re.search(r"[.!?]$",en)
                        and not any(ord(ch)>127 and ch.isalpha() for ch in en)):
                    if en not in samples:samples.append(en)
                    if sep and vi:translated[en]=vi
            samples=list(dict.fromkeys([*samples,*_EXAMPLE_SUPPLEMENTS.get(slug,())]))
            if translate:samples.sort(key=lambda x:x not in translated)
            wanted=(int(count[1]) if count[1].isdigit() else number[count[1]]) if count else min(3,len(samples))
            result.append("  - **Ví dụ tự đặt (không trích sách):**")
            for k,val in enumerate(samples[:wanted],1):
                result.append(f"    {k}. {val}"+(" — "+translated[val] if translate and val in translated else ""))
            if len(samples)<wanted:result.append(f"    Mình mới có {len(samples)}/{wanted} ví dụ phù hợp đã kiểm tra.")
            if translate and any(val not in translated for val in samples[:wanted]):
                result.append("    Mình chưa có bản dịch đã đối chiếu cho tất cả các ví dụ trên.")
    else:result=list(lines)
    if re.search(r"\b(?:common mistakes?|common errors?|loi thuong gap|loi hay gap)\b",q):
        mistake=next((x.get("common_mistake_vi") for x in supplements if x.get("common_mistake_vi")),None) or _COMMON_MISTAKES.get(slug)
        if mistake:result.append("  - **Lỗi thường gặp:** "+mistake)
        elif original:result.append("  - **Lưu ý để tránh nhầm:** "+original[-2])
    return result


def _physical_topic_proofs(profile, pages, slugs, reader):
    """Prefer a matching physical Grammar heading over only the syllabus.

    For a continuation page require a Remember marker, plus an exact
    recognized topic heading. Never add a claim merely by page proximity.
    """
    from .source_grammar_printed_enrichment_v1 import read_verified_enrichment
    try:
        enrichment = read_verified_enrichment(profile, reader=reader)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if enrichment is None:
        return []
    _, anchors = enrichment
    grammar_pages = {int(heading['page']) for heading, _ in anchors}
    aliases = {_compact(alias) for slug, signals, *_ in TOPICS for alias in signals if slug in slugs}
    matched = []
    for page in sorted(grammar_pages | {p+1 for p in grammar_pages}):
        entries = [row for _, row in pages.get(page, ())]
        if page not in grammar_pages and not any(_compact(str(row.get('label', ''))) == 'remember' for row in entries):
            continue
        for row in entries:
            if _compact(str(row.get('label',''))) in aliases:
                matched.append(row)
    return matched


def lookup(question, *, grade, unit, volume=None, graph=None, reader=None):
    from .source_grammar_composed_v1 import match as composed_match, lookup as composed_lookup
    if composed_match(question):
        return composed_lookup(question,grade=grade,unit=unit,volume=volume,graph=graph,reader=reader)
    slug=concept(question)
    if slug is None or grade is None or unit is None:return None
    reader=reader or KBDataReader()
    for vol in ([volume] if volume is not None else [1,2]):
        try:src=reader.registered_source(int(grade),int(vol))
        except (OSError,ValueError):continue
        source_graph="urn:alphamini:kb-v3:source:"+src.source_sha256
        if graph and graph!=source_graph:continue
        profile_path=reader.profiles_root/src.source_sha256/f"unit-{int(unit):02}.json"
        if not profile_path.is_file():continue
        profile=json.loads(profile_path.read_text("utf8"))
        if profile.get("source_graph")!=source_graph:continue
        first,last=profile["pdf_pages"]["start"],profile["pdf_pages"]["exclusive_end"]
        rows=[]
        for pg in reader._dataset(src)["pages"]:
            page=int(pg["page_number"])
            if not first<=page<last:continue
            for b in pg.get("blocks",[]):
                if not b.get("normalized_text") or not b.get("block_id"):continue
                rows.append(dict(graph=source_graph,grade=str(grade),volume=str(vol),
                   unit_number=str(unit),page=str(page),block=b["block_id"],
                   label=b["normalized_text"],kind=b.get("content_type"),
                   source_type="verified_source_block"))
        outline,_=extract_printed_outline(profile,rows,reader=reader)
        pages=_verified_pages(profile,rows,reader)
        # If a contrast explicitly names two grammar concepts, select
        # whichever one(s) the actual Unit supports rather than preferring
        # the longest text phrase. A second explanation remains clearly
        # marked as general instruction when its printed source is absent.
        requested=concepts(question)
        supported=[]
        lines=[]
        proof=[]
        # Narrow requests need the existing structured, source-verified authored
        # notes too, but only their requested facets, not an entire lesson dump.
        has_explicit_facets=bool(requested_facets(question)["translation"] or re.search(
            r"\b(?:\d+|one|two|three|four|five|một|hai|ba|bốn|năm)\s+(?:original\s+|english\s+|new\s+)*(?:examples?|ví dụ)\b|\b(?:common mistakes?|common errors?|lỗi thường gặp)\b",question,re.I))
        supplemental=[]
        if has_explicit_facets and not _is_contrast(question):
            try:
                from .source_secondary_pedagogy_v1 import verify_secondary_pedagogy
                supplemental=verify_secondary_pedagogy(profile,reader=reader) or []
            except (OSError,ValueError,KeyError,TypeError):pass
        topic_titles={x[0]:x[2] for x in TOPICS}
        for requested_slug in requested:
            part,verified=grammar_teaching_notes(outline.get("grammar"),pages=pages,only_slug=requested_slug)
            if part and verified:
                supported.append(requested_slug)
                extra=[(obj,refs) for obj,refs in supplemental if obj.get("topic_title")==topic_titles.get(requested_slug)]
                lines.extend(_focused_facets(part,requested_slug,question,[obj for obj,_ in extra]))
                proof.extend(verified)
                proof.extend(ref for _,refs in extra for ref in refs)
        if lines and proof:
            slug=supported[0]
            proof.extend(_physical_topic_proofs(profile, pages, supported, reader))
            # Enrichment answers from the persistent source-linked AI notes,
            # not a fresh weak model guess. Preserve explicit contrast,
            # quiz, quantity and exclusion contracts instead of adding examples.
            folded=unicodedata.normalize("NFD",question.casefold().replace("đ","d"))
            folded="".join(c for c in folded if unicodedata.category(c)!="Mn")
            narrow=bool(re.search(r"\b(?:khong|dung|chi|only|without|no|do not|don't|\d+\s+(?:vi du|examples?|cap)|(?:one|two|three|four|five|mot|hai|ba|bon|nam)\s+(?:vi du|examples?|cap))\b",folded))
            if not narrow and not _is_contrast(question) and not requested_facets(question)["cloze"]:
                from .source_secondary_pedagogy_v1 import render_secondary_pedagogy
                topic_titles={x[0]:x[2] for x in TOPICS}
                for supported_slug in supported:
                    extra, refs=render_secondary_pedagogy(profile,folded,topic_title=topic_titles.get(supported_slug))
                    lines.extend(extra)
                    proof.extend(refs)
            proof=list({(x["graph"],str(x["page"]),x["block"]):x for x in proof}.values())
            contrast=_contrast_notes(question,supported,slug)
            return {"answer":"\n".join([
                f"**Ngữ pháp Unit {unit} lớp {grade}:**",*lines,*contrast,
                "**Nguồn chủ điểm:** Global Success, PDF trang "+
                 ", ".join(sorted({str(x["page"]) for x in proof},key=int))+
                 ". Công thức giải thích và ví dụ tự đặt."
            ]),"proofs":proof,"grade":int(grade),"unit":int(unit),
              "volume":int(vol),"graph":source_graph,"slug":slug}
    return None
from pathlib import Path
import json

def lookup_any(question, *, grade=None, unit=None, graph=None):
    """Unrestricted all-grades or one-grade concept lookup.

    Use a derived index only to find CANDIDATE source units; lookup() must
    still recheck exact original PDF SHA/SourceBlocks before any answer.
    """
    from .source_grammar_composed_v1 import match as composed_match, lookup as composed_lookup
    if composed_match(question):
        return composed_lookup(question,grade=grade,unit=unit,graph=graph)
    requested=concepts(question)
    if not requested:return None
    if grade is not None and unit is not None:
        return lookup(question,grade=grade,unit=unit,graph=graph)
    titles={r[0]:r[2] for r in TOPICS}
    title_order=[titles[x] for x in requested if x in titles]
    if not title_order:return None
    path=Path(__file__).resolve().parents[2]/'data/derived/grammar_source_bound_teaching_20261221.jsonl'
    if not path.is_file():return None
    try:
        items=[json.loads(line) for line in path.read_text(encoding='utf8').splitlines() if line.strip()]
    except (OSError,ValueError):
        return None
    attempted=set()
    for title in title_order:
        for item in items:
            if item.get('coverage_status')!='GRAMMAR_EXPLAINED':
                continue
            if grade is not None and item['grade']!=int(grade):continue
            if unit is not None and item['unit']!=int(unit):continue
            if graph and item['source_graph']!=graph:continue
            if title not in item['knowledge_text']:continue
            key=(item['grade'],item['unit'],item['volume'])
            if key in attempted:continue
            attempted.add(key)
            verified=lookup(question,grade=item['grade'],unit=item['unit'],
                            volume=item['volume'],graph=graph)
            if verified:return verified
    return None
