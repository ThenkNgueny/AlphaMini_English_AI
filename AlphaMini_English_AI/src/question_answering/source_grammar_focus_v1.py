"""Focused grammar question: only verified printed Unit headings are eligible."""
from __future__ import annotations
from pathlib import Path
import json
from .source_grammar_teaching_v1 import _compact, grammar_teaching_notes, TOPICS
from .source_unit_study_summary_v2 import extract_printed_outline
from .source_unit_core_learning_v4 import _verified_pages
from src.rag.kb_adapter import KBDataReader

def concept(question):
    q=_compact(question)
    if not any(x in q for x in ("lagi","giaithich","cautruc","congthuc","vidu","cachdung","explain","whatis")):
        return None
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
    for slug, _, title, *_ in TOPICS:
        label=title.split(" (")[0].split(" —")[0]
        term=_compact(label)
        if len(term)>=7 and term in q:
            matching.append((len(term),slug))
        english=title.partition("(")[2].partition(")")[0]
        english_key=_compact(english)
        if len(english_key)>=9 and english_key in q:
            matching.append((len(english_key),slug))
    if not matching:return None
    maximum=max(size for size,_ in matching)
    preferred={slug for size,slug in matching if size==maximum}
    return next(iter(preferred)) if len(preferred)==1 else None

def lookup(question, *, grade, unit, volume=None, graph=None, reader=None):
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
        lines,proof=grammar_teaching_notes(outline.get("grammar"),pages=pages,only_slug=slug)
        if lines and proof:
            return {"answer":"\n".join([
                f"**Ngữ pháp Unit {unit} lớp {grade}:**",*lines,
                "**Nguồn chủ điểm:** Global Success, PDF trang "+
                 ", ".join(sorted({str(x["page"]) for x in proof},key=int))+
                 ". Ví dụ minh họa là câu tự đặt, không phải nguyên văn sách."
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
    slug=concept(question)
    if slug is None:return None
    if grade is not None and unit is not None:
        return lookup(question,grade=grade,unit=unit,graph=graph)
    title=next((r[2] for r in TOPICS if r[0]==slug),None)
    if not title:return None
    path=Path(__file__).resolve().parents[2]/'data/derived/grammar_source_bound_teaching_20261221.jsonl'
    if not path.is_file():return None
    for line in path.read_text(encoding='utf8').splitlines():
        item=json.loads(line)
        if item.get('coverage_status')!='GRAMMAR_EXPLAINED':
            continue
        if grade is not None and item['grade']!=int(grade):continue
        if unit is not None and item['unit']!=int(unit):continue
        if graph and item['source_graph']!=graph:continue
        if title not in item['knowledge_text']:continue
        verified=lookup(question,grade=item['grade'],unit=item['unit'],
                        volume=item['volume'],graph=graph)
        if verified:return verified
    return None
