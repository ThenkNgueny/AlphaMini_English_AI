"""Durable, session-isolated NLU context reconstructed from chat history.

Do not use LLM output or assistant prose as a lexical anchor. Only a
successful source-backed turn with verified result rows may establish one.
"""
from __future__ import annotations

import json
import re
from typing import Any

from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.service import ConversationContext

_WORD_RE = re.compile(r"[a-z][a-z\- ]{0,39}\Z")
_SUPPORTED = frozenset({
    "GET_WORD_ENTRY", "GET_WORD_MEANING", "GET_WORD_PRONUNCIATION",
    "GET_WORD_USAGE", "FIND_WORD_OCCURRENCES", "COMPARE_WORD_SENSE",
})


def _number(value: Any) -> int | None:
    if type(value) is not int or not 1 <= value <= 1000:
        return None
    return value


def _validated_vocab_context(value: object) -> list[dict[str, Any]]:
    """Read only SHA-scoped source references, never assistant prose."""
    if not isinstance(value, list):
        return []
    source_graph = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
    block_id = re.compile(r"d[0-9a-z-]{10,100}\Z")
    safe = []
    for item in value[:40]:
        if not isinstance(item, dict):
            continue
        word = item.get("word")
        graph = item.get("graph")
        block = item.get("block")
        if (not isinstance(word,str) or not _WORD_RE.fullmatch(word)
                or not isinstance(graph,str) or not source_graph.fullmatch(graph)
                or not isinstance(block,str) or not block_id.fullmatch(block)):
            continue
        x = {k:item.get(k) for k in (
            "word","kind","label","grade","volume","page","graph","block",
            "pdf","meaning","pronunciation","meaning_status",
            "pronunciation_status","source_type","glossary_source",
            "glossary_graph","glossary_blocks","source_blocks",
        ) if k in item}
        safe.append(x)
    return safe


def _validated_pending_spelling(value: object) -> list[dict[str, str]]:
    """Persist only unconfirmed, SHA-bound source pointers for spelling hints."""
    if not isinstance(value, list):
        return []
    graph_re = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
    block_re = re.compile(r"d[0-9a-z-]{10,100}\Z")
    result = []
    for item in value[:20]:
        if (not isinstance(item, dict)
                or not all(isinstance(item.get(k), str)
                           for k in ("word", "suggested_word", "graph", "block"))
                or not _WORD_RE.fullmatch(item["word"])
                or not _WORD_RE.fullmatch(item["suggested_word"])
                or not graph_re.fullmatch(item["graph"])
                or not block_re.fullmatch(item["block"])):
            continue
        result.append({
            k: item[k] for k in ("word", "suggested_word", "graph", "block")
        })
    return result


def _semantic_plan_from_state(value: object) -> dict[str, Any] | None:
    """Allow only bounded typed query IR to cross session boundaries.

    No raw SPARQL, external URLs or model-generated prose can be executed
    from stored context. The compiler validates all ontology names and graph
    scopes AGAIN when the plan is reused.
    """
    if not isinstance(value, dict) or value.get("status") != "query":
        return None
    allowed = {
        "status", "operation", "nodes", "edges", "filters", "fields",
        "select", "comparisons", "limit",
    }
    if set(value) - allowed or value.get("operation", "list") not in ("list", "count"):
        return None
    bounds = {
        "nodes": (1, 8), "edges": (0, 14), "filters": (0, 14),
        "fields": (0, 12), "select": (1, 12), "comparisons": (0, 8),
    }
    for key, (low, high) in bounds.items():
        items = value.get(key, [])
        if type(items) is not list or not low <= len(items) <= high:
            return None
    limit = value.get("limit", 20)
    if type(limit) is not int or not 1 <= limit <= 50:
        return None
    try:
        blob = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(blob) > 14000:
            return None
        # Only primitive scalars within a bounded typed IR; no nested untyped
        # objects or enormous strings in a persisted assistant response.
        def safe(obj: Any, depth: int = 0) -> bool:
            if depth > 4:
                return False
            if isinstance(obj, dict):
                return len(obj) <= 14 and all(
                    isinstance(k, str) and len(k) <= 80 and safe(v, depth + 1)
                    for k, v in obj.items()
                )
            if isinstance(obj, list):
                return len(obj) <= 15 and all(safe(v, depth + 1) for v in obj)
            if isinstance(obj, str):
                return len(obj) <= 300
            return obj is None or type(obj) in (int, float, bool)
        if not safe(value):
            return None
        return json.loads(blob)
    except (ValueError, TypeError, OverflowError):
        return None


def _validated_sentence_context(value: object) -> list[dict[str, str]]:
    """Persist only a bounded set of verified physical source-graph sentences."""
    if not isinstance(value, list):
        return []
    graph_re = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
    block_re = re.compile(r"d[0-9a-z-]{10,100}\Z")
    result = []
    for item in value[:20]:
        if not isinstance(item, dict):
            continue
        g, b, line = item.get("graph"), item.get("block"), item.get("display_label")
        if (not isinstance(g, str) or not graph_re.fullmatch(g)
                or not isinstance(b, str) or not block_re.fullmatch(b)
                or not isinstance(line, str) or not 2 <= len(line) <= 600
                or item.get("sentence_origin") != "source_pdf"):
            continue
        from src.ingestion.grade_collections import ALL_VOLUMES
        # Use the actual configured curriculum, not the original grade 1-6
        # pilot. Reject malformed numbers and non-existent textbook volumes.
        numeric = (("page", 1, 9999), ("grade", 1, max(ALL_VOLUMES)),
                   ("volume", 1, max(v for vs in ALL_VOLUMES.values() for v in vs)))
        if any(not re.fullmatch(r"[0-9]+", str(item.get(k, ""))) or
               not lo <= int(item[k]) <= hi for k, lo, hi in numeric):
            continue
        if int(item["volume"]) not in ALL_VOLUMES.get(int(item["grade"]), ()):
            continue
        row = {k: str(item.get(k, ""))[:800] for k in (
            "word", "label", "display_label", "graph", "block", "page",
            "grade", "volume", "sentence_origin", "source_type",
            "translation_vi", "kind")}
        row["kind"] = "usage_example"
        row["translation_vi"] = ""  # Scrub translations from legacy Chat context.
        result.append(row)
    return result


def _validated_pending_unit_title(value: object) -> dict[str, Any] | None:
    """Bounded typed source identities only; never trust assistant prose or URLs."""
    if not isinstance(value, dict) or value.get("v") != 1:
        return None
    title = value.get("title")
    choices = value.get("choices")
    if (not isinstance(title, str) or not 2 <= len(title) <= 110
            or not isinstance(choices, list) or not 2 <= len(choices) <= 24):
        return None
    graph_re = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
    block_re = re.compile(r"d[0-9a-z-]{10,100}\Z")
    valid = []
    seen = set()
    for option in choices:
        if not isinstance(option, dict):
            return None
        graph = option.get("graph")
        block = option.get("block")
        unit_title = option.get("unit_title")
        if (not isinstance(graph, str) or not graph_re.fullmatch(graph)
                or not isinstance(block, str) or not block_re.fullmatch(block)
                or not isinstance(unit_title, str) or not 2 <= len(unit_title) <= 110):
            return None
        nums = (('grade', 1, 12), ('volume', 1, 2),
                ('unit_number', 1, 30), ('page', 1, 9999))
        if any(type(option.get(k)) is not int or not lo <= option[k] <= hi
               for k, lo, hi in nums):
            return None
        key = (graph, option['unit_number'])
        if key in seen:
            return None
        seen.add(key)
        valid.append({
            'graph': graph, 'block': block, 'unit_title': unit_title,
            **{k: option[k] for k, _, _ in nums},
        })
    return {
        'v': 1, 'title': title, 'choices': valid,
        'include_overview': value.get('include_overview') is True,
    }


def _validated_grade_vocab_listing(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict) or value.get('v') != 1:
        return None
    grade = value.get('grade')
    vol = value.get('volume')
    offset = value.get('next_offset')
    shas = value.get('sha')
    if (type(grade) is not int or not 1 <= grade <= 12
            or (vol is not None and (type(vol) is not int or vol not in (1, 2)))
            or type(offset) is not int or not 1 <= offset <= 5000
            or not isinstance(shas, list) or not 1 <= len(shas) <= 2
            or any(not isinstance(sha, str)
                   or not re.fullmatch(r'[0-9a-f]{64}', sha) for sha in shas)
            or len(set(shas)) != len(shas)):
        return None
    return {'v': 1, 'grade': grade, 'volume': vol,
            'next_offset': offset, 'sha': sorted(shas)}


def context_to_metadata(context: ConversationContext) -> dict[str, Any]:
    """Persist minimal conversational referents; never duplicate OCR values."""
    return {
        "v": 1,
        "grade": context.grade,
        "volume": context.volume,
        "unit": context.unit,
        "lesson": context.lesson,
        "lexical_term": context.lexical_term,
        "lexical_grade": context.lexical_grade,
        "lexical_volume": context.lexical_volume,
        "lexical_batch": context.lexical_batch[:40],
        "lexical_pending_spelling": _validated_pending_spelling(context.lexical_pending_spelling),
        "lexical_seen": context.lexical_seen[-240:],
        "lexical_initial": context.lexical_initial,
        "lexical_count": context.lexical_count,
        "lexical_filter_grade": context.lexical_filter_grade,
        "lexical_filter_volume": context.lexical_filter_volume,
        "sentence_include_translation": False,  # No sentence translations.
        "sentence_last_mode": context.sentence_last_mode,
        "sentence_last_rows": _validated_sentence_context(context.sentence_last_rows),
        # Only the bounded typed plan is persisted, never raw model prose,
        # arbitrary executable SPARQL, credentials or external graph URLs.
        "semantic_plan": _semantic_plan_from_state(context.semantic_plan),
        # Bound to the last verified COUNT Unit turn in the same session.
        # A short 'tất cả trong 5 lớp' changes scope, not the count target.
        "unit_count_last": bool(context.unit_count_last),
        "unit_sample_last": bool(context.unit_sample_last),
        "unit_sample_count": context.unit_sample_count,
        "unit_sample_per_grade": bool(context.unit_sample_per_grade),
        "unit_sample_grades": context.unit_sample_grades[:12],
        "unit_sample_declared_groups": context.unit_sample_declared_groups,
        "unit_title_pending": _validated_pending_unit_title(context.unit_title_pending),
        "grade_vocab_listing": _validated_grade_vocab_listing(context.grade_vocab_listing),
    }


def _from_metadata(meta: dict[str, Any]) -> ConversationContext | None:
    state = meta.get("qa_context_v3")
    if not isinstance(state, dict) or state.get("v") != 1:
        return None
    term = state.get("lexical_term")
    if not isinstance(term, str) or not _WORD_RE.fullmatch(term):
        term = None
    return ConversationContext(
        grade=_number(state.get("grade")),
        unit_title_pending=_validated_pending_unit_title(state.get('unit_title_pending')),
        grade_vocab_listing=_validated_grade_vocab_listing(state.get('grade_vocab_listing')),
        volume=_number(state.get("volume")),
        unit=_number(state.get("unit")),
        lesson=_number(state.get("lesson")),
        lexical_term=term,
        lexical_grade=_number(state.get("lexical_grade")) if term else None,
        lexical_volume=_number(state.get("lexical_volume")) if term else None,
        lexical_batch=_validated_vocab_context(state.get("lexical_batch")),
        lexical_pending_spelling=_validated_pending_spelling(state.get("lexical_pending_spelling")),
        lexical_initial=(state.get("lexical_initial").lower()
                         if isinstance(state.get("lexical_initial"), str)
                         and re.fullmatch(r"[a-z]", state["lexical_initial"], re.I)
                         else None),
        lexical_count=(state["lexical_count"]
                       if type(state.get("lexical_count")) is int
                       and 1 <= state["lexical_count"] <= 40 else None),
        lexical_filter_grade=(state["lexical_filter_grade"]
                              if type(state.get("lexical_filter_grade")) is int
                              and 1 <= state["lexical_filter_grade"] <= 12 else None),
        lexical_filter_volume=(state["lexical_filter_volume"]
                               if type(state.get("lexical_filter_volume")) is int
                               and 1 <= state["lexical_filter_volume"] <= 2 else None),
        semantic_plan=_semantic_plan_from_state(state.get("semantic_plan")),
        unit_count_last=state.get("unit_count_last") is True,
        unit_sample_last=state.get("unit_sample_last") is True,
        unit_sample_count=(
            state["unit_sample_count"] if type(state.get("unit_sample_count")) is int
            and 1 <= state["unit_sample_count"] <= 20 else None
        ),
        unit_sample_per_grade=state.get("unit_sample_per_grade") is True,
        unit_sample_grades=(
            sorted(set(x for x in state["unit_sample_grades"]
                       if type(x) is int and 1 <= x <= 12))[:12]
            if isinstance(state.get("unit_sample_grades"), list) else []
        ),
        unit_sample_declared_groups=(
            state["unit_sample_declared_groups"]
            if type(state.get("unit_sample_declared_groups")) is int
            and 1 <= state["unit_sample_declared_groups"] <= 12 else None
        ),
        sentence_include_translation=False,  # Ignore stale preferences.
        sentence_last_mode=(
            state["sentence_last_mode"] if state.get("sentence_last_mode")
            in ("corpus", "combined", "previous", "named") else None),
        sentence_last_rows=_validated_sentence_context(state.get("sentence_last_rows")),
        lexical_seen=[w for w in state.get("lexical_seen", [])[-240:]
                      if isinstance(w,str) and _WORD_RE.fullmatch(w)]
                     if isinstance(state.get("lexical_seen"),list) else [],
    )


def _legacy_source_spelling_from_evidence(
    messages: list[dict[str, Any]], last_index: int,
    context: ConversationContext,
) -> list[dict[str, str]]:
    """Recover an older, unconfirmed spelling proposal from saved QA evidence.

    Earlier Chat versions persisted the 4 verified headwords and the full 5
    result rows, but no dedicated pending-spelling context. Use only the most
    recent vocab result that matches the EXACT current verified batch. Never
    inspect assistant prose, guess from past unrelated words, or cross sessions.
    """
    target = [str(r["word"]).casefold() for r in context.lexical_batch]
    if not target:
        return []
    vocabulary_intents = {
        "GET_VOCAB", "GET_VOCAB_PRONUNCIATION", "GET_VOCAB_MEANING",
    }
    for message in reversed(messages[:last_index + 1]):
        if message.get("role") != "assistant":
            continue
        meta = message.get("meta") or {}
        if not isinstance(meta, dict):
            continue
        intent = meta.get("intent")
        if intent not in vocabulary_intents:
            continue
        evidence = meta.get("evidence") or []
        if not isinstance(evidence, list):
            return []
        raw = [
            item.get("raw") for item in evidence[:40]
            if isinstance(item, dict) and isinstance(item.get("raw"), dict)
        ]
        validated = _validated_vocab_context(raw)
        if [r["word"].casefold() for r in validated] != target:
            # A newer verified vocabulary selection supersedes the old one.
            return []
        proposed = []
        for row in raw:
            blocks = row.get("glossary_blocks")
            if (row.get("source_type") == "not_found"
                    and isinstance(blocks, list) and blocks
                    and isinstance(row.get("suggested_word"), str)):
                proposed.append({
                    "word":row.get("word"), "suggested_word":row["suggested_word"],
                    "graph":row.get("glossary_graph"), "block":blocks[0],
                })
        return _validated_pending_spelling(proposed)
    return []


def _recover_legacy_unit_sample(
    messages: list[dict[str, Any]], assistant_index: int,
    context: ConversationContext,
) -> bool:
    """Recover a prior explicit sample request when old metadata predates v3.

    This reads only the paired user request, never assistant prose or sampled
    Unit labels. The surrounding route already isolates one session and one
    Dataset; also require the candidate assistant turn to match the latest
    assistant Dataset/Graph selection.
    """
    from src.question_answering.source_unit_sampling_v3 import parse_unit_sample_request

    latest = next((m for m in reversed(messages)
                   if m.get("role") == "assistant"), {})
    latest_meta = latest.get("meta") if isinstance(latest.get("meta"), dict) else {}
    candidate = messages[assistant_index]
    candidate_meta = candidate.get("meta") if isinstance(candidate.get("meta"), dict) else {}
    if ((candidate_meta.get("dataset") or None) != (latest_meta.get("dataset") or None)
            or (candidate_meta.get("graph") or None) != (latest_meta.get("graph") or None)):
        return False

    previous_user = next((m for m in reversed(messages[:assistant_index])
                          if m.get("role") == "user"), None)
    if not previous_user or not isinstance(previous_user.get("content"), str):
        return False
    request = parse_unit_sample_request(previous_user["content"])
    if request is None or not request.per_grade:
        return False
    context.unit_sample_last = True
    context.unit_sample_count = request.count
    context.unit_sample_per_grade = True
    context.unit_sample_grades = list(request.grades)
    context.unit_sample_declared_groups = request.declared_groups
    return True


def scoped_chat_history(
    messages: list[dict[str, Any]], *, dataset: str, graph: str | None,
    source_mode: str, default_dataset: str, grade_scope: int | None = None,
    unit_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Return only the contiguous history after the last source boundary.

    Every recovery path must see the same scoped history, including fallback
    evidence and legacy state. Never look past an incompatible assistant turn
    to resurrect stale evidence from an earlier selection.
    """
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.get("role") != "assistant":
            continue
        meta = message.get("meta")
        if not isinstance(meta, dict) or (
            (meta.get("dataset") or default_dataset) != dataset
            or (meta.get("graph") or None) != graph
            or (meta.get("source_mode") or "legacy") != source_mode
            or meta.get("grade_scope") != grade_scope
            or meta.get("unit_scope") != unit_scope
        ):
            return messages[index + 1:]
    return messages


def restore_chat_context(messages: list[dict[str, Any]]) -> ConversationContext:
    """Recover last documented assistant-turn state; no cross-session data.

    Old sessions may contain a per-grade random Unit request that an older
    router misread as a single-grade catalogue request. Recover the original
    typed user intent so a scope correction (e.g. "mỗi lớp tức 5 lớp") can
    repair that turn. No assistant prose is used as evidence.
    """
    if not messages:
        return ConversationContext()
    for index in range(len(messages) - 1, -1, -1):
        item = messages[index]
        if item.get("role") != "assistant":
            continue
        meta = item.get("meta")
        if not isinstance(meta, dict):
            continue
        recovered = _from_metadata(meta)
        has_context_state = recovered is not None
        if recovered is None:
            recovered = ConversationContext()
        if not recovered.unit_sample_last:
            _recover_legacy_unit_sample(messages, index, recovered)
        if recovered.unit_sample_last:
            return recovered
        intent = meta.get("intent")
        if has_context_state:
            if intent in ("CLARIFICATION_NEEDED", "error", "UNKNOWN", "unknown"):
                previous_user = next(
                    (m for m in reversed(messages[:index]) if m.get("role") == "user"),
                    None,
                )
                from src.question_answering.source_unit_sampling_v3 import (
                    is_unit_sample_scope_followup,
                )
                # Only this specific scope-only repair continues lookback;
                # other clarification turns retain their saved referents.
                if (previous_user and isinstance(previous_user.get("content"), str)
                        and is_unit_sample_scope_followup(previous_user["content"])):
                    continue
            if not recovered.lexical_pending_spelling and recovered.lexical_batch:
                recovered.lexical_pending_spelling = _legacy_source_spelling_from_evidence(
                    messages, index, recovered,
                )
            return recovered
        if intent in ("CLARIFICATION_NEEDED", "error", "UNKNOWN", "unknown"):
            continue
        if (intent in _SUPPORTED and meta.get("qa_backend") == "v3-read-only"
                and isinstance(meta.get("row_count"), int)
                and meta["row_count"] > 0):
            # An assistant response alone does not prove its headword:
            # require a preceding explicit lexical user question.
            for previous in reversed(messages[:index]):
                if previous.get("role") != "user":
                    continue
                original = previous.get("content")
                parsed = parse_lexical_question(original) if isinstance(original, str) else None
                if parsed and parsed.intent == intent:
                    ctx = ConversationContext(lexical_term=parsed.term)
                    from src.question_answering.entity_linker import link_entities
                    extracted = link_entities(original)
                    if len(extracted.grades) == 1:
                        ctx.lexical_grade = extracted.grades[0]
                    if len(extracted.volumes) == 1:
                        ctx.lexical_volume = extracted.volumes[0]
                    return ctx
                break
        # A successful nonlexical turn (or incompatible old history)
        # terminates lookback; never skip it to leak a stale word.
        if meta.get("row_count") or intent in _SUPPORTED:
            return ConversationContext()
    return ConversationContext()
