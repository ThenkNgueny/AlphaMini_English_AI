"""Resolve vocabulary-list ordinal follow-ups from at most three recent QA turns.

No assistant prose is parsed. The list identity comes from persisted
source-backed vocabulary rows in the SAME session and selection scope.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

_ORDINAL = re.compile(
    r"\b(?:tu\s+(?:so|thu|stt)\s*|muc\s+(?:so|thu)\s*|"
    r"(?:so\s+thu\s+tu|stt)\s*|(?:word|item|number)\s*(?:no\.?\s*)?)"
    r"(\d{1,8})\b", re.I
)
_UNIT = re.compile(r"\bunit\s*(\d{1,2})\b", re.I)
_GRADE = re.compile(r"\b(?:lop|grade)\s*(1[0-2]|[1-9])\b", re.I)
_VOLUME = re.compile(r"\b(?:tap|volume|vol)\s*([12])\b", re.I)
_ORDINAL_WORD = re.compile(
    r"\b(?:tu|muc)\s+(?:thu|so)\s+"
    r"(muoi\s+(?:mot|hai|ba|bon|nam|sau|bay|tam|chin)|"
    r"mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi)\b", re.I
)
_ORDINAL_VALUES = dict(zip(
    ("mot","hai","ba","bon","nam","sau","bay","tam","chin","muoi"),
    range(1,11),
))


def _fold(text: str) -> str:
    value = unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
    return "".join(char for char in value if unicodedata.category(char) != "Mn")


def requested_position(question: str) -> int | None:
    normalized = _fold(question)
    found = _ORDINAL.search(normalized)
    if found:
        return int(found.group(1))
    named = _ORDINAL_WORD.search(normalized)
    if not named:
        return None
    words = named.group(1).split()
    return (_ORDINAL_VALUES["muoi"] + _ORDINAL_VALUES[words[1]]
            if len(words) == 2 else _ORDINAL_VALUES[words[0]])


_NAMED_NAVIGATION = re.compile(
    r"\b(?:muc\s+tu|tu|muc)(?:\s+vung)?\s+(?P<direction>"
    r"dau\s+tien|cuoi\s+cung|tiep\s+theo|ke\s+tiep|lien\s+sau"
    r"|sau\s+do|truoc\s+do|lien\s+truoc|ke\s+truoc)\b",
    re.I,
)
_ENGLISH_NAVIGATION = re.compile(
    r"\b(?P<direction>first|last|next|previous)\s+(?:word|item)\b", re.I,
)
_MULTIPLE_RANKS = re.compile(
    r"\b(?:va|hoac|den|toi|and|or|to)\s+(?:(?:tu|muc|word|item)\s+)?"
    r"(?:(?:so|thu|stt|no\.?)\s+)?\d{1,8}\b", re.I,
)
_DIRECTION = {
    "dau tien":"first", "cuoi cung":"last", "tiep theo":"next",
    "ke tiep":"next", "lien sau":"next", "sau do":"next",
    "truoc do":"previous", "lien truoc":"previous", "ke truoc":"previous",
}


@dataclass(frozen=True)
class VocabularyNavigation:
    kind: str
    position: int | None = None


@dataclass(frozen=True)
class VocabularyNavigationResult:
    position: int | None = None
    row: dict | None = None
    unit: int | None = None
    list_message_id: int | None = None
    notice: str | None = None


def vocabulary_navigation(question: str) -> VocabularyNavigation | None:
    """Recognize explicit list navigation, not requests for a list of N words."""
    normalized = _fold(question)
    absolute = requested_position(question)
    direction = _NAMED_NAVIGATION.search(normalized) or _ENGLISH_NAVIGATION.search(normalized)
    if (absolute is not None or direction is not None) and (
        len(list(_ORDINAL.finditer(normalized))) > 1
        or _MULTIPLE_RANKS.search(normalized)
        or (absolute is not None and direction is not None)
    ):
        return VocabularyNavigation("ambiguous")
    if absolute is not None:
        return VocabularyNavigation("position", absolute)
    if direction is None:
        return None
    value = " ".join(direction["direction"].lower().split())
    return VocabularyNavigation(_DIRECTION.get(value, value))


def _navigation_marker(message: dict) -> dict | None:
    meta = message.get("meta") or {}
    marker = meta.get("vocab_ordinal_navigation")
    if (meta.get("intent") != "GET_WORD_ENTRY"
            or meta.get("route") not in {"source_vocab_ordinal_followup", "source_verified_replay"}
            or meta.get("error") or not meta.get("evidence")
            or not isinstance(marker, dict)
            or type(marker.get("list_message_id")) is not int
            or type(marker.get("position")) is not int):
        return None
    return marker


def _source_blocks(selected: dict, evidence: list[dict]) -> dict:
    """Recover linked physical IDs from matching typed evidence, never prose."""
    for evidence_item in evidence:
        if not isinstance(evidence_item, dict):
            continue
        raw = evidence_item.get("raw") or {}
        if not isinstance(raw, dict):
            continue
        typed = raw.get("unit_vocab_row")
        if isinstance(typed, dict):
            raw = typed
        if (raw.get("word") == selected["word"]
                and raw.get("graph") == selected["graph"]
                and str(raw.get("page")) == str(selected.get("page"))
                and raw.get("block") == selected.get("block")):
            blocks = raw.get("source_blocks")
            if isinstance(blocks, list) and selected["block"] in blocks:
                selected["source_blocks"] = [b for b in blocks[:40] if isinstance(b,str)]
            break
    return selected


def resolve_vocabulary_navigation(
    question: str, earlier: list[dict], *, max_assistant_turns: int = 3,
) -> VocabularyNavigationResult | None:
    """Resolve from scoped, persisted lists and recent list-bound positions only."""
    command = vocabulary_navigation(question)
    if command is None:
        return None

    def notice(value: str) -> VocabularyNavigationResult:
        return VocabularyNavigationResult(notice=value)

    if command.kind == "ambiguous":
        return notice("Bạn muốn xem mục nào? Hãy chọn một số thứ tự trong danh sách từ vựng.")
    normalized = _fold(question)
    assistants = [
        message for message in reversed(earlier)
        if message.get("role") == "assistant"
    ]
    most_recent = _navigation_marker(assistants[0]) if assistants else None
    list_notice = (
        "Chưa có danh sách từ vựng có nguồn gần đây trong phạm vi này. "
        "Hãy yêu cầu liệt kê từ vựng của bài trước."
    )
    ordinary_turns = 0
    intervening = []
    # Navigation-only turns keep this exact list active; unrelated turns expire
    # it after the existing three-turn window. The caller bounds history length.
    for message in assistants:
        meta = message.get("meta") or {}
        state = meta.get("qa_context_v3") or {}
        marker = _navigation_marker(message)
        if marker is None and meta.get("route") != "vocab_ordinal_clarification":
            ordinary_turns += 1
        if ordinary_turns > max_assistant_turns:
            return notice(list_notice)
        if meta.get("route") == "source_verified_replay" and meta.get("intent") == "GET_VOCAB":
            # Replay starts no new list and only the original list carries the
            # exact batch/identity used below.
            continue
        if meta.get("intent") != "GET_VOCAB":
            intervening.append((state.get("grade"), state.get("volume"), state.get("unit"), marker))
            continue
        if meta.get("error") or not meta.get("evidence"):
            return notice(list_notice)
        from src.web.chat_context_v3 import _validated_vocab_context
        rows = _validated_vocab_context(state.get("lexical_batch"))
        unit = state.get("unit")
        list_id = message.get("id")
        if not rows or type(unit) is not int or not 1 <= unit <= 30:
            return notice(list_notice)
        if command.kind in {"first", "last"}:
            position = 1 if command.kind == "first" else len(rows)
        elif command.kind in {"next", "previous"}:
            if (most_recent is None or type(list_id) is not int
                    or list_id != most_recent["list_message_id"]):
                return notice(
                    f"Danh sách gần nhất có {len(rows)} mục. Hãy chọn một số thứ tự trước "
                    "khi hỏi từ tiếp theo hoặc từ trước đó."
                )
            position = most_recent["position"] + (1 if command.kind == "next" else -1)
        else:
            position = command.position
        if type(position) is not int or not 1 <= position <= len(rows):
            return notice(f"Danh sách từ vựng có {len(rows)} mục. Hãy chọn số từ 1 đến {len(rows)}.")
        selected = dict(rows[position - 1])
        if not selected.get("word") or not selected.get("graph"):
            return notice(list_notice)
        grade, volume = int(selected.get("grade") or 0), int(selected.get("volume") or 0)
        if grade not in range(1, 13) or volume not in (1, 2):
            return notice(list_notice)
        if any(
            (type(g) is int and g != grade) or (type(v) is int and v != volume)
            or (type(u) is int and u != unit)
            or (anchor is not None and anchor["list_message_id"] != list_id)
            for g,v,u,anchor in intervening
        ):
            return notice(list_notice)
        checks = [(_UNIT, unit), (_GRADE, grade), (_VOLUME, volume)]
        if any(int(m.group(1)) != expected
               for pattern,expected in checks for m in pattern.finditer(normalized)):
            return notice("Danh sách gần nhất không thuộc lớp, tập hoặc Unit vừa hỏi. "
                          "Hãy liệt kê từ vựng của bài đó trước.")
        selected = _source_blocks(selected, meta["evidence"])
        return VocabularyNavigationResult(position, selected, unit, list_id)
    return notice(list_notice)


def resolve_recent_vocab_position(question: str, earlier: list[dict], *,
                                  max_assistant_turns: int = 3):
    """Compatibility wrapper for callers that need only successful positions."""
    result = resolve_vocabulary_navigation(question, earlier,
                                          max_assistant_turns=max_assistant_turns)
    if result is not None and result.row is not None:
        return result.position, result.row, result.unit
    return None


def anchored_physical_row(row: dict) -> dict | None:
    """Rebind a printed headword to its ACTUAL matching physical SourceBlock.

    The original Wordlist may point at the first cell of a printed group.
    Accept only SHA+page-matched blocks from its persisted evidence inventory;
    never invent a word or use its unverified OCR gloss to prove membership.
    """
    from src.rag.kb_adapter import KBDataReader
    try:
        grade = int(row["grade"])
        volume = int(row["volume"])
        page = int(row["page"])
        reader = KBDataReader()
        source = reader.registered_source(grade,volume)
        if row["graph"] != "urn:alphamini:kb-v3:source:" + source.source_sha256:
            return None
        blocks=[row["block"]]
        for ident in row.get("source_blocks") or []:
            if isinstance(ident,str) and ident not in blocks:
                blocks.append(ident)
        # The original source block is mandatory evidence of the group;
        # all alternatives must be from the same verified list and page.
        matched_page=next(
            (p for p in reader._dataset(source).get("pages") or []
             if int(p.get("page_number") or 0)==page),None)
        if matched_page is None:
            return None
        physical={str(b.get("block_id")):b
                  for b in matched_page.get("blocks") or []}
        if row["block"] not in physical:
            return None
        word=str(row["word"]).casefold().strip()
        if not word or not re.fullmatch(r"[a-z][a-z' -]{0,75}",word):
            return None
        for candidate_id in blocks:
            original=physical.get(candidate_id)
            if original is None:continue
            label=str(original.get("normalized_text") or "").casefold()
            if re.search(r"(?<![a-z])"+re.escape(word)+r"(?![a-z])",label):
                anchored=dict(row,block=candidate_id,
                              label=str(original.get("normalized_text") or ""))
                return anchored
    except (OSError,ValueError,TypeError,KeyError):
        pass
    return None


def verify_physical_row(row: dict) -> bool:
    return anchored_physical_row(row) is not None


def ordinal_answer(position: int, row: dict, unit: int) -> str:
    grade, volume, page = (int(row[k]) for k in ("grade", "volume", "page"))
    meaning = str(row.get("meaning") or "").strip()
    pronunciation = str(row.get("pronunciation") or "").strip()
    ipa_label = ("Phiên âm tham khảo Anh-Anh" if row.get("pronunciation_status") == "ipa_reference_en_gb_not_printed" else "Phiên âm")
    return (
        f'Từ “{row["word"]}”:\n\n'
        f"Trong danh sách từ vựng Unit {unit} lớp {grade}, từ số {position} "
        f"là **{row['word']}**.\n\n"
        + (f"- **Nghĩa:** {meaning}\n" if meaning else "")
        + (f"- **{ipa_label}:** {pronunciation}"
           + (" *(OCR)*" if row.get("pronunciation_status") ==
              "source_ocr_unchecked" else "") + "\n" if pronunciation else "")
        + f"- **Nguồn:** Lớp {grade}, tập {volume}, trang PDF {page}."
    )
