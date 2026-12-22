"""One auditable NLU decision for the v3 Chat retrieval router.

Intent, lexical entity, grade/volume/unit/lesson/page/count are extracted
before choosing the query family. Unsupported compound requests never silently
run a single-word or single-content query and pretend it was complete.
No LLM generated facts, production Fuseki access or source changes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision, classify_intent
from .lexical_intent_v3 import (
    LexicalQuestion, normalize_question, parse_lexical_question,
    classify_lexical_followup, parse_reverse_lexical_question,
)

# A request naming multiple headwords MUST NOT return the first as if it
# answered all. Do not confuse "nghĩa và cách đọc" with two headwords.
_EXPLICIT_WORD_PAIR = re.compile(
    r"\b(?:từ|word)\s+[\"']?\s*([A-Za-z][A-Za-z'-]{0,39})\s*[\"']?"
    r"\s*(?:,|và|and|&)\s*[\"']?\s*([A-Za-z][A-Za-z'-]{0,39})\b",
    re.IGNORECASE,
)
_QUOTED_HEADWORD = re.compile(
    r"""["']\s*([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*){0,7})\s*["']"""
)

# Different topic families in one request cannot be safely represented by a
# single query plan, even when old classifier picks one by regex priority.
_MULTI_CONTENT_PAIRS = frozenset({"vocabulary","grammar","sentence","exercise","activity"})


@dataclass(frozen=True)
class QuestionUnderstanding:
    original: str
    normalized: str
    intent: IntentDecision
    entities: EntityLinkingResult
    lexical: LexicalQuestion | None
    route: str
    issue: str | None = None
    clarification: str | None = None
    contextual: bool = False


def analyze_question(
    question: str, *, previous_lexical_term: str | None = None,
) -> QuestionUnderstanding:
    """Return one consistent NER + intent + query-route decision.

    This is an explainable rule-based model, not general Vietnamese/English
    conversational language understanding. Uncertain compound requests are
    surfaced explicitly instead of answering a different question.
    """
    normalized = normalize_question(question)
    entities = link_entities(normalized)
    lexical = parse_reverse_lexical_question(normalized) or parse_lexical_question(normalized)
    intent = classify_intent(normalized)
    from .semantic_facets_v3 import interpret
    semantic = interpret(normalized) if lexical is None else None
    # Both KB and RAG have a source-verified grade-wide unit roster. Detect
    # general grade questions before the UNKNOWN clarification is chosen.
    if lexical is None:
        from .source_grade_study_summary_v1 import parse_grade_study_intent
        if parse_grade_study_intent(normalized) is not None:
            return QuestionUnderstanding(
                question,normalized,
                IntentDecision("GET_GRADE_STUDY",0.99,
                               "verified_grade_curriculum_overview"),
                entities,None,"source_grade_study",
            )
    issue = None
    clarification = None
    contextual = False

    # Resolve ellipsis only after checking that this question has no
    # explicitly named word; an explicit new word always takes precedence.
    if lexical is None:
        # Preserve ellipsis ("Phát âm của nó?", "How do I say it?")
        # in an existing verified lexical conversation. Only suppress the
        # false lexical interpretation of scoped reading/listening coursework.
        # The presence of a *known source scope* is evidence this request is
        # about textbook content, not an anaphoric single headword.
        contextual_facet = classify_lexical_followup(normalized)
        has_corpus_scope = bool(
            entities.grades or entities.volumes or entities.units or
            entities.lessons or entities.pages
        )
        facet = (None if semantic and has_corpus_scope
                 else contextual_facet)
        if facet is not None:
            if previous_lexical_term and re.fullmatch(
                r"[a-z][a-z\- ]{0,39}", previous_lexical_term,
            ):
                lexical = LexicalQuestion(facet, previous_lexical_term)
                intent = IntentDecision(
                    facet, 0.91, "verified_previous_lexical_referent",
                    action="lookup", content_type="vocabulary",
                )
                contextual = True
            else:
                issue = "lexical_referent_missing"
                clarification = (
                    "Bạn muốn hỏi về một từ tiếng Anh, nhưng cuộc trò chuyện "
                    "này chưa có mục từ được truy vấn thành công để tham chiếu. "
                    "Hãy cho biết từ nào cần tra nghĩa, phát âm hoặc cách dùng."
                )

    pair = _EXPLICIT_WORD_PAIR.search(normalized)
    quotes = [term.casefold() for term in _QUOTED_HEADWORD.findall(normalized)]
    if pair and pair.group(1).casefold()!=pair.group(2).casefold():
        # "fish and chips" may be a single real Wordlist headword, while
        # "cat, dog" and "cat và dog" are separate requested entries.
        # Preserve the complete English candidate for exact SOURCE lookup;
        # no guessed lexical meaning is created without a matching entry.
        joined = pair.group(1).casefold() + " and " + pair.group(2).casefold()
        # A trailing comma plus another named English term is a list, not
        # part of the same headword even if the first term contains "and".
        remaining = normalized[pair.end():]
        has_second_entry = bool(re.match(
            r"\s*(?:,|&|và|and)\s+['\"]?[A-Za-z]",remaining,re.I
        ))
        if not (lexical is not None and lexical.term.casefold() == joined
                and re.search(r"\band\b", pair.group(0), re.I)
                and not has_second_entry):
            issue = "multiple_headwords"
    if len(set(quotes))>1 and (lexical is not None or "từ" in normalized.casefold()):
        issue = "multiple_headwords"
    if issue == "multiple_headwords":
        clarification = (
            "Bạn đang hỏi nhiều từ tiếng Anh trong cùng câu. "
            "Hiện kho tra từ xử lý từng mục từ có dẫn nguồn. "
            "Hãy hỏi riêng từng từ để tránh bỏ sót hoặc trộn nghĩa và phiên âm."
        )
    if not issue and re.search(
        r"\b(?:lớp|lop|khối|khoi|grade)\s*"
        r"(?:1[3-9]|[2-9][0-9]+|[1-9][0-9]{2,}|"
        r"thirteen|fourteen|fifteen|sixteen|seventeen|"
        r"eighteen|nineteen|twenty|thirty|forty|fifty)\b",
        normalized,re.I,
    ):
        issue = "grade_out_of_scope"
        clarification = (
            "Hệ thống hỗ trợ chương trình Global Success lớp 1–12. "
            "Lớp bạn yêu cầu nằm ngoài phạm vi 1–12; "
            "tôi sẽ không tự lấy dữ liệu từ lớp khác."
        )
    if not issue and re.search(
        r"\b(?:vol(?:ume)?\.?|book|tập|tap)\s*"
        r"(?:three|four|five|six|seven|eight|nine|ten)\b",
        normalized,re.I,
    ):
        issue = "volume_out_of_scope"
        clarification = (
            "Global Success chỉ có tập 1 hoặc tập 2 trong mỗi lớp. "
            "Hãy chỉ rõ tập 1/tập 2; không tự lấy nội dung từ tập khác."
        )
    if (not issue and not lexical and
            len(set(entities.content_types) & _MULTI_CONTENT_PAIRS)>1 and
            not (semantic and len(semantic.facets) > 1 and
                 entities.requested_count is None)):
        issue = "multiple_content_types"
        clarification = (
            "Câu hỏi đang yêu cầu nhiều loại nội dung khác nhau. "
            "Hãy tách riêng từ vựng, ngữ pháp, mẫu câu hoặc bài tập "
            "để tôi sử dụng đúng truy vấn và nguồn cho từng loại."
        )
    if (not issue and not lexical and intent.intent in
            ("GET_EXERCISE","GET_ACTIVITY","GET_REVIEW","GET_TEST")
            and not any((entities.pages, entities.units, entities.lessons,
                         entities.grades))):
        issue="exercise_scope_missing"
        clarification=(
            "Để tìm đúng bài tập, Review hoặc bài kiểm tra trong PDF, "
            "hãy nêu lớp/tập, Unit hoặc trang PDF. "
            "Tôi sẽ không lấy ngẫu nhiên nội dung từ sách khác."
        )
    if (not issue and not lexical and semantic and
            intent.intent in ("GET_BOOK_INFO","GET_UNIT_INFO","GET_LESSON_CONTENT",
                               "GET_PAGE_CONTENT","UNKNOWN") and
            not any((entities.grades,entities.pages,entities.units,entities.lessons))):
        issue = "semantic_scope_missing"
        clarification = (
            "Tôi nhận ra loại tri thức bạn cần tìm nhưng thiếu phạm vi nguồn. "
            "Hãy cho biết ít nhất lớp, Unit hoặc trang PDF để tạo truy vấn RDF an toàn."
        )
    if (not issue and not lexical and intent.intent == "COUNT"
            and entities.content_types
            and not (semantic and semantic.operation == "count")
            and not any(k in ("vocabulary","grammar","sentence")
                        for k in entities.content_types)):
        issue="unsupported_count_target"
        clarification=(
            "Tôi nhận ra yêu cầu đếm nhưng loại nội dung này chưa có "
            "đơn vị đếm đáng tin cậy trong RDF. Hãy chọn từ vựng, "
            "ngữ pháp hoặc mẫu câu, hoặc chỉ rõ trang cần kiểm tra."
        )
    if (not issue and contextual and lexical and
            lexical.intent == "GET_WORD_MEANING" and
            re.search(r"\bin\s+english\b", normalized, re.I)):
        issue = "english_definition_not_source_backed"
        clarification = (
            "Bảng từ vựng hiện có nghĩa tiếng Việt của mục từ tiếng Anh, "
            "chưa có định nghĩa tiếng Anh được đối chiếu SourceBlock. "
            "Bạn có thể hỏi nghĩa tiếng Việt hoặc tra ngược một nghĩa tiếng Việt."
        )
    if (not issue and not lexical and re.search(
        r"\b(?:what|which)\s+(?:english\s+)?words?\s+means?\b",
        normalized, re.I,
    )):
        issue = "reverse_gloss_language_ambiguous"
        clarification = (
            "Để tra từ tiếng Anh theo nghĩa, hãy cung cấp nghĩa tiếng Việt "
            "cần tìm. Tôi không tự suy ra bản dịch từ một cụm tiếng Anh khác "
            "khi Wordlist chỉ ghi các cặp từ–nghĩa tiếng Việt."
        )
    if (not issue and not lexical and intent.intent == "UNKNOWN"
            and semantic is None):
        issue="unrecognized_intent"
        clarification=(
            "Chưa xác định được loại câu hỏi để chọn truy vấn phù hợp. "
            "Hãy nêu rõ bạn cần tra nghĩa/phát âm của từ nào, "
            "liệt kê từ vựng, hỏi ngữ pháp, hay nội dung trang/Unit nào."
        )

    # Resolve Unit cardinality independently of the old one-volume
    # COUNT_UNITS_BY_GRADE template and without model-authored SPARQL.
    unit_count_request = None
    if not issue and not lexical and intent.intent == "COUNT":
        from .source_unit_count_v3 import parse_source_unit_count
        unit_count_request = parse_source_unit_count(question)
    if issue:
        route="clarification"
    elif unit_count_request is not None:
        route="source_unit_count"
    elif (not lexical and semantic is not None and
          semantic.facets and all(f in ("exercise","activity","review","test") for f in semantic.facets)):
        target = ("GET_REVIEW" if "review" in semantic.facets else "GET_TEST" if "test" in semantic.facets
                  else "GET_EXERCISE" if "exercise" in semantic.facets else "GET_ACTIVITY")
        intent = IntentDecision(target, 0.90, "structured_coursework_concepts",
                                action=semantic.operation, content_type="exercise")
        route="source_coursework"
    elif (not lexical and semantic is not None and
          (intent.intent in ("UNKNOWN","GET_UNIT_INFO","GET_BOOK_INFO",
                             "GET_PAGE_CONTENT","GET_LESSON_CONTENT") or
           len(semantic.facets) > 1 and
           entities.requested_count is None or
           semantic.operation == "count" and
           all(f in ("review","test","exercise","activity","pronunciation")
               for f in semantic.facets)) and
          all(f != "dialogue" for f in semantic.facets)):
        intent = IntentDecision(
            "SEMANTIC_RETRIEVAL", 0.78,
            "ontology_facets:" + ",".join(semantic.facets),
            action=semantic.operation, content_type="semantic_evidence",
        )
        route="semantic_evidence"
    elif intent.intent=="COUNT" and any(
        k in ("vocabulary","grammar","sentence") for k in entities.content_types
    ):
        route="source_typed_count"
    elif lexical and lexical.intent in (
        "FIND_WORD_BY_IPA", "FIND_WORD_BY_MEANING", "VERIFY_WORD_IPA",
    ):
        route="source_reverse_glossary"
    elif lexical:
        route=("source_glossary" if lexical.intent in
               ("GET_WORD_ENTRY","GET_WORD_MEANING",
                "GET_WORD_PRONUNCIATION","GET_WORD_USAGE")
               else "source_lexical_occurrences")
    elif intent.intent == "GET_DIALOGUE":
        # A dialogue requires two source-evidenced speaker turns.
        route="source_dialogue_listing"
    elif intent.intent in ("GET_VOCAB","GET_GRAMMAR","GET_SENTENCE"):
        route=("source_typed_listing" if not entities.pages or entities.requested_count is not None
               else "page_content")
    elif intent.intent in ("GET_EXERCISE","GET_ACTIVITY") and entities.pages:
        # Preserve the proven direct-page retriever (and its deep source
        # content); the new evidence index handles Unit/book/reviews/tests.
        route="source_page_exercises"
    elif intent.intent in ("GET_EXERCISE","GET_ACTIVITY","GET_REVIEW","GET_TEST"):
        route="source_coursework"
    elif intent.intent in ("GET_GRAMMAR","GET_SENTENCE","GET_TOPIC") and entities.pages:
        route="page_content"
    else:
        route="catalogue_or_page"

    return QuestionUnderstanding(
        original=question, normalized=normalized,
        intent=intent, entities=entities, lexical=lexical,
        route=route, issue=issue, clarification=clarification,
        contextual=contextual,
    )
