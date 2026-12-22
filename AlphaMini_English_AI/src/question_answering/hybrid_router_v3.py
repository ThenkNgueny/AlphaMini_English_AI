"""Three-mode, confidence-guided NLP orchestration for the source-only AlphaMini KB.

Only the *interpretation* comes from Qwen3. It never authors SPARQL, sources,
translations, answers, ontology facts or actual English examples. The trusted
existing KB executors perform any resulting read-only retrieval.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.request import Request, urlopen

from .local_llm_v3 import _config
from .ontology_dynamic_qa import OntologyRegistry

MODES = frozenset({"kb_only", "hybrid_auto", "qwen_always"})
INTENTS = frozenset({
    "vocabulary_list", "vocabulary_facet", "sentence_examples",
    "scoped_word", "ontology_query", "clarify", "unknown",
})
REFERENCES = frozenset({"none", "previous_vocabulary", "explicit"})
FACETS = frozenset({"entry", "meaning", "pronunciation"})
_TOKEN = re.compile(r"[A-Za-z][A-Za-z' -]{0,59}\Z")
_SOURCE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_REFERENT = re.compile(
    r"\b(?:nó|chúng|chúng nó|của chúng|các từ này|những từ đó|"
    r"từ đó|từ này|các từ trên|those|these|them|they|previous)\b", re.I,
)
_DISTRIBUTIVE = re.compile(r"\b(?:mỗi|từng|each|every)\b", re.I)
_REVISION = re.compile(
    r"\b(?:sửa|đổi|thay|không phải|ý tôi|thay vì|chỉ lấy|"
    r"nhầm|chỉnh|làm lại|actually|instead|correct)\b", re.I,
)
_COMPOUND = re.compile(
    r"(?:\b(?:rồi\s+sau\s+đó|sau\s+đó|tiếp\s+theo)\b|"
    r"\bvà\b.*\b(?:rồi|sau\s+đó|tiếp\s+theo|đồng\s+thời)\b|"
    r"\b(?:so sánh|kết hợp|vừa.*vừa|compare|both.*and)\b)", re.I,
)
_SCOPE = re.compile(r"\b(?:lớp|grade)\s*((?:1[0-2]|[1-9]))\b", re.I)
_VOLUME = re.compile(r"\b(?:tập|volume|book)\s*([12])\b", re.I)
_PAGE = re.compile(r"\b(?:trang|page)\s*(?:pdf\s*)?([1-9]\d{0,3})\b", re.I)
_INITIAL = re.compile(r"\b(?:chữ|letter|bắt đầu bằng chữ)\s*[\"“']?([A-Za-z])\b", re.I)
_QUANTITY = re.compile(r"\b(\d{1,2})\s*(?:từ|câu|words?|sentences?)\b", re.I)
_INTENT_ALIASES = frozenset({
    "GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION",
    "GET_ENGLISH_SENTENCES", "GET_WORD_PRONUNCIATION",
})


@dataclass(frozen=True)
class Assessment:
    confidence: float
    inferred_intent: str
    triggers: tuple[str, ...]
    need_model: bool


def assess_question(question: str, context: Any) -> Assessment:
    """Confidence is a *routing heuristic*, never a calibrated probability."""
    from .source_sentence_batch_v3 import parse_sentence_request, primary_request_clause
    from .vocabulary_sequence_v3 import parse_vocabulary_request
    from .source_spelling_v3 import parse_scoped_word
    from .question_understanding_v3 import analyze_question

    sentence = parse_sentence_request(question, context)
    vocab = parse_vocabulary_request(question, context)
    scoped = parse_scoped_word(question)
    basic = analyze_question(
        question, previous_lexical_term=getattr(context, "lexical_term", None),
    )
    known = sentence is not None or vocab is not None or scoped is not None
    if known:
        intent = ("sentence_examples" if sentence is not None
                  else "vocabulary_list" if vocab is not None
                  else "scoped_word")
        confidence = 0.96
    elif not getattr(basic, "issue", None) and getattr(basic, "route", ""):
        intent = str(getattr(basic, "route"))
        confidence = 0.85
    else:
        intent = "unknown"
        confidence = 0.38
    reasons: list[str] = []
    # A subordinate 'if fewer results...' requirement is not a request
    # correction, anaphoric reference, or second task for the local model.
    directive = primary_request_clause(question)
    # A catalogue request can ask for multiple *fields* of each Unit
    # (title, topic and main context) without being a multi-intent query.
    # KB already holds those verified fields. Avoid slow/invalid Qwen3
    # routing in this deterministic case.
    if not known and not getattr(basic, "issue", None):
        from .intent_classifier import _is_unit_catalogue_request
        if (getattr(getattr(basic, "intent", None), "intent", None)
                == "LIST_UNITS" and _is_unit_catalogue_request(directive)):
            return Assessment(0.9, intent, (), False)
    if _REFERENT.search(directive):
        reasons.append("discourse_reference")
        confidence = min(confidence, 0.73)
        if not getattr(context, "lexical_batch", None):
            confidence = min(confidence, 0.48)
    if _DISTRIBUTIVE.search(directive):
        reasons.append("per_item_quantity")
        confidence = min(confidence, 0.75)
    if _REVISION.search(directive):
        reasons.append("correction")
        confidence = min(confidence, 0.72)
    if _COMPOUND.search(directive):
        reasons.append("multiple_constraints")
        confidence = min(confidence, 0.67)
    if not known and (getattr(basic, "issue", None) or intent == "unknown"):
        reasons.append("missing_or_ambiguous_intent")
        confidence = min(confidence, 0.42)
    if len(directive) > 240:
        reasons.append("long_or_copied_request")
        confidence = min(confidence, 0.72)
    return Assessment(
        round(confidence, 2), intent, tuple(reasons),
        confidence < 0.8 or bool(reasons),
    )


def _check_number(value: Any, low: int, high: int) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid numeric NLP slot")
    return value


def validate_frame(raw: Any, *, question: str, context: Any,
                   ontology: OntologyRegistry, service: Any) -> dict[str, Any]:
    """Reject extra keys, ungrounded entities, invented relations and SPARQL.

    No opaque strings from a model can enter a dynamic query plan. Validated
    counts/filters flow only into existing typed KB request constructors.
    """
    if not isinstance(raw, dict):
        raise ValueError("NLP frame must be an object")
    if set(raw) - {"intent", "reference", "entities", "relations", "filters",
                   "quantity", "confidence"}:
        raise ValueError("Unrecognized NLP frame fields (raw query forbidden)")
    intent = raw.get("intent")
    ref = raw.get("reference", "none")
    if intent not in INTENTS or ref not in REFERENCES:
        raise ValueError("Unknown intent or reference")
    ents = raw.get("entities", {})
    fil = raw.get("filters", {})
    qty = raw.get("quantity", {})
    rels = raw.get("relations", [])
    if (not isinstance(ents, dict) or not isinstance(fil, dict)
            or not isinstance(qty, dict) or not isinstance(rels, list)
            or set(ents) - {"words", "grade", "volume", "page", "initial"}
            or set(fil) - {"grade", "volume", "page", "initial", "facet"}
            or set(qty) - {"count", "per_word"}
            or len(rels) > 6):
        raise ValueError("Malformed typed semantic slots")
    conf = raw.get("confidence")
    if conf is not None and (type(conf) not in (float, int) or
                             not 0 <= conf <= 1):
        raise ValueError("Invalid model confidence")
    checked: dict[str, Any] = {
        "intent": intent, "reference": ref,
        "entities": {}, "filters": {}, "quantity": {},
        "relations": [],
    }
    index = service._graph_index()
    available = {
        (book.grade, book.volume)
        for graph in index.dataset_graphs
        for book in (index.dataset_books.get(graph) or [])[:1]
        if hasattr(book, "grade") and hasattr(book, "volume")
    }
    for location, src in (("entities", ents), ("filters", fil)):
        out: dict[str, Any] = {}
        for key, max_value in (("grade", 6), ("volume", 2), ("page", 1000)):
            value = _check_number(src.get(key), 1, max_value)
            if value is not None:
                original = {
                    "grade": _SCOPE, "volume": _VOLUME, "page": _PAGE
                }[key].search(question)
                contextual = (key in ("grade", "volume") and
                              value == getattr(context, key, None))
                if not ((original and int(original.group(1)) == value)
                        or contextual):
                    raise ValueError("Model introduced an unsupported book/page")
                out[key] = value
        initial = src.get("initial")
        if initial is not None:
            if (not isinstance(initial, str) or
                    not re.fullmatch(r"[A-Za-z]", initial)):
                raise ValueError("Invalid initial")
            match = _INITIAL.search(question)
            if not (match and match.group(1).lower() == initial.lower()):
                raise ValueError("Unstated letter")
            out["initial"] = initial.lower()
        if "facet" in src:
            if src["facet"] not in FACETS:
                raise ValueError("Invalid lexical facet")
            out["facet"] = src["facet"]
        if "words" in src:
            words = src["words"]
            if (not isinstance(words, list) or len(words) > 20
                    or any(not isinstance(word, str) or
                           not _TOKEN.fullmatch(word) for word in words)):
                raise ValueError("Invalid word list")
            known = {
                str(item["word"]).casefold()
                for item in (getattr(context, "lexical_batch", []) or [])
                if isinstance(item, dict) and
                _SOURCE.fullmatch(str(item.get("graph", "")))
            }
            for word in words:
                if (word.casefold() not in known and not
                    re.search(r"(?<![A-Za-z])" + re.escape(word) +
                              r"(?![A-Za-z])", question, re.I)):
                    raise ValueError("Model invented lexical content")
            out["words"] = words
        checked[location] = out
    _checkbook = {**checked["entities"], **checked["filters"]}
    if _checkbook.get("grade") and _checkbook.get("volume") and (
        _checkbook["grade"], _checkbook["volume"]
    ) not in available:
        raise ValueError("Requested book absent from selected KB")
    for key in ("count", "per_word"):
        amount = _check_number(qty.get(key), 1, 20)
        if amount is not None:
            if key == "count":
                explicit = [int(m.group(1)) for m in _QUANTITY.finditer(question)]
                inherit = (
                    ref == "previous_vocabulary" and
                    amount == len(getattr(context, "lexical_batch", []) or [])
                )
                if amount not in explicit and not inherit:
                    raise ValueError("Model guessed a quantity")
            else:
                # A distributive marker alone does not license an invented
                # number; only accept the quantity explicitly requested.
                explicit = [int(m.group(1)) for m in _QUANTITY.finditer(question)]
                if not _DISTRIBUTIVE.search(question) or amount not in explicit:
                    raise ValueError("Unstated per-word quantity")
            checked["quantity"][key] = amount
    if ref == "previous_vocabulary":
        batch = getattr(context, "lexical_batch", []) or []
        if not batch or not all(isinstance(r, dict) and
                                _SOURCE.fullmatch(str(r.get("graph", "")))
                                for r in batch):
            raise ValueError("No verified previous vocabulary list")
    allowed_relations = set(ontology.objects) | set(ontology.datatypes)
    for relation in rels:
        if not isinstance(relation, str) or relation not in allowed_relations:
            raise ValueError("Unknown ontology relation")
        checked["relations"].append(relation)
    # We never insert model-proposed graph URI, SPARQL, answer, page text or
    # an unverified model-provided noun into the trusted KB.
    return checked


def _qwen_frame(question: str, context: Any,
                relations: list[str]) -> dict[str, Any]:
    """Bounded Qwen3 JSON-only *parser*, not a source of educational facts."""
    from src.llm import cloud_provider
    use_cloud=cloud_provider.is_active()
    if use_cloud:
        model,endpoint=cloud_provider.model_for("qa"),""
    else:
        model, endpoint, _, _, _ = _config()
    try:
        timeout = int(os.getenv("ALPHAMINI_HYBRID_TIMEOUT_SEC", "18"))
    except (ValueError, TypeError):
        timeout = 18
    timeout = max(3, min(30, timeout))
    # Only expose previous vocabulary when discourse resolution is needed.
    # New explicit sampling instructions must not be polluted by old words.
    from .vocabulary_sequence_v3 import parse_vocabulary_request
    preliminary = parse_vocabulary_request(question, context)
    fresh = preliminary is not None and preliminary.mode == "sample"
    previous = ([] if fresh else [
        str(item["word"]) for item in (getattr(context, "lexical_batch", []) or [])[:20]
        if isinstance(item, dict) and _SOURCE.fullmatch(str(item.get("graph", "")))
    ])
    schema_instruction = (
        "Classify the current Vietnamese/English question for a primary-school "
        "English textbook knowledge base. Return only the required typed JSON "
        "fields: intent,reference,entities,filters,quantity,relations. "
        "A new request to FIND N vocabulary words is vocabulary_list with "
        "reference none, quantity.count=N and entities empty. "
        "Add filters.grade, filters.volume and filters.facet=pronunciation "
        "if requested; these are numeric integers, not strings. "
        "The phrase 'tung tu' or 'từng từ' without a new per-word NUMBER "
        "does NOT mean per_word=1. "
        "Use previous words ONLY for a follow-up referring to that list; "
        "for fresh lists leave entities.words empty. "
        "sentence_examples means actual English sample sentences, NOT "
        "vocabulary with pronunciation or page citations. "
        "Do not copy ontology relation names unless requested to query "
        "relations; otherwise use relations=[]. Never invent answers, "
        "book facts, source text, words, graph URIs, or SPARQL. "
        "If uncertain, use intent unknown and empty slot objects. /no_think"
    )
    # Ollama's native schema-constrained decoding is essential for tiny models:
    # format="json" alone allows extra fields, stringified integers and
    # unrecognized intent labels, causing silent KB fallbacks.
    properties = {
        "grade": {"type": "integer"},
        "volume": {"type": "integer"},
        "page": {"type": "integer"},
        "initial": {"type": "string"},
    }
    frame_schema = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "intent": {"type": "string", "enum": sorted(INTENTS)},
            "reference": {"type": "string", "enum": sorted(REFERENCES)},
            "entities": {"type": "object", "additionalProperties": False,
                         "properties": {**properties, "words": {
                             "type": "array", "items": {"type": "string"}}}},
            "filters": {"type": "object", "additionalProperties": False,
                        "properties": {**properties, "facet": {
                            "type": "string", "enum": sorted(FACETS)}}},
            "quantity": {"type": "object", "additionalProperties": False,
                         "properties": {"count": {"type": "integer"},
                                        "per_word": {"type": "integer"}}},
            "relations": {"type": "array", "maxItems": 6,
                          "items": {"type": "string"}},
        },
        "required": ["intent", "reference", "entities", "filters",
                     "quantity", "relations"],
    }
    body = {
        "model": model, "stream": False, "format": frame_schema,
        "think": False, "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 320},
        "messages": [
            {"role": "system", "content": schema_instruction},
            {"role": "user", "content": json.dumps({
                "question": question[:1500],
                "previous_verified_words": previous,
                "previous_grade": getattr(context, "grade", None),
                "previous_volume": getattr(context, "volume", None),
                "ontology_relations": [] if fresh else relations[:24],
            }, ensure_ascii=False, separators=(",", ":")) + "\n/no_think"},
        ],
    }
    if use_cloud:
        # All model slots are typed here and validated by validate_frame()
        # before any KB execution. No arbitrary model SPARQL/graph URI.
        return cloud_provider.generate_json(body["messages"],frame_schema,
                                            task="qa",timeout=timeout,tokens=320)
    req = Request(
        endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Qwen response too large")
    envelope = json.loads(raw)
    text = (envelope.get("message") or {}).get("content")
    if not isinstance(text, str) or "<think>" in text or "</think>" in text:
        raise ValueError("Qwen did not return JSON-only reasoning slots")
    return json.loads(text)


def _execute_validated(service: Any, question: str, frame: dict[str, Any]):
    """Only existing typed KB executors can receive a validated proposal."""
    from .source_sentence_batch_v3 import SentenceRequest, answer_sentence_request
    from .vocabulary_sequence_v3 import VocabRequest, answer_vocabulary_sequence

    intent = frame["intent"]
    ref = frame["reference"]
    filt = {**frame["entities"], **frame["filters"]}
    nums = frame["quantity"]
    batch = getattr(service.context, "lexical_batch", []) or []
    if intent == "sentence_examples" and batch:
        # Model-selected headwords are allowed ONLY if validate_frame has
        # grounded them against the utterance or verified session evidence.
        requested = frame["entities"].get("words") or []
        matched = [row for row in batch if isinstance(row, dict) and
                   str(row.get("word", "")).casefold() in
                   {word.casefold() for word in requested}]
        per = nums.get("per_word")
        count = nums.get("count")
        if len(requested) == 1 and len(matched) == 1 and per is None:
            if count is not None and 1 <= count <= 20:
                return answer_sentence_request(
                    service, question, SentenceRequest(
                        "target", count, target_word=str(matched[0]["word"]),
                    ),
                )
        elif (not requested and ref == "previous_vocabulary"):
            if per is not None:
                count = len(batch) * per
            if count is not None and 1 <= count <= 20:
                return answer_sentence_request(
                    service, question, SentenceRequest(
                        "previous", count, per_word=per,
                    ),
                )
    if intent == "vocabulary_facet" and ref == "previous_vocabulary" and batch:
        facet = filt.get("facet")
        if facet in ("entry", "meaning", "pronunciation"):
            return answer_vocabulary_sequence(
                service, question,
                VocabRequest(mode="previous", count=len(batch), facet=facet),
            )
    if intent == "vocabulary_list" and ref != "previous_vocabulary":
        count = nums.get("count")
        if count is not None:
            return answer_vocabulary_sequence(
                service, question,
                VocabRequest(
                    mode="sample", count=count, facet=filt.get("facet", "entry"),
                    initial=filt.get("initial"), grade=filt.get("grade"),
                    volume=filt.get("volume"),
                    include_source_page=bool(re.search(
                        r"\b(?:trang|page)\s*(?:pdf)?\b", question, re.I)),
                ),
            )
    # No arbitrary ontology plan from Qwen, no model-sourced SPARQL.
    return None


def begin_hybrid_turn(service: Any, question: str):
    """Return a grounded KB answer ONLY when safe model rescue is needed.

    Other cases simply annotate the QA instance, then run existing trusted
    source-backed deterministic handlers unchanged.
    """
    mode = getattr(service, "analysis_mode", None)
    if mode not in MODES:
        return None  # Legacy QA clients keep their existing execution policy.
    assessment = assess_question(question, service.context)
    meta = {
        "mode": mode, "confidence": assessment.confidence,
        "inferred_intent": assessment.inferred_intent,
        "triggers": list(assessment.triggers),
        "model_called": False, "model_ms": 0, "model_valid": False,
        "model_applied": False, "status": "kb_only",
    }
    service.hybrid_router = meta
    if mode == "kb_only":
        return None
    if mode == "hybrid_auto" and not assessment.need_model:
        meta["status"] = "fast_path"
        return None
    try:
        from src.llm import cloud_provider
        if not cloud_provider.is_active():
            from .ontology_dynamic_qa import semantic_model_enabled
            from .local_llm_v3 import local_model_status
            engine = os.getenv("ALPHAMINI_NL2SPARQL_ENGINE", "").lower()
            if engine not in ("", "ollama"):
                meta["status"] = "not_local_qwen3"
                return None
            # The local planner remains optional and is only probed when
            # cloud mode is explicitly disabled.
            if not semantic_model_enabled() and not local_model_status()["model_connected"]:
                meta["status"] = "model_not_installed_or_offline"
                return None
        ontology = OntologyRegistry()
        relation_ids = list(ontology.objects) + list(ontology.datatypes)
        start = time.monotonic()
        service.qwen3_called = True
        meta["model_called"] = True
        try:
            proposal = _qwen_frame(question, service.context, relation_ids)
            frame = validate_frame(
                proposal, question=question, context=service.context,
                ontology=ontology, service=service,
            )
        finally:
            meta["model_ms"] = int((time.monotonic() - start) * 1000)
        meta["model_valid"] = True
        meta["status"] = "typed_validated"
        meta["model_intent"] = frame["intent"]
        service.qwen3_used = True  # Strictly checked NLP interpretation only.
        # Apply a grounded typed interpretation, not an LLM-written query.
        # When the deterministic route is already known, only a single
        # verified, explicitly selected headword may supersede the old list.
        # Other model disagreements remain visible telemetry for comparison.
        explicit_single = (frame["intent"] == "sentence_examples"
                           and len(frame["entities"].get("words") or []) == 1
                           and frame["quantity"].get("count") is not None)
        meta["intent_agreement"] = (
            frame["intent"] == assessment.inferred_intent)
        meta["validated_slots"] = {
            "entities": frame["entities"], "filters": frame["filters"],
            "quantity": frame["quantity"], "reference": frame["reference"],
        }
        grounded_new_list = (
            frame["intent"] == "vocabulary_list"
            and frame["reference"] != "previous_vocabulary"
            and frame["quantity"].get("count") is not None
            and not frame["entities"].get("words")
        )
        if (assessment.inferred_intent == "unknown"
                or explicit_single or grounded_new_list):
            found = _execute_validated(service, question, frame)
            if found is not None and found.error is None:
                meta["model_applied"] = True
                meta["status"] = "grounded_recovery"
                return found
        if not meta["model_applied"]:
            meta["status"] = "validated_comparison_only"
    except (ValueError, TypeError, KeyError, OSError, TimeoutError,
            json.JSONDecodeError) as exc:
        meta["status"] = "invalid_or_unavailable"
        meta["validation_error"] = type(exc).__name__
        # No model prose or synthesized result is exposed; existing KB wins.
    except Exception as exc:  # Ollama/urllib exceptions must not kill KB Chat.
        meta["status"] = "fallback"
        meta["validation_error"] = type(exc).__name__
    return None
