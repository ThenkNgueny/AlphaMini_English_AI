"""Bounded model-assisted normalization shared by native KB and RAG.

Existing exact source routes are authoritative. The local model proposes
only a typed operation and literal slots for unresolved simple questions.
No free-form rewrite, SPARQL, source URI or answer from the model is executed.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import json
import re
import time
import unicodedata
from urllib.request import Request, urlopen

from .entity_linker import link_entities
from .local_llm_v3 import _config
from .lexical_intent_v3 import normalize_question

_TERM = re.compile(r"[A-Za-z][A-Za-z -]{0,39}\Z")
_REFERENCE = re.compile(r"\b(?:từ này|từ đó|từ ấy|tu nay|tu do|this word|that word)\b",re.I)
_COMPLEX = re.compile(r"\b(?:so sánh|compare|tất cả|toàn bộ|all|each|mỗi|đồng thời|"
                      r"bài tập|exercise|review|ngữ pháp|grammar|dialogue|hội thoại|"
                      r"trang|page|lesson|track|audio|listening|nghe|đọc hiểu|"
                      r"ngoại trừ|except|không phải|thay vì|instead|không chứa|without|"
                      r"bắt đầu|kết thúc|và|and|hoặc|or|sau đó|then)\b",re.I)
_SOURCE = re.compile(r"\b(?:lấy|lay|tìm|tim|trích|trich|nguyên văn|nguyen van|"
                     r"có nguồn|co nguon|find|retrieve|extract|verbatim|from the book|"
                     r"trong sách|từ sách|thuộc sách|trong unit|trong bài)\b",re.I)
_WORD_COUNTS={"một":1,"mot":1,"hai":2,"ba":3,"bốn":4,"bon":4,"tư":4,
              "năm":5,"nam":5,"sáu":6,"sau":6,"bảy":7,"bay":7,"tám":8,"tam":8,
              "chín":9,"chin":9,"mười":10,"muoi":10,"vài":3,"vai":3,
              "one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,
              "eight":8,"nine":9,"ten":10,"a few":3}
_COUNT = re.compile(r"\b(\d{1,3}|"+ "|".join(_WORD_COUNTS)+r")\s+(?:câu|cau|ví dụ|vi du|examples?|sentences?)\b",re.I)
_ORDINAL = re.compile(r"\b(?:unit|bài(?: học)?(?: thứ| số)?|bai(?: hoc)?(?: thu| so)?)\s*(\d{1,3})\b",re.I)
_EXAMPLES = re.compile(r"\b(?:ví dụ|vi du|câu|cau|examples?|sentences?|dùng|dung|sử dụng|su dung|use|usage)\b",re.I)
_MEANING = re.compile(r"\b(?:nghĩa|nghia|là sao|la sao|là gì|la gi|meaning|mean|definition)\b",re.I)
_IPA = re.compile(r"\b(?:ipa|phát âm|phat am|phiên âm|phien am|pronunciation|pronounce)\b",re.I)
_UNIT = re.compile(r"\b(?:nội dung|noi dung|nói về|noi ve|chủ đề|chu de|học gì|hoc gi|about|overview|unit|bài|bai)\b",re.I)
_INVALID_SCOPE = re.compile(r"\b(?:lớp|lop|grade|class|tập|tap|volume|quyển|quyen|unit|bài(?: thứ| số)?|bai(?: thu| so)?)\s*(\d{1,4})\b",re.I)

@dataclass(frozen=True)
class TurnPlan:
    query: str
    route: str
    called: bool = False
    used: bool = False
    reason: str = ""
    task: str | None = None
    term: str | None = None
    quantity: int | None = None
    grade: int | None = None
    volume: int | None = None
    unit: int | None = None
    duration_ms: int = 0

    def trace(self):
        return asdict(self)


def _referent(context):
    # Only restored, source-backed single referents from the same session.
    if getattr(context,"lexical_batch",None) and len(context.lexical_batch)>1:
        return None
    term=getattr(context,"lexical_term",None)
    if isinstance(term,str) and _TERM.fullmatch(term):
        return term.casefold()
    if getattr(context,"sentence_last_mode",None)=="named":
        terms={str(r.get("word","")).casefold() for r in context.sentence_last_rows
               if r.get("graph") and r.get("block") and r.get("sentence_origin")=="source_pdf"}
        if len(terms)==1:
            term=next(iter(terms))
            if _TERM.fullmatch(term):return term
    return None


def _propose(question):
    prompt=(
        'Convert the question to JSON slots. task=examples if asks how to use a word or example sentences, '
        'meaning if asks definition, unit if asks about a numbered textbook lesson, ipa if asks pronunciation, unknown otherwise.\n'
        'Examples:\n'
        '"từ book dùng thế nào" -> {"task":"examples","term":"book","number":0}\n'
        '"apple là sao" -> {"task":"meaning","term":"apple","number":0}\n'
        '"bài thứ 2 sách lớp 5 nói gì" -> {"task":"unit","term":"","number":2}\n'
        '"cách phát âm từ house" -> {"task":"ipa","term":"house","number":0}\n'
        '"cho vài ví dụ dùng chữ green" -> {"task":"examples","term":"green","number":3}\n'
        'Question: '+question
    )
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        schema={"type":"object","additionalProperties":False,
                "properties":{"task":{"type":"string","enum":["examples","meaning","unit","ipa","unknown"]},
                              "term":{"type":"string"},"number":{"type":"integer"}},
                "required":["task","term","number"]}
        return cloud_provider.generate_json(
            [{"role":"system","content":"Select only intent and literal slots already in the user query. Never invent a word, book or number. JSON only."},
             {"role":"user","content":prompt}],schema,timeout=8,tokens=150)
    model,endpoint,ctx,_,timeout=_config()
    body={"model":model,"stream":False,"format":"json","think":False,"keep_alive":"5m",
          "options":{"temperature":0,"num_ctx":min(ctx,2048),"num_predict":100},
          "messages":[{"role":"user","content":prompt}]}
    req=Request(endpoint,data=json.dumps(body,ensure_ascii=False).encode("utf8"),
                headers={"Content-Type":"application/json"},method="POST")
    with urlopen(req,timeout=min(timeout,8)) as f:raw=f.read(32769)
    if len(raw)>32768:raise ValueError("planner_response_too_large")
    return json.loads(json.loads(raw)["message"]["content"])


def plan_turn(question, context, *, enabled, inference=None):
    from .source_sentence_batch_v3 import parse_sentence_request, explicitly_creative
    from .source_multigrade_unit_titles_v3 import parse_multigrade_unit_titles
    from .source_unit_title_v3 import parse_unit_title_request, explicit_unit_scope_errors
    from .question_understanding_v3 import analyze_question
    from .vocabulary_sequence_v3 import parse_vocabulary_request
    start=time.monotonic()
    q=normalize_question(question)
    e=link_entities(q)
    def result(query=question,route="deterministic",**kw):
        slots={"grade":e.grades[0] if len(e.grades)==1 else None,
               "volume":e.volumes[0] if len(e.volumes)==1 else None,
               "unit":e.units[0] if len(e.units)==1 else None}
        slots.update(kw)
        return TurnPlan(query,route,duration_ms=round((time.monotonic()-start)*1000),**slots)
    if not enabled:return result(reason="model_disabled")
    if not q or len(q)>400:return result(reason="outside_bounded_length")
    if parse_multigrade_unit_titles(q) is not None:return result(reason="exact_unit_set")
    sentence=parse_sentence_request(q,context)
    # Explicit one-word reference, never infer a fresh word or scope.
    # Restrict rewriting to a pure sentence request: no other conditions lost.
    ref=_referent(context)
    if ref and _REFERENCE.search(q) and not _COMPLEX.search(q) and not e.pages and not e.lessons:
        rewritten=_REFERENCE.sub('từ "'+ref+'"',q)
        parsed=parse_sentence_request(rewritten,None)
        if parsed and parsed.mode=="named" and parsed.target_word==ref:
            return result(rewritten,"verified_context",used=True,reason="single_source_referent",
                          task="examples",term=ref,quantity=parsed.count if parsed.count_explicit else None)
        b=analyze_question(rewritten,previous_lexical_term=None)
        if not b.issue and b.intent.intent in ("GET_WORD_MEANING","GET_WORD_PRONUNCIATION"):
            return result(rewritten,"verified_context",used=True,reason="single_source_referent",term=ref)
    if sentence is not None:return result(reason="exact_sentence_route")
    if parse_vocabulary_request(q,context) is not None:return result(reason="exact_vocabulary_route")
    unit=parse_unit_title_request(q)
    if unit is not None and unit.unit_number is not None:return result(reason="exact_unit")
    basic=analyze_question(q,previous_lexical_term=getattr(context,"lexical_term",None))
    if not basic.issue and basic.intent.intent!="GET_WORD_USAGE":
        return result(reason="established_source_route")
    if _COMPLEX.search(q) or e.all_requested or e.pages or e.lessons or len(e.grades)>1 or len(e.volumes)>1 or len(e.units)>1:
        return result(reason="preserve_complex_scope")
    if explicit_unit_scope_errors(q):
        return result(reason="invalid_explicit_scope")
    if not any(p.search(q) for p in (_EXAMPLES,_MEANING,_IPA,_UNIT)):
        return result(reason="not_supported_by_bounded_planner")
    try:
        raw=(inference or _propose)(q)
        if not isinstance(raw,dict) or set(raw)!={"task","term","number"}:
            raise ValueError("invalid_plan_shape")
        task,term,n=raw["task"],raw["term"],raw["number"]
        if task not in ("meaning","examples","unit","ipa") or type(n) is not int or not 0<=n<=30:
            raise ValueError("unsupported_plan")
        grade=e.grades[0] if e.grades else None
        volume=e.volumes[0] if e.volumes else None
        u=e.units[0] if e.units else None
        suffix=(f" lớp {grade}" if grade else "")+(f" tập {volume}" if volume else "")
        if task=="unit":
            nums={int(m.group(1)) for m in _ORDINAL.finditer(q)}
            if len(nums)!=1 or n not in nums or not 1<=n<=30 or not grade or not _UNIT.search(q):
                raise ValueError("unanchored_unit")
            if _EXAMPLES.search(q) or _IPA.search(q) or _MEANING.search(q):
                raise ValueError("conflicting_unit_intent")
            query=f"Unit {n}{suffix}"
            return result(query,"model_validated",called=True,used=True,task=task,unit=n,
                          reason="anchored_number_and_book")
        if not isinstance(term,str):raise ValueError("invalid_term")
        term=" ".join(term.casefold().split())
        if not _TERM.fullmatch(term) or not re.search(r"(?<![\w-])"+re.escape(term)+r"(?![\w-])",q,re.I):
            raise ValueError("unanchored_term")
        # Don't let a model select one member of a list or rewrite unrelated
        # literal fragments. Quoted targets must match exactly.
        quoted=re.findall(r'["\u201c]([^"\u201d]+)["\u201d]',q)
        if quoted and (len(quoted)!=1 or " ".join(quoted[0].casefold().split())!=term):
            raise ValueError("quoted_target_conflict")
        if task=="meaning" and (not _MEANING.search(q) or _IPA.search(q) or _EXAMPLES.search(q)):
            raise ValueError("conflicting_meaning_intent")
        if task=="ipa" and (not _IPA.search(q) or _MEANING.search(q) or _EXAMPLES.search(q)):
            raise ValueError("conflicting_ipa_intent")
        if task=="examples" and (not _EXAMPLES.search(q) or _IPA.search(q) or _MEANING.search(q)):
            raise ValueError("conflicting_example_intent")
        if u:suffix=f" trong Unit {u}"+suffix
        if task=="examples":
            amounts={int(x) if x.isdigit() else _WORD_COUNTS[x.casefold()] for x in _COUNT.findall(q)}
            if len(amounts)>1:raise ValueError("conflicting_count")
            count=next(iter(amounts)) if amounts else None
            if count is not None and (not 1<=count<=20 or n not in (0,count)):
                raise ValueError("unanchored_count")
            # A model may normalize the operation, but cannot authorize
            # creation or invent a user-requested quantity.
            creative=explicitly_creative(q) and not _SOURCE.search(q) and not u
            verb="Đặt" if creative else "Lấy"
            amount=f"{count} " if count is not None else ""
            query=f'{verb} {amount}câu với từ "{term}"{suffix}'
            check=parse_sentence_request(query,None)
            if not check or check.mode!="named" or check.target_word!=term or (count is not None and check.count!=count):
                raise ValueError("canonical_sentence_contract")
            return result(query,"model_validated",called=True,used=True,task=task,term=term,
                          quantity=count,reason="anchored_lexical_request")
        # Word lookup routes cannot safely drop Unit or unspecified numbers.
        if u or n!=0:raise ValueError("unsupported_word_scope")
        query=f'{"Nghĩa" if task=="meaning" else "IPA"} của từ "{term}"{suffix}'
        check=analyze_question(query,previous_lexical_term=None)
        expected="GET_WORD_MEANING" if task=="meaning" else "GET_WORD_PRONUNCIATION"
        if check.issue or check.intent.intent!=expected:
            raise ValueError("canonical_lexical_contract")
        return result(query,"model_validated",called=True,used=True,task=task,term=term,
                      reason="anchored_lexical_request")
    except (OSError,TimeoutError,ValueError,KeyError,TypeError) as exc:
        return result(route="model_rejected",called=True,reason=str(exc)[:100])
