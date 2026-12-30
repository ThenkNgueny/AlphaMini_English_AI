"""Compositional, source-backed multi-grade vocabulary + per-word examples.

A request can specify independent quotas for the number of GRADES, the
number of WORDS per grade and EXAMPLES per word, plus meaning/IPA/source
facets. These quantities must never be forced equal.

The output never fills missing evidence from a different grade/book, never
invents textbook sentences, meanings, IPA or Vietnamese translations.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata
from typing import Any

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_glossary_v3 import (
    GlossaryRow, glossary_rows_for_term, _visually_checked_overrides,
    _source_example_translations, _load_physical_dataset_cached,
)
from .source_sentence_fallback_v3 import verified_sentence_spans
from .source_sentence_quality_v3 import sentence_term_usage_score
from .vocabulary_sequence_v3 import (
    _selected_vocab_sources, _word_row, _normal, _HEAD,
)

# Hard safety limits are about RESOURCE usage, not semantic equality.
MAX_GRADES = 12
MAX_WORDS_PER_GRADE = 8
MAX_SENTENCES_PER_WORD = 5
MAX_TOTAL_WORDS = 48
MAX_SOURCE_KEYS_PER_QUERY = 160
GRAPH_RE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
BLOCK_RE = re.compile(r"d[0-9a-z-]{10,100}\Z")

_NUM_WORD = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5,
             "sau": 6, "bay": 7, "tam": 8, "chin": 9, "muoi": 10}
_QUANTITY = r"(?:\d{1,3}|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi)"
_WORD_NOUN = r"(?:tu\s+vung|tu\s+moi|tu|words?|vocabulary\s+words?)"
_SENT_NOUN = r"(?:cau(?:\s+vi\s+du)?|vi\s+du|sentences?|examples?)"


def _fold(value: str) -> str:
    s = unicodedata.normalize("NFD", value.casefold())
    return "".join(x for x in s if unicodedata.category(x) != "Mn").replace("đ", "d")


def _number(value: str) -> int:
    return int(value) if value.isdigit() else _NUM_WORD[value]


@dataclass(frozen=True)
class MultiGradeVocabRequest:
    grades: tuple[int, ...]
    words_per_grade: int
    examples_per_word: int
    include_meaning: bool
    include_ipa: bool
    include_vi_example_translation: bool
    include_source: bool
    quota_valid: bool = True
    compact_examples: bool = False
    volume: int | None = None
    include_technical_source: bool = False

    @property
    def expected_words(self) -> int:
        return len(self.grades) * self.words_per_grade

    @property
    def expected_sentences(self) -> int:
        return self.expected_words * self.examples_per_word


def parse_multigrade_vocab_request(question: str) -> MultiGradeVocabRequest | None:
    """Parse a small *conjunctive* query rather than a flat intent label.

    Ex.: '12 lớp mỗi lớp 3 từ vựng, nghĩa, IPA, 2 câu có từ đó'.
    Quotas are captured from different grammatical anchors: grade, word,
    sentence. Numbers in final totals (36 words/72 sentences) do not override
    the per-grade and per-word quantities.
    """
    raw = " ".join((question or "").split())
    if not raw or len(raw) > 6000:
        return None
    text = _fold(re.sub(r"[*_`#]", "", raw))
    if not re.search(r"\b(?:tu\s+vung|vocabulary|words?|tu\s+moi)\b", text):
        return None
    if not re.search(r"\b(?:lop|grades?|khoi)\b", text):
        return None
    grade_range = re.search(
        r"\b(?:tu\s+)?(?:lop|grade)\s*(1[0-2]|[1-9])"
        r"\s*(?:den|toi|-)\s*(?:(?:lop|grade)\s*)?(1[0-2]|[1-9])\b",
        text,
    )
    grade_count = re.search(
        r"\b(?P<num>\d{1,2})\s*(?:lop|grades?)\b",text,
    )
    if grade_range:
        a, b = int(grade_range.group(1)), int(grade_range.group(2))
        grades = tuple(range(a,b+1)) if a <= b else ()
    elif grade_count and int(grade_count.group("num")) in (5, 12):
        grades = tuple(range(1,int(grade_count.group("num"))+1))
    elif re.search(r"\b(?:tat\s+ca|toan\s+bo)\s+(?:12\s+)?(?:lop|grades?)",text):
        grades = tuple(range(1,13))
    elif re.search(r"\b(?:moi|tung|each|every|per)\s+(?:lop|grade)\b", text):
        # A number after 'moi lop' is a word quota, not a grade number.
        grades = tuple(range(1, MAX_GRADES + 1))
    else:
        # A *single* grade can still contain independent requests:
        # "Lớp 7 lấy 3 từ, IPA, nghĩa và 2 câu cho mỗi từ".
        # Do not hijack ordinary single-facet GET_VOCAB requests.
        one = re.search(r"\b(?:lop|grade)\s*(1[0-2]|[1-9])\b",text)
        if (not one or
            not re.search(
                rf"\b{_QUANTITY}\s+{_WORD_NOUN}\b",text) or
            not re.search(r"\b(?:cau|sentences?|examples?)\b",text)):
            return None
        grades = (int(one.group(1)),)
    if not grades:
        return None

    # "mỗi lớp lấy 3 từ" / "với mỗi lớp, chọn 3 từ" / "each grade 3 words".
    group = re.search(
        rf"\b(?:moi|tung|each|per)\s+(?:lop|grade)\b"
        rf"[^.!?;]{{0,100}}?\b(?P<n>{_QUANTITY})\s+{_WORD_NOUN}\b",
        text,
    )
    if group is None:
        group = re.search(
            rf"\b(?P<n>{_QUANTITY})\s+{_WORD_NOUN}\b"
            r"\s*(?:cho|trong|per|moi)\s+(?:moi\s+)?(?:lop|grade)\b",
            text,
        )
    if group is None and len(grades) == 1:
        # A selected single grade does not need "mỗi lớp" to bind its
        # vocabulary quota. Only the word amount, not the grade number.
        group = re.search(
            rf"\b(?P<n>{_QUANTITY})\s+{_WORD_NOUN}\b",text)
    if group is None:
        return None
    words_per_grade = _number(group.group("n"))

    # A number immediately adjacent to "câu" counts examples *per word*
    # only when this is a combined vocabulary+usage request. Distinguish
    # "72 câu tổng cộng" from "2 câu có từ đó" or "Hai câu ví dụ".
    patterns = (
        rf"\b(?P<n>{_QUANTITY})\s+{_SENT_NOUN}\b"
        rf"[^.!?;]{{0,65}}?\b(?:for|per)\s+(?:each|every)\s+{_WORD_NOUN}\b",
        rf"\b(?:moi|tung|each|per)\s+{_WORD_NOUN}\b"
        rf"[^.!?;]{{0,75}}?\b(?P<n>{_QUANTITY})\s+{_SENT_NOUN}\b",
        rf"\b(?P<n>{_QUANTITY})\s+{_SENT_NOUN}\b"
        rf"[^.!?;]{{0,60}}?\b(?:co|chua|dung|su\s+dung)\s+"
        r"(?:chinh\s+)?(?:tu\s+)?(?:do|nay|tren|vung)\b",
        rf"\b(?P<n>{_QUANTITY})\s+{_SENT_NOUN}\b"
        rf"[^.!?;]{{0,35}}?\b(?:cho|voi)\s+(?:moi|tung|each)\s+{_WORD_NOUN}\b",
        rf"\b(?:hai|mot|ba|\d{{1,2}})\s+cau\s+vi\s+du\b",
    )
    per_word = 0
    for pat in patterns:
        found = re.search(pat,text)
        if found is not None:
            amount = found.groupdict().get("n")
            if amount is None:
                amount = found.group(0).split()[0]
            per_word = _number(amount)
            break
    # A short compound utterance with unambiguous word and example counts:
    # "3 từ vựng, có nghĩa, IPA và 2 câu có từ đó".
    if not per_word:
        found = re.search(
            rf"\b(?P<n>{_QUANTITY})\s+{_SENT_NOUN}\b",text,
        )
        if found and re.search(r"\b(?:tu\s+do|tu\s+nay|tu\s+tren)\b",text):
            per_word = _number(found.group("n"))
    if not per_word and re.search(r"\b(?:cau\s+vi\s+du|example\s+sentences?)\b",text):
        # A translation/dictionary request mentioning examples but with no
        # per-word quota: default one per word, not 'number of words'.
        per_word = 1

    compose = re.search(
        rf"\b(?:dat|viet|tao|make|write|give)\s+(?:(?P<n>{_QUANTITY})\s+)?"
        r"(?:cau(?:\s+vi\s+du)?|example\s+sentences?|sentences?)"
        r"(?:\s+(?:tieng\s+anh|mau))?"
        r"(?=\s+(?:voi|cho|dung|su\s+dung|co|chua|with|for|using|containing)\b|[.?!,;]*$)",
        text,
    )
    volume = None
    single_grade_examples = len(grades) == 1 and bool(compose or per_word)
    if single_grade_examples:
        entity_scope = link_entities(raw)
        # Do not turn a Unit/page/lesson-locked request into grade-wide
        # retrieval, even if the phrase "đặt câu" also matches.
        if entity_scope.units or entity_scope.pages or entity_scope.lessons or len(entity_scope.volumes) > 1:
            return None
        volume = entity_scope.volumes[0] if entity_scope.volumes else None
        if not per_word and compose:
            per_word = _number(compose["n"]) if compose["n"] else 1
    return MultiGradeVocabRequest(
        grades=grades,
        words_per_grade=words_per_grade,
        examples_per_word=per_word,
        compact_examples=single_grade_examples,
        volume=volume,
        include_meaning=bool(re.search(r"\b(?:nghia|meaning|dich\s+nghia)\b",text)),
        include_ipa=bool(re.search(r"\b(?:ipa|phien\s+am|phat\s+am|pronunciations?|pronounciation)\b",text)),
        include_vi_example_translation=bool(re.search(
            r"\b(?:ban\s+dich|dich\s+tieng\s+viet|dich\s+nghia\s+cua\s+(?:tung\s+)?cau|"
            r"dich\s+cua\s+(?:tung\s+)?cau|translate\s+(?:each|every)\s+sentence|"
            r"kem\s+(?:ban\s+)?dich\s+tieng\s+viet)\b",text)),
        include_source=bool(re.search(r"\b(?:nguon|pdf|trang|source|source\s*blocks?|unit|graph)\b",text)),
        include_technical_source=bool(re.search(
            r"\b(?:source\s*blocks?|block\s*id|id\s+khoi\s+nguon|ma\s+khoi\s+nguon|graph(?:\s+iri)?|sha(?:-?256)?)\b",text)),
        quota_valid=bool(
            1 <= len(grades) <= MAX_GRADES
            and 1 <= words_per_grade <= MAX_WORDS_PER_GRADE
            and 0 <= per_word <= MAX_SENTENCES_PER_WORD
            and len(grades)*words_per_grade <= MAX_TOTAL_WORDS
        ),
    )


@lru_cache(maxsize=32)
def _corpus_book_cached(dataset_path: str, source_sha: str, mtime_ns: int,
                        size: int, grade: int, volume: int):
    """Load only SHA-addressed immutable PDF text, with stable provenance."""
    data = _load_physical_dataset_cached(dataset_path,source_sha,mtime_ns,size)
    rows = glossary_rows_for_term(data,None,grade=grade,volume=volume)
    # Use actual physical page ranges from source-verified Unit profiles.
    units: dict[int, str] = {}
    path = Path("data/working/unit_profiles_v1")/source_sha
    for p in sorted(path.glob("unit-*.json")):
        try:
            info = json.loads(p.read_text("utf8"))
            if info.get("source_graph") != "urn:alphamini:kb-v3:source:"+source_sha:
                continue
            start = int(info["pdf_pages"]["start"])
            end = min(int(info["pdf_pages"]["exclusive_end"]),
                      int(info["pdf_pages"]["last_with_text"])+1)
            number = int(info["unit"])
            for page in range(start,end):
                if page in units:
                    raise ValueError("Overlapping physically verified Unit ranges")
                units[page] = str(number)
        except (ValueError,KeyError,TypeError) as exc:
            raise ValueError("Invalid source Unit profile "+str(p)) from exc
    examples = []
    allowed = {"example_sentence","dialogue","sentence_pattern",
               "other","grammar","exercise"}
    for page in data.get("pages",[]):
        for block in page.get("blocks") or []:
            if block.get("content_type") not in allowed:
                continue
            raw = str(block.get("normalized_text") or "").strip()
            if not raw or not 7 <= len(raw) <= 700:
                continue
            block_id = str(block.get("block_id") or "")
            if not BLOCK_RE.fullmatch(block_id):
                continue
            examples.append((int(page["page_number"]),block_id,raw,
                             units.get(int(page["page_number"]),""),
                             str(block.get("content_type") or "")))
    return tuple(rows),tuple(examples)


def _books_by_grade(service, wanted_grades: tuple[int,...], *, reader=None, selected_graph=None):
    if reader is None:
        sources = _selected_vocab_sources(service)
    else:
        from src.ingestion.grade_collections import ALL_VOLUMES
        sources=[]
        for grade in wanted_grades:
            for volume in ALL_VOLUMES[grade]:
                try:
                    registered=reader.registered_source(grade,volume)
                except (OSError, ValueError, LookupError):
                    continue
                graph="urn:alphamini:kb-v3:source:"+registered.source_sha256
                if selected_graph and graph!=selected_graph:
                    continue
                sources.append((graph,grade,volume))
    grouped = defaultdict(list)
    for graph,grade,volume in sources:
        if grade not in wanted_grades or not GRAPH_RE.fullmatch(graph):
            continue
        sha = graph.rsplit(":",1)[-1]
        path = source_dataset_path(sha)
        if not path.is_file():
            continue
        stat=path.stat()
        grouped[grade].append((graph,grade,volume,sha,*_corpus_book_cached(
            str(path),sha,stat.st_mtime_ns,stat.st_size,grade,volume)))
    return grouped


def _ranked_examples(word: str, source_books: list, max_needed: int, *, learner_examples=False):
    """Only exact word-boundary, complete English source sentences."""
    reg = re.compile(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])",re.I)
    found = []
    seen = set()
    for graph,grade,volume,sha,_,examples in source_books:
        for item in examples:
            page,block,raw,unit=item[:4]
            source_type=item[4] if len(item)>4 else "other"
            if word.casefold() not in raw.casefold():
                continue
            for sentence in verified_sentence_spans(raw,reg):
                # Reject OCR syllable markers such as "be'side" rather
                # than teach them as spelling in a ready-to-copy example.
                if learner_examples and (
                    not unit or re.search(r"\b[A-Za-z]+['’](?!(?:s|t|re|ve|ll|d|m)\b)[A-Za-z]+\b",sentence,re.I)
                    or re.search(r"[|_=~]",sentence) or len(sentence.split())>18
                ):
                    continue
                score=sentence_term_usage_score(sentence,word)
                if score is None or sentence.casefold() in seen:
                    continue
                seen.add(sentence.casefold())
                found.append({
                    "kind":"usage_example","word":word,
                    "label":raw,"display_label":sentence,
                    "grade":str(grade),"volume":str(volume),
                    "page":str(page),"block":block,"graph":graph,
                    "unit":unit,"sentence_origin":"source_pdf",
                    "source_type":"verified_source_block",
                    "source_content_type":source_type,
                    "source_fragment_of_block":sentence!=raw,
                    "translation_vi":"",
                    "translation_status":"not_in_source",
                    "_quality_rank":(score + {
                        "example_sentence":4,"dialogue":3,"sentence_pattern":2,
                        "grammar":1,"exercise":0,"other":0,
                    }.get(source_type,0)),
                })
    found.sort(key=lambda row:(-row["_quality_rank"],
                               int(row["page"]),int(row["volume"]),row["block"]))
    return found[:max_needed]


def _exact_source_validation(service, source_rows: list[dict]) -> dict:
    """Verify *every* displayed word/IPA/gloss and sentence SourceBlock.

    A single bounded VALUES query per chunk; no trust in editable local JSON
    without source graph exact RDF readback.
    """
    required = set()
    for row in source_rows:
        graph = str(row.get("graph",""))
        if not GRAPH_RE.fullmatch(graph):
            raise ValueError("Unsafe source graph URI")
        pairs = row.get("_source_pairs") or ((row.get("block"),row.get("page"),row.get("label")),)
        for b,page,label in pairs:
            if not BLOCK_RE.fullmatch(str(b)) or not str(page).isdigit():
                raise ValueError("Unsafe source block/page")
            required.add((graph,str(b),int(page),str(label)))
    seen = set()
    one_query = None
    pairs=sorted({(g,b) for g,b,_,_ in required})
    readback={}
    for offset in range(0,len(pairs),MAX_SOURCE_KEYS_PER_QUERY):
        subset=pairs[offset:offset+MAX_SOURCE_KEYS_PER_QUERY]
        values=" ".join(
            f"(<{g}> {json.dumps(b)})" for g,b in subset)
        query=f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
 SELECT ?g ?bId ?pn ?txt WHERE {{
  VALUES (?g ?bId) {{ {values} }}
  GRAPH ?g {{
   ?b a ex:SourceBlock ; ex:sourceBlockId ?bId ;
      ex:labelEn ?txt ; ex:partOfPage ?p .
   ?p ex:pageNumber ?pn .
  }}
 }}"""
        one_query = one_query or query
        data=service.fuseki.query(query)
        for item in service._bindings_to_rows(
                data.get("results",{}).get("bindings",[])):
            try:
                key=(item["g"],item["bId"])
                value=(int(item["pn"]),item["txt"])
                if key in readback and readback[key]!=value:
                    raise ValueError("SourceBlock maps to conflicting RDF values")
                readback[key]=value
            except (KeyError,ValueError) as exc:
                raise ValueError("Malformed SourceBlock readback") from exc
    for graph,block,page,label in required:
        if readback.get((graph,block))==(page,label):
            seen.add((graph,block,page,label))
    return {"matched":seen,"expected":required,"query":one_query}


# Avoid common homographs whose printed Wordlist meaning/IPA often
# describes a different sense than sentences with the same surface.
# Example: `can` in the Grade 1 Wordlist is a metal can, but source
# examples `She can see...` use the modal auxiliary. Likewise `IT`
# (information technology) is not the pronoun `it` used in examples.
_HIGH_RISK_FORM = frozenset((
    "a","an","the","and","but","or","if","in","on","to","at","by",
    "with","for","than","as","it","its","we","us","you","your",
    "he","him","her","she","they","them","their","is","are",
    "was","were","am","be","been","being","do","did","does",
    "can","may","might","must","shall","will","would","should",
    "have","has","had","of","up","down","out","no","yes",
))


def _eligible_headword(row: GlossaryRow) -> bool:
    word=_normal(row.word)
    if not _HEAD.fullmatch(word) or len(word)>28 or word in (
        _HIGH_RISK_FORM | {
            "noun","pronoun","pre preposition","verb","adj","adverb",
            "preposition","adjective","plural","conjunction",
        }
    ):
        return False
    if not row.meaning_ocr or not row.ipa_ocr:
        return False
    return bool(re.search("[A-Za-z]",word))


def _word_answer(row: GlossaryRow) -> dict:
    result=_word_row(row)
    result["unit"] = ""
    result["unit_basis"] = "unverified"
    result["related_units"] = []
    # Wordlist's printed U1/U12 column is part of the same OCR row,
    # and its SourceBlock is included in exact RDF validation below.
    unit_match = re.fullmatch(
        r"U(?:NIT)?\s*([1-9]|1[0-9]|20)",
        unicodedata.normalize("NFKC",str(row.unit_text or "")).strip(),re.I,
    )
    if unit_match is not None:
        number=int(unit_match.group(1))
        verified=Path("data/working/unit_profiles_v1")/row.source_sha256
        if (verified/f"unit-{number:02d}.json").is_file():
            result["unit"]=str(number)
            result["unit_basis"]="printed_wordlist_unit_sourceblock"
            result["related_units"]=[{
                "volume":str(row.volume),"unit":str(number),
                "basis":"printed_wordlist",
            }]
    result["_source_pairs"] = tuple(
        (bid,row.page,text) for _,bid,text in row.parts)
    return result


def answer_multigrade_vocab_request(service, question: str,
                                    request: MultiGradeVocabRequest, *,
                                    reader=None, selected_graph=None) -> QAResult:
    ctx = service.context
    intent = IntentDecision(
        "GET_MULTIGRADE_VOCAB_DETAILS",0.995,
        "compositional 12-grade word quota x per-word sentence quota",
        action="lookup",content_type="vocabulary",
    )
    entities=link_entities(question)
    def output(rows, text, error=None, query=None):
        return QAResult(question=question,intent=intent,entities=entities,
            planned=None,sparql_query=query,rows=rows,answer_text=text,
            error=error,context=ctx,
            graphs=sorted({r["graph"] for r in rows if r.get("graph")}))
    if not request.quota_valid:
        return output([],
            "Yêu cầu vượt giới hạn một lượt: tối đa 12 lớp, "
            "8 từ/lớp, 5 câu/từ và 48 từ toàn bộ. "
            "Số từ và số câu được kiểm tra riêng, không cần bằng nhau.",
            "multi_requirement_limits")
    if not request.examples_per_word and not (
            request.include_ipa or request.include_meaning):
        return output([],"Hãy nêu rõ trường cần tra (nghĩa, IPA hoặc câu ví dụ).",
                      "multi_requirement_fields_missing")

    grouped=(_books_by_grade(service,request.grades,reader=reader,selected_graph=selected_graph)
             if reader is not None else _books_by_grade(service,request.grades))
    translations=_source_example_translations() if request.include_vi_example_translation else {}
    selected_words=[];selected_sentences=[]
    brief=[]; missing=[]
    chosen_by_grade={}
    for grade in request.grades:
        sources=grouped.get(grade,[])
        if request.volume is not None:
            sources=[book for book in sources if book[2]==request.volume]
        if not sources:
            brief.append(f"### Lớp {grade}: Không có PDF nguồn được xác minh.")
            missing.append({"grade":str(grade),"kind":"grade","missing":"source"})
            continue
        options=[]
        seen_terms=set()
        for graph,g,volume,sha,glossary,examples in sources:
            for row in glossary:
                term=_normal(row.word)
                if not _eligible_headword(row) or term in seen_terms:
                    continue
                seen_terms.add(term)
                usage=(_ranked_examples(term,sources,max(request.examples_per_word,1), learner_examples=True)
                       if request.compact_examples else
                       _ranked_examples(term,sources,max(request.examples_per_word,1)))
                # choose words with usable source examples where possible;
                # prefer reviewed IPA/meaning, then complete OCR Wordlist.
                meaning,ipa,checked=_visually_checked_overrides(row)
                options.append((
                    (min(len(usage),request.examples_per_word),
                     bool(checked),bool(ipa and meaning),
                     -len(term),-row.page),
                    row,usage))
        options.sort(key=lambda pair: pair[0],reverse=True)
        chosen=options[:request.words_per_grade]
        chosen_by_grade[grade]=chosen
        for _,row,usage in chosen:
            item=_word_answer(row)
            if not item["unit"]:
                # Presence in an actual verified Unit *sentence* is
                # evidence of usage there, NOT proof the Wordlist entry
                # itself belongs only to that Unit.
                locations=sorted({
                    (ex["volume"],ex["unit"]) for ex in usage
                    if ex["unit"]
                },key=lambda x:(int(x[0]),int(x[1])))
                item["related_units"]=[
                    {"volume":volume,"unit":unit,
                     "basis":"source_sentence_occurrence"}
                    for volume,unit in locations]
                if len(locations)==1:
                    item["unit"]=locations[0][1]
                    item["unit_basis"]="source_sentence_occurrence"
            item["usage_examples_requested"]=request.examples_per_word
            item["usage_examples_found"]=len(usage)
            selected_words.append(item)
            for example in usage[:request.examples_per_word]:
                candidate=dict(example)
                trans=translations.get((
                    row.source_sha256 if example["graph"]==row.graph_uri
                    else example["graph"].split(":")[-1],
                    example["block"],example["label"],
                ))
                if request.include_vi_example_translation and trans:
                    candidate["translation_vi"]=trans
                    candidate["translation_status"]="source_bound_translation_overlay_not_pdf"
                selected_sentences.append(candidate)
        if len(chosen)<request.words_per_grade:
            missing.append({
                "grade":str(grade),"kind":"vocabulary",
                "requested":request.words_per_grade,"found":len(chosen),
            })

    # Integrity: every displayed SourceBlock MUST still be readable from
    # the original named RDF source graph with its original full English text.
    all_rows=selected_words+selected_sentences
    checked=(_exact_dataset_readback(reader,all_rows) if reader is not None
             else _exact_source_validation(service,all_rows))
    matched=checked["matched"]
    verified_words=[]; verified_examples=[]
    for row in selected_words:
        if all((row["graph"],bid,int(page),text) in matched
               for bid,page,text in row["_source_pairs"]):
            verified_words.append(row)
        else:
            missing.append({"grade":row["grade"],"word":row["word"],
                            "kind":"unverified_glossary_cells"})
    valid_word_keys={(r["grade"],r["word"]) for r in verified_words}
    for row in selected_sentences:
        key=(row["graph"],row["block"],int(row["page"]),row["label"])
        if key in matched and (row["grade"],row["word"]) in valid_word_keys:
            verified_examples.append(row)
        else:
            missing.append({"grade":row["grade"],"word":row["word"],
                            "kind":"unverified_example_sourceblock"})
    by_words={(r["grade"],r["word"]):r for r in verified_words}
    per_word_examples=defaultdict(list)
    for row in verified_examples:
        per_word_examples[(row["grade"],row["word"])].append(row)

    lines=[
        f"Đã truy xuất {len(verified_words)}/{request.expected_words} từ vựng "
        f"trong {len(request.grades)} lớp Global Success và "
        f"{len(verified_examples)}/{request.expected_sentences} câu ví dụ có nguồn.",
        "Số từ/lớp và số câu/từ được xử lý độc lập. "
        "Tất cả nghĩa/IPA lấy từ Wordlist: nếu chưa so ảnh PDF, "
        "chúng là dữ liệu OCR chưa được xác nhận chính tả.",
    ]
    if request.include_vi_example_translation:
        lines.append(
            "Bản dịch câu ví dụ không được suy diễn từ tiếng Anh: "
            "chỉ hiển thị khi có bản dịch được gắn đúng SourceBlock; "
            "trường hợp khác ghi rõ chưa xác thực.")
    for grade in request.grades:
        lines.append(f"\n### Lớp {grade}")
        words=[r for r in verified_words if r["grade"]==str(grade)]
        if not words:
            lines.append("- Không có mục từ đủ bằng chứng để hiển thị.")
            continue
        for i,row in enumerate(words,1):
            word=row["word"]
            facets=[]
            if request.include_meaning:
                facets.append(f"Nghĩa: {row['meaning'] or 'chưa xác thực'}")
            if request.include_ipa:
                facets.append(f"IPA: {row['pronunciation'] or 'chưa xác thực'}")
            lines.append(f"{i}. **{word}**" + (" — " + "; ".join(facets) + "." if facets else ""))
            if request.include_ipa and row["pronunciation_status"]!="source_image_checked":
                lines.append("   IPA từ OCR nguồn, chưa đối chiếu hình ảnh sách.")
            if request.include_meaning and row["meaning_status"]!="source_image_checked":
                lines.append("   Nghĩa từ OCR nguồn, chưa đối chiếu hình ảnh sách.")
            if request.include_source:
                line=(
                    f"   Wordlist: Tập {row['volume']}, "
                    f"trang PDF {row['page']}."
                )
                if request.include_technical_source:
                    line += f" SourceBlock {row['block']}; graph {row['graph']}." 
                if row.get("unit_basis")=="printed_wordlist_unit_sourceblock":
                    line+=f" Unit {row['unit']} ghi ngay trong Wordlist."
                elif row.get("related_units"):
                    scopes=", ".join(
                        f"Tập {x['volume']} Unit {x['unit']}"
                        for x in row["related_units"])
                    line+=f" Có câu ví dụ tại {scopes}; chưa xác nhận Wordlist thuộc riêng Unit đó."
                else:
                    line+=" Unit chưa xác minh."
                lines.append(line)
            examples=per_word_examples[(row["grade"],word)]
            if request.examples_per_word:
                for j,ex in enumerate(examples,1):
                    lines.append(f"   Câu {j}: **{ex['display_label']}**")
                    if request.include_vi_example_translation:
                        lines.append("   Dịch: "+(
                            ex["translation_vi"]
                            if ex.get("translation_vi")
                            else "Chưa có bản dịch tiếng Việt được kiểm chứng."))
                    if (request.include_vi_example_translation
                            and ex.get("translation_vi")):
                        lines.append(
                            "   Bản dịch gắn SHA/SourceBlock từ dữ liệu bổ sung; "
                            "không phải văn bản sách và chưa xác minh độc lập.")
                    if request.include_source:
                        line = (f"   Nguồn câu: Tập {ex['volume']}, "
                                f"Unit {ex['unit'] or '(chưa xác minh)'}, PDF trang {ex['page']}.")
                        if request.include_technical_source:
                            line += f" SourceBlock {ex['block']}; graph {ex['graph']}."
                        lines.append(line)
                if len(examples)<request.examples_per_word:
                    shortage=request.examples_per_word-len(examples)
                    missing.append({"grade":str(grade),"word":word,
                                    "kind":"source_examples_missing",
                                    "count":shortage})
                    lines.append(
                        f"   Thiếu {shortage} câu tiếng Anh nguyên văn "
                        "đủ điều kiện và đúng nguồn của lớp này; không tự sáng tác.")
            if request.include_vi_example_translation:
                for ex in examples:
                    if not ex.get("translation_vi"):
                        missing.append({"grade":str(grade),"word":word,
                                        "kind":"sentence_translation_not_verified",
                                        "block":ex["block"]})
    if missing:
        lines.append(
            f"\n**Thông tin còn thiếu/chưa xác thực:** {len(missing)} trường "
            "được ghi trong các hàng dữ liệu; không thay bằng nguồn khác.")
    if (request.compact_examples and not request.include_meaning and not request.include_ipa
            and not request.include_vi_example_translation and not request.include_technical_source):
        grade=request.grades[0]
        lines=[f"**{len(verified_words)}/{request.expected_words} từ vựng lớp {grade}**",
               f"{len(verified_examples)}/{request.expected_sentences} câu ví dụ trích từ sách."]
        for i,row in enumerate(verified_words,1):
            word=row["word"]
            lines.append(f"{i}. **{word}**")
            examples=per_word_examples[(row["grade"],word)]
            for ex in examples:
                unit=f", Unit {ex['unit']}" if ex.get("unit") else ""
                lines.append(f"   - {ex['display_label']} (tập {ex['volume']}{unit}, PDF trang {ex['page']})")
            if len(examples)<request.examples_per_word:
                lines.append(f"   - Còn thiếu {request.examples_per_word-len(examples)} câu có nguồn phù hợp.")
        if len(verified_words)<request.expected_words:
            lines.append("Chưa tìm đủ số từ có nguồn thuộc phạm vi đã chọn.")
    # Never pretend 36/72 was attained unless it actually was. A response
    # with partial provenance is a successful, honest structured retrieval.
    visible=[]
    for row in verified_words:
        result={k:v for k,v in row.items() if not k.startswith("_")}
        result["kind"]="vocabulary"
        result["examples"]=len(per_word_examples[(row["grade"],row["word"])])
        visible.append(result)
    for row in verified_examples:
        visible.append({k:v for k,v in row.items() if not k.startswith("_")})
    for reason in missing:
        visible.append({**reason,"kind":"missing_evidence",
                        "missing_kind":reason.get("kind","")})
    # Avoid stale previous lexical-batch reference hijacking a follow-up.
    if ctx is not None:
        ctx.lexical_batch=visible[:0] + [
            r for r in visible if r.get("kind")=="vocabulary"
        ]
        ctx.lexical_count=len(ctx.lexical_batch)
        ctx.sentence_last_rows=[r for r in visible if r.get("kind")=="usage_example"]
        ctx.sentence_last_mode="multi_grade"
    return output(visible,"\n".join(lines),query=checked["query"])

def _exact_dataset_readback(reader, rows):
    """RAG-only: validate graph, page, block and original text without Fuseki."""
    blocks_by_graph={}
    matched=set()
    for row in rows:
        graph=row.get("graph")
        if graph not in blocks_by_graph:
            book=reader.registered_source(int(row["grade"]),int(row["volume"]))
            if graph!="urn:alphamini:kb-v3:source:"+book.source_sha256:
                return {"matched":set(),"query":None}
            blocks_by_graph[graph]={
                (int(p["page_number"]),str(b.get("block_id"))):str(b.get("normalized_text") or "").strip()
                for p in reader._dataset(book)["pages"] for b in p.get("blocks",[])
            }
        pairs=row.get("_source_pairs") or ((row["block"],row["page"],row["label"]),)
        for block,page,label in pairs:
            if blocks_by_graph[graph].get((int(page),str(block)))==label:
                matched.add((graph,block,int(page),label))
    return {"matched":matched,"query":None}


def answer_compact_grade_examples_rag(question, request, reader, context, selected_graph=None):
    from types import SimpleNamespace
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    answer=answer_multigrade_vocab_request(SimpleNamespace(context=context),question,request,
                                          reader=reader,selected_graph=selected_graph)
    citations=[]
    for row in answer.rows:
        if row.get("kind") not in {"vocabulary","usage_example"}:
            continue
        source=reader.registered_source(int(row["grade"]),int(row["volume"]))
        unit=int(row["unit"]) if str(row.get("unit","")).isdigit() else None
        citation=_citation(source,int(row["page"]),row["block"],row["label"],
                           unit=unit,role=row["kind"],number=len(citations)+1)
        citation["word"]=row["word"]
        citations.append(citation)
    return KBRagResult(question,"answered" if citations else "insufficient_evidence",
        "GET_MULTIGRADE_VOCAB_DETAILS",answer.answer_text,citations,[],{},
        {"route":"grade_vocab_examples_physical_dataset","embedding_executed":False},
        [],answer.answer_text if citations else "","rag_exact_source",
        {"validation_status":"source_bound_no_generation"})
