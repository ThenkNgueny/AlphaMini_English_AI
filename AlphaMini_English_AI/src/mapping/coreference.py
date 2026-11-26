"""M03.4 — Coreference resolution (rule-based, phạm vi hẹp).

Vấn đề
------
Đặc tả M03.4 yêu cầu đánh giá khả năng xử lý đại từ, tham chiếu ngược và
tham chiếu tới cụm danh từ trước đó, với điều kiện rõ ràng: *"nếu không
đủ căn cứ để giải quyết tham chiếu thì phải giữ trạng thái chưa xác
định"*.

Trước PHASE 31 không có bước này: "It is brown." được publish như một
câu ví dụ mà không ai biết "It" chỉ "a school bag" ở câu trước.

Phạm vi
-------
Hai phạm vi, cả hai đều **có bằng chứng trong nguồn**:

* **block** — đại từ và tiền tố nằm trong *cùng một* bản ghi.
* **dialogue** — đại từ nằm ở lượt nói sau, tiền tố ở lượt nói trước,
  trong cùng một đoạn hội thoại.

Không vượt ra ngoài: bản ghi ở trang khác không phải bằng chứng.

Căn cứ giải quyết
------------------
* ``it`` → cụm danh từ **không phải tên riêng** ("a school bag").  Khi
  có nhiều cụm, đại từ chỉ cụm **gần nhất**.
* ``they`` → cụm danh từ **số nhiều**: danh từ số nhiều ("peacocks"),
  cụm có "and many", hoặc **hai** cụm nối bằng "and" ("a monkey and a
  tiger" — hai vật).
* ``he / she / his / her / him`` → tiền tố là **tên riêng**, nhưng nguồn
  **không** nói cho biết tên đó là nam hay nữ ⇒ **không đủ căn cứ** ⇒
  giữ trạng thái chưa xác định.

Mỗi đại từ đều được **báo cáo** — kể cả khi không giải quyết được — vì
đặc tả yêu cầu giữ trạng thái chưa xác định chứ không im lặng bỏ qua.

Module này **rule-based**, không dùng LLM, và không hard-code tên sách /
số trang / nội dung sách thật.

Layer: src/mapping/coreference.py
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

__version__ = "1.0.0"


#: Marker cho "chưa xác định" — đặc tả yêu cầu **giữ** trạng thái này,
#: không được im lặng bỏ qua.
UNRESOLVED: str = "unresolved"


#: Đại từ và cách chúng được giải quyết.
#:
#: ``"it"`` không chỉ người; ``"they"`` chỉ sự nhiều; ``"he/she/his/her/
#: him"`` cần biết giới tính của tên — mà nguồn không nói.
_ANAPHOR_KINDS: dict[str, str] = {
    "it": "thing",
    "they": "plural",
    "he": "person",
    "him": "person",
    "his": "person",
    "she": "person",
    "her": "person",
}

_PRONOUN_RE = re.compile(
    r"\b(" + "|".join(sorted(_ANAPHOR_KINDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[A-Za-zÀ-ỹĐđ]+(?:'[A-Za-z]+)?")

#: Mạo từ đứng trước danh từ — mở đầu một cụm danh từ đếm được.
_DETERMINERS = frozenset({
    "a", "an", "my", "your", "his", "her", "its", "our", "their",
})

#: Từ chức năng / chỉ dẫn — không phải tên riêng, và không được nằm
#: trong cụm danh từ.
_FUNCTION_WORDS = frozenset({
    "a", "an", "the", "is", "are", "am", "was", "were", "be", "been",
    "do", "does", "did", "have", "has", "had", "can", "could", "will",
    "would", "shall", "should", "may", "might", "must", "and", "or", "but",
    "not", "no", "yes", "i", "you", "we", "they", "he", "she", "it",
    "this", "that", "these", "those", "my", "your", "his", "her", "its",
    "our", "their", "in", "on", "at", "to", "for", "with", "from", "by",
    "of", "up", "down", "out", "there", "here", "what", "where", "who",
    "how", "many", "much", "some", "any", "all", "very", "so", "too",
    "also", "like", "look", "listen", "read", "write", "draw", "colour",
    "color", "number", "circle", "tick", "answer", "name", "word",
    "words", "let's", "ok", "okay", "more", "now", "one", "two",
    "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "them", "us", "me", "him", "whose", "which",
})

#: Danh từ số nhiều — dấu hiệu rõ ràng nhất của cụm số nhiều.
_PLURAL_NOUNS = frozenset({
    "monkeys", "tigers", "peacocks", "animals", "birds", "dogs", "cats",
    "children", "friends", "students", "teachers", "books", "pens",
    "pencils", "rulers", "bags", "toys", "balls", "bikes", "shoes",
    "clothes", "things", "clocks", "windows", "keys", "cups", "glasses",
    "boxes", "flowers", "trees", "houses", "shops", "cars", "buses",
    "planes", "boats", "trains", "photos", "pictures", "letters", "cards",
    "games", "sports", "rackets", "shorts", "socks", "trousers", "ants",
    "bees", "butterflies", "fish", "sheep", "feet", "kites", "dolls",
    "crayons", "rubbers", "pencil", "notebooks", "bags",
})


@dataclass(frozen=True)
class Coreference:
    """Một tham chiếu đã được phân tích.

    Attributes:
        pronoun: đại từ được thấy ("it", "they", "he"…).
        antecedent: cụm danh từ **ứng viên** trước đại từ — ``None`` khi
            không có ứng viên nào trong phạm vi.
        scope: phạm vi đã dùng ("block" hoặc "dialogue").
        resolved: ``True`` khi đã đủ căn cứ để gắn đại từ với ứng viên.
        evidence: mã bằng chứng cho biết vì sao được (hoặc không được)
            giải quyết.
    """

    pronoun: str
    antecedent: str | None
    scope: str
    resolved: bool
    evidence: str = ""

    @property
    def state(self) -> str:
        """Trạng thái: "resolved", hoặc ``UNRESOLVED``."""
        return "resolved" if self.resolved else UNRESOLVED


def _tokens(text: str) -> list[str]:
    return [m.group(0) for m in _TOKEN_RE.finditer(text or "")]


def _is_proper_name(word: str) -> bool:
    """Một từ viết hoa, không phải từ chức năng."""
    if not word:
        return False
    if word.lower() in _FUNCTION_WORDS:
        return False
    return word[0].isupper()


def _countable_phrases(text: str) -> list[str]:
    """Các cụm danh từ đếm được, theo thứ tự xuất hiện.

    Cụm được dựng bằng **token**, không bằng regex: regex với ``{0,2}`` nuốt
    cả từ chức năng và cắt "a monkey and a tiger" thành "a monkey and a".

    Mỗi cụm giữ **mạo từ** ("a school bag") và **không** gộp hai danh từ
    nối bằng "and": "I have a school bag and a pen" có **hai** cụm, và
    đại từ "it" chỉ cụm gần nhất.
    """
    tokens = _tokens(text)
    out: list[str] = []
    index = 0
    while index < len(tokens):
        if tokens[index].lower() not in _DETERMINERS:
            index += 1
            continue
        determiner = tokens[index]
        index += 1
        if index >= len(tokens) or tokens[index].lower() in _FUNCTION_WORDS:
            # A determiner without a noun is not a noun phrase.
            continue
        phrase = [determiner, tokens[index]]
        index += 1
        # Up to two more content words ("a pencil case").
        while (
            index < len(tokens)
            and len(phrase) < 3
            and tokens[index].lower() not in _FUNCTION_WORDS
        ):
            phrase.append(tokens[index])
            index += 1
        out.append(" ".join(phrase))
    return out


def _proper_names(text: str) -> list[str]:
    """Các tên riêng trong câu (giữ nguyên viết hoa)."""
    out: list[str] = []
    for m in re.finditer(r"\b([A-Z][a-zà-ỹ]{2,})\b", text or ""):
        name = m.group(1)
        if _is_proper_name(name):
            out.append(name)
    return out


def _is_coordinated(head: str, phrases: Sequence[str]) -> bool:
    """Hai cụm danh từ cuối có nối bằng "and" không?

    "I have a school bag and a pen" ⇒ ``True`` — hai vật, nên "they" chỉ
    được cả hai.
    """
    if len(phrases) < 2:
        return False
    lowered = (head or "").lower()
    first_end = lowered.find(phrases[-2].lower())
    if first_end < 0:
        return False
    second_start = lowered.find(phrases[-1].lower(), first_end + 1)
    if second_start < 0:
        return False
    between = lowered[first_end + len(phrases[-2]) : second_start]
    return "and" in between


def _has_plural_marker(head: str, phrases: Sequence[str]) -> bool:
    """Cụm trước đại từ có dấu hiệu số nhiều không.

    * danh từ cuối cùng số nhiều ("a tiger and many peacocks");
    * nguồn in ra "and many" — dấu hiệu số nhiều;
    * **hai** cụm danh từ nối bằng "and" ("a monkey and a tiger").
    """
    lowered = (head or "").lower()
    if " and many " in lowered:
        return True
    if not phrases:
        return False
    last = _tokens(phrases[-1])
    if last and last[-1].lower() in _PLURAL_NOUNS:
        return True
    return _is_coordinated(head, phrases)


def _first_pronoun(text: str) -> tuple[str, int] | None:
    """Đại từ đầu tiên trong câu (kèm vị trí)."""
    m = _PRONOUN_RE.search(text or "")
    if m is None:
        return None
    return m.group(1).lower(), m.start()


@dataclass(frozen=True)
class _Context:
    """Bối cảnh trước đại từ, đủ để quyết định."""

    head: str
    phrases: tuple[str, ...]
    names: tuple[str, ...]


def _context_before(text: str, position: int) -> _Context:
    """Thu thập bối cảnh trước vị trí đại từ."""
    head = text[:position]
    return _Context(
        head=head,
        phrases=tuple(_countable_phrases(head)),
        names=tuple(_proper_names(head)),
    )


def _antecedent_for(kind: str, context: _Context) -> str | None:
    """Ứng viên tiền tố cho loại đại từ.

    * ``thing`` — cụm danh từ gần nhất ("a pen");
    * ``plural`` — cả cặp cụm khi hai cụm được nối ("a monkey and a
      tiger"), nếu không thì cụm gần nhất;
    * ``person`` — tên riêng gần nhất ("Ben").
    """
    if kind == "person":
        return context.names[-1] if context.names else None
    if not context.phrases:
        return None
    if kind == "plural" and _is_coordinated(context.head, context.phrases):
        return " ".join(context.phrases[-2:])
    return context.phrases[-1]


def _resolve_for_kind(
    kind: str,
    antecedent: str | None,
    context: _Context,
) -> tuple[bool, str]:
    """Đủ căn cứ để gắn đại từ với ứng viên không?

    Returns:
        ``(resolved, evidence)``.
    """
    if antecedent is None:
        return False, "no_antecedent"
    if kind == "thing":
        words = _tokens(antecedent)
        if words and _is_proper_name(words[-1]):
            # "It" does not refer to a person in English.
            return False, "proper_name_not_it"
        return True, "countable_phrase"
    if kind == "plural":
        if not _has_plural_marker(context.head, context.phrases):
            return False, "antecedent_not_plural"
        return True, "plural_phrase"
    # kind == "person"
    if not _proper_names(antecedent):
        return False, "antecedent_not_a_name"
    # The source does not say whether the name is male or female, so the
    # reference cannot be resolved — the state stays unknown (M03.4).
    return False, "gender_unknown"


def resolve_coreference_in_block(text: str) -> Coreference | None:
    """Giải quyết tham chiếu trong *một* bản ghi.

    Args:
        text: nội dung bản ghi.

    Returns:
        :class:`Coreference` nếu bản ghi có đại từ, ``None`` nếu không.
        Đại từ không giải quyết được vẫn được trả về với
        ``resolved=False`` — trạng thái chưa xác định được **giữ**.
    """
    if not text or not text.strip():
        return None
    found = _first_pronoun(text)
    if found is None:
        return None
    pronoun, position = found
    kind = _ANAPHOR_KINDS[pronoun]
    context = _context_before(text, position)
    antecedent = _antecedent_for(kind, context)
    resolved, evidence = _resolve_for_kind(kind, antecedent, context)
    return Coreference(
        pronoun=pronoun,
        antecedent=antecedent,
        scope="block",
        resolved=resolved,
        evidence=evidence,
    )


def resolve_coreference_in_dialogue(
    turns: Sequence[str],
) -> Coreference | None:
    """Giải quyết tham chiếu giữa các lượt nói của một hội thoại.

    Tiền tố phải nằm ở lượt nói **trước**; lượt nói sau không phải
    bằng chứng.

    Args:
        turns: các lượt nói theo thứ tự đọc.

    Returns:
        :class:`Coreference` nếu có lượt nói chứa đại từ, ``None`` nếu
        không.
    """
    lines = [t for t in (turns or []) if t and t.strip()]
    for index, turn in enumerate(lines):
        found = _first_pronoun(turn)
        if found is None:
            continue
        pronoun, _position = found
        kind = _ANAPHOR_KINDS[pronoun]
        previous = lines[index - 1] if index > 0 else ""
        context = _context_before(previous, len(previous))
        antecedent = _antecedent_for(kind, context)
        resolved, evidence = _resolve_for_kind(kind, antecedent, context)
        return Coreference(
            pronoun=pronoun,
            antecedent=antecedent,
            scope="dialogue",
            resolved=resolved,
            evidence=evidence,
        )
    return None


def resolve_coreferences(
    records: Iterable[dict],
) -> list[Coreference]:
    """Giải quyết tham chiếu cho nhiều bản ghi.

    Args:
        records: các bản ghi; mỗi bản ghi có ``kind`` và:

        * ``text`` — nội dung (cho phạm vi "block");
        * ``turns`` — danh sách lượt nói (cho phạm vi "dialogue").

    Returns:
        Danh sách :class:`Coreference` — một mục cho mỗi bản ghi **có**
        đại từ.
    """
    out: list[Coreference] = []
    for record in records or []:
        kind = str(record.get("kind") or "")
        if kind == "dialogue":
            resolution = resolve_coreference_in_dialogue(
                list(record.get("turns") or [])
            )
        else:
            resolution = resolve_coreference_in_block(
                str(record.get("text") or "")
            )
        if resolution is not None:
            out.append(resolution)
    return out


__all__ = [
    "Coreference",
    "UNRESOLVED",
    "resolve_coreference_in_block",
    "resolve_coreference_in_dialogue",
    "resolve_coreferences",
]
