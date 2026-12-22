"""Source-verified conversational ellipsis recovery shared by Web Chat and Robot.

User text remains unchanged in SQLite. A resolved internal question is only
created when a same-session, same-source verified book referent exists.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any


def _fold(text: str) -> str:
    value = unicodedata.normalize("NFD", str(text).casefold().replace("đ", "d"))
    return "".join(ch for ch in value if unicodedata.category(ch) != "Mn")


def is_replay_request(question: str) -> bool:
    """Only exact same-session repetition requests; no guessing of facts."""
    q = " ".join(_fold(question).split()).strip(" .?!")
    return bool(re.fullmatch(
        r"(?:nhac lai|noi lai|doc lai|lap lai)"
        r"(?: (?:cau tra loi|noi dung|dieu ban vua noi|phan vua noi))?"
        r"(?: (?:vua roi|truoc do|lan nua))?|"
        r"ban vua tra loi gi|ban vua noi gi", q,
    ))


def _request_kind(question: str) -> tuple[str, int | None] | None:
    q = " ".join(_fold(question).split()).strip(" .?!")
    # Deliberately narrow patterns: independent new questions MUST NOT inherit
    # the previous turn's entity merely because they omit book/grade metadata.
    m = re.fullmatch(
        r"(?:dat|viet|cho|lay|tao|them|dua ra)\s+"
        r"(?:(\d{1,2})\s+)?(?:cau|cau vi du|vi du|cau tieng anh)"
        r"(?:\s+(?:nua|khac|tiep|tiep theo))?", q,
    )
    if m:
        return "examples", int(m.group(1)) if m.group(1) else 1
    m = re.fullmatch(
        r"(?:cho|them|viet|dat|lay)\s+(\d{1,2})\s+"
        r"(?:cau|vi du)\s+(?:khac|nua)", q,
    )
    if m:
        return "examples", int(m.group(1))
    m = re.fullmatch(
        r"(?:con|the|vay|the con)?\s*(?:unit|bai(?: hoc)?)\s*(\d{1,2})"
        r"(?:\s+(?:thi sao|hoc gi|noi gi|hoc nhung gi|the nao))?", q,
    )
    if m:
        return "another_unit", int(m.group(1))
    if re.fullmatch(
        r"(?:co nhung tu vung nao|co cac tu vung nao|bai (?:do|nay) co tu vung gi|"
        r"tu vung cua (?:unit|bai) (?:do|nay)|"
        r"lay tu vung (?:cua )?(?:unit|bai) (?:do|nay)|"
        r"(?:cho|lay|liet ke|noi ve) (?:toi )?(?:cac )?tu vung|"
        r"con tu vung nao nua|tu vung nua)", q,
    ):
        return "vocabulary", None
    if re.fullmatch(
        r"(?:bai (?:do|nay) (?:co )?ngu phap (?:gi|nao)|"
        r"ngu phap cua (?:unit|bai) (?:do|nay)(?: la gi)?|"
        r"ngu phap (?:thi sao|la gi))", q,
    ):
        return "grammar", None
    if re.fullmatch(
        r"(?:co bao nhieu tu vung|bao nhieu tu vung|"
        r"(?:unit|bai) (?:do|nay) co bao nhieu tu vung)", q,
    ):
        return "vocab_count", None
    if re.fullmatch(
        r"(?:nghia|nghia cua no|tu do nghia la gi|tu nay nghia la gi|"
        r"no nghia la gi|y nghia cua no|giai thich nghia cua no)", q,
    ):
        return "meaning", None
    if re.fullmatch(
        r"(?:phat am|phat am no|phat am tu do|tu nay doc the nao|"
        r"doc tu nay|doc tu do)", q,
    ):
        return "pronunciation", None
    if re.fullmatch(
        r"(?:giai thich them|noi ro hon|giai thich ro hon|noi chi tiet hon|"
        r"chi tiet hon|con gi nua|tiep tuc)", q,
    ):
        return "detail", None
    if re.fullmatch(
        r"(?:con tu vung nao nua|cac tu vung khac|them tu vung|"
        r"cho them tu vung|tu vung nua)", q,
    ):
        return "vocabulary", None
    # A demonstrative asks about one established word, not about the Unit.
    # Explicit lexical targets and explicit new book scopes always win.
    if (re.search(r"\b(?:no|tu (?:do|ay|nay|vua (?:noi|hoi)|tren)|it|(?:this|that) word)\b", q)
            and not re.search(r"\b(?:unit|lesson|lop|grade|tap|volume|trang|page)\s+\d+\b", q)):
        from src.question_answering.lexical_intent_v3 import (
            classify_lexical_followup, parse_lexical_question,
        )
        if parse_lexical_question(question) is None:
            facet = classify_lexical_followup(question)
            kinds = {
                "GET_WORD_MEANING": "word_meaning",
                "GET_WORD_PRONUNCIATION": "word_pronunciation",
                "GET_WORD_ENTRY": "word_entry",
                "GET_WORD_USAGE": "word_usage",
                "FIND_WORD_OCCURRENCES": "word_occurrences",
            }
            kind = kinds.get(facet)
            if kind is None and re.fullmatch(
                r"(?:no|tu (?:do|nay|ay)) dung (?:nhu )?(?:the nao|ra sao)|"
                r"giai thich them ve (?:no|tu (?:do|nay|ay))", q,
            ):
                kind = "word_usage"
            if kind is not None:
                return kind, None
    return None



def verified_rag_word(raw, *, selected_graph=None, grade_scope=None, unit_scope=None):
    """Accept only a physically anchored Wordlist row bound to its outer citation."""
    from .chat_vocab_ordinal_memory import anchored_physical_row
    candidate=raw.get("unit_vocab_row") if isinstance(raw,dict) else None
    if not isinstance(candidate,dict) or not candidate.get("word"):
        return None
    for outer,inner in (("source_graph","graph"),("grade","grade"),("volume","volume"),
                        ("unit_number","unit_number"),("pdf_page","page")):
        if not raw.get(outer) or str(raw[outer])!=str(candidate.get(inner)):
            return None
    if ((selected_graph and candidate["graph"]!=selected_graph)
            or (grade_scope and str(grade_scope)!=str(candidate["grade"]))
            or (unit_scope and str(unit_scope)!=str(candidate["unit_number"]))
            or not isinstance(raw.get("source_block_ids"),list)
            or not candidate.get("block") or candidate["block"] not in raw["source_block_ids"]):
        return None
    try:
        return anchored_physical_row(candidate)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _previous_verified(
    earlier: list[dict[str, Any]],
    *,
    grade_scope: int | None,
    selected_graph: str | None,
    max_turns: int = 12,
    lexical_term: str | None = None,
    unit_scope: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Use the latest physical evidence; never assistant prose or a prior model guess."""
    from .chat_vocab_ordinal_memory import anchored_physical_row

    seen = 0
    for msg in reversed(earlier):
        if msg.get("role") != "assistant":
            continue
        seen += 1
        if seen > max_turns:
            break
        meta = msg.get("meta") or {}
        if not isinstance(meta, dict):
            continue
        if meta.get("error") or meta.get("intent") in (
            "CLARIFICATION_NEEDED", "UNKNOWN", "unknown", "error",
        ):
            continue
        current_state = meta.get("qa_context_v3") or {}
        if (lexical_term and current_state.get("lexical_term") not in (None, lexical_term)):
            break
        rows = meta.get("evidence") or []
        if not isinstance(rows, list):
            continue
        for item in rows[:120]:
            raw = item.get("raw") if isinstance(item, dict) else None
            if not isinstance(raw, dict):
                continue
            if "unit_vocab_row" in raw:
                checked=verified_rag_word(raw,selected_graph=selected_graph,
                                          grade_scope=grade_scope,unit_scope=unit_scope)
                if checked and (not lexical_term or checked["word"].casefold()==lexical_term.casefold()):
                    return meta,checked
                continue
            if selected_graph and raw.get("graph") != selected_graph:
                continue
            if grade_scope is not None and str(raw.get("grade")) != str(grade_scope):
                continue
            if unit_scope is not None and str(raw.get("unit_number") or raw.get("unit")) != str(unit_scope):
                continue
            if not raw.get("word"):
                continue
            if lexical_term and str(raw["word"]).casefold() != lexical_term.casefold():
                continue
            if not re.fullmatch(r"[a-z][a-z' -]{0,39}", str(raw["word"]), re.I):
                continue
            try:
                anchored = anchored_physical_row(raw)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if anchored:
                return meta, anchored
        # A later successful independent question is a new topic boundary.
        # Do not jump past it to reuse a word from an older unrelated answer.
        if meta.get("evidence") and (
            not lexical_term or
            (meta.get("intent") not in ("GET_ENGLISH_SENTENCES", "GET_WORD_USAGE")
             or current_state.get("lexical_term") != lexical_term)
        ):
            break
    return None


def rewrite_dialogue_followup(
    question: str, earlier: list[dict[str, Any]], context,
    *, grade_scope: int | None = None, unit_scope: int | None = None,
    selected_graph: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Return (intent_kind, internal_query, clarification).

    Only established source-backed words / unit scopes can be inherited.
    """
    parsed = _request_kind(question)
    if parsed is None:
        return None, None, None
    kind, count = parsed
    needs_word = "Em muốn hỏi về từ nào? Hãy nêu rõ từ tiếng Anh hoặc hỏi một từ cụ thể trước nhé."
    if not earlier:
        if kind.startswith("word_"):
            return kind, None, needs_word
        return kind, None, "Bạn muốn hỏi tiếp về từ hoặc Unit nào? Hãy nêu rõ đối tượng."
    anchored = (
        _previous_verified(
            earlier, grade_scope=grade_scope, selected_graph=selected_graph,
            lexical_term=context.lexical_term,
            unit_scope=unit_scope if kind.startswith("word_") else None,
        ) if isinstance(getattr(context, "lexical_term", None), str)
        and context.lexical_term else None
    )
    if kind.startswith("word_"):
        if anchored is None:
            return kind, None, needs_word
        _, row = anchored
        term = row["word"]
        grade, volume = int(row["grade"]), int(row["volume"])
        unit = row.get("unit_number") or row.get("unit")
        where = f'trong Unit {unit} lớp {grade} tập {volume}' if unit else f'trong sách lớp {grade} tập {volume}'
        templates = {
            "word_meaning": f'Từ "{term}" {where} có nghĩa gì?',
            "word_pronunciation": f'Phiên âm IPA của từ "{term}" {where}?',
            "word_entry": f'Từ "{term}" {where} có nghĩa và phiên âm gì?',
            "word_usage": f'Cho 1 câu ví dụ tiếng Anh có từ "{term}" {where}',
            "word_occurrences": f'Từ "{term}" xuất hiện ở trang nào {where}?',
        }
        return kind, templates[kind], None
    if kind in {"examples", "meaning", "pronunciation"}:
        if anchored is None:
            return kind, None, "Bạn muốn hỏi tiếp về từ tiếng Anh nào? Hãy cho biết từ cần tra."
        meta, row = anchored
        term = row["word"]
        grade, volume = int(row["grade"]), int(row["volume"])
        unit = getattr(context, "unit", None)
        if unit_scope is not None and unit != unit_scope:
            return kind, None, "Phạm vi Unit đang chọn không khớp với từ đã tra."
        where = f'trong sách lớp {grade} tập {volume}'
        if kind == "examples":
            qty = min(20, max(1, int(count or 1)))
            return kind, f'Cho {qty} câu ví dụ tiếng Anh có từ "{term}" {where}', None
        if kind == "meaning":
            return kind, f'Từ "{term}" nghĩa là gì {where}?', None
        return kind, f'Phát âm từ "{term}" {where}', None
    if kind == "another_unit":
        from .chat_session_followups_v1 import _verified_scope
        from src.robot.learning_scope import registered_units
        for message in reversed(earlier):
            if message.get("role") != "assistant":
                continue
            meta = message.get("meta") or {}
            if not isinstance(meta, dict) or meta.get("error"):
                continue
            scope = _verified_scope(
                meta, context, grade_scope=grade_scope, selected_graph=selected_graph,
            )
            if scope:
                grade, _, _, _ = scope
                if unit_scope is not None and unit_scope != count:
                    return kind, None, "Bạn đang khóa Unit khác. Hãy chọn lại phạm vi."
                matches = [item for item in registered_units(grade) if item["unit"] == count]
                if len(matches) != 1:
                    return kind, None, f"Chưa tìm thấy Unit {count} trong sách lớp {grade}."
                return kind, f"Unit {count} lớp {grade} tập {matches[0]['volume']} học những gì?", None
            break
        return kind, None, "Bạn muốn hỏi Unit đó thuộc lớp mấy? Hãy chọn hoặc nêu rõ lớp."
    if kind == "detail" and anchored is not None:
        _, row = anchored
        return kind, (
            f'Giải thích chi tiết nghĩa và cách dùng từ "{row["word"]}" '
            f'trong sách lớp {row["grade"]} tập {row["volume"]}'
        ), None

    # Unit pronouns have to pass the strict existing physical source guard.
    from .chat_session_followups_v1 import _verified_scope
    for message in reversed(earlier):
        if message.get("role") != "assistant":
            continue
        meta = message.get("meta") or {}
        if not isinstance(meta, dict) or meta.get("error"):
            continue
        verified = _verified_scope(
            meta, context, grade_scope=grade_scope,
            selected_graph=selected_graph,
        )
        if verified:
            grade, volume, unit, _ = verified
            if unit_scope is not None and unit_scope != unit:
                return kind, None, "Bạn đang chọn Unit khác. Hãy chọn lại bài học."
            if kind == "vocabulary":
                return kind, f'Lấy từ vựng Unit {unit} lớp {grade} tập {volume}', None
            if kind == "grammar":
                return kind, f'Ngữ pháp Unit {unit} lớp {grade} tập {volume} là gì?', None
            if kind == "vocab_count":
                return kind, f'Unit {unit} lớp {grade} tập {volume} có bao nhiêu từ vựng?', None
            return kind, f'Giải thích chi tiết Unit {unit} lớp {grade} tập {volume} học những gì?', None
        break
    return kind, None, "Chưa có từ hoặc Unit được xác minh trong cuộc trò chuyện này. Hãy nêu rõ đối tượng."
