"""Kiểm tra tính đầy đủ và trung thực của câu trả lời — M09.2 / M09.3.

Vì sao module này tồn tại
------------------------
Tầng QA (:mod:`src.question_answering`) **sinh** câu trả lời, nhưng
trước M09 không có bước nào **kiểm tra** nó.  Đặc tả yêu cầu hai lớp
kiểm tra độc lập trước khi trả lời:

* **M09.2 Answer Completeness** — câu trả lời đã đáp đủ mọi thành phần
  mà câu hỏi yêu cầu chưa? có bỏ sót thành phần quan trọng không?
* **M09.3 Answer Faithfulness** — mọi khẳng định trong câu trả lời có
  bám theo bằng chứng đã truy xuất không? có tự thêm thông tin, đổi
  nghĩa hay nhầm ngữ cảnh không?

Một câu trả lời lệch (nhầm sách, bỏ sót phần bị hỏi, tự thêm một mục
từ vựng) đi qua toàn bộ pipeline mà không ai chặn được.  Module này là
lớp chặn đó.

Nguyên tắc
----------
* **Rule-based**, không LLM: kiểm tra bằng so khớp chuỗi và đếm.
* **Không hard-code** tên sách / số trang / headword: mọi ngưỡng và
  mẫu đều suy ra từ dữ liệu đầu vào.
* **Không bịa**: khi không đủ bằng chứng để kết luận, module báo
  ``UNKNOWN``-style issue thay vì coi là đúng.
* **Phân biệt rõ** *thiếu* (completeness) với *sai* (faithfulness):
  một câu trả lời nói "KB chưa có dữ liệu" là **trung thực** dù
  **không đầy đủ**.

Kiến trúc
----------
::

    question ──┐
    constraints┤
    rows ──────┼──► verify_answer() ──► AnswerVerification
    answer ────┘                             │
                                             ├─ .complete   (M09.2)
                                             ├─ .faithful   (M09.3)
                                             ├─ .coverage
                                             ├─ .evidence_coverage
                                             └─ .passed     (gate)

Cổng ``.passed`` là điều kiện để câu trả lời được **đưa ra**; xem
:func:`src.question_answering.service.QAService.ask` — mọi câu trả lời
đều đi qua cổng này, và một câu trả lời không đạt vẫn được trả về
kèm cảnh báo minh bạch (không giấu nhẹm điều kiện của người dùng).
"""

from __future__ import annotations

__version__ = "1.1.0"

import re
from dataclasses import dataclass, field

#: Số ký tự tối thiểu để một mục trong câu trả lời được coi là một
#: khẳng định có thể đối chiếu với bằng chứng.  Mục ngắn hơn thế
#: (một chữ cái, một dấu phẩy) không đủ thông tin để gọi là "sai".
MIN_CLAIM_LENGTH = 3

#: Cách câu trả lời thường gạch đầu mục.
_BULLET_RE = re.compile(r"^\s*[-*•]\s*", re.MULTILINE)

#: Một số đếm kèm đơn vị: "12 từ", "2 unit", "3 câu".
_COUNT_CLAIM_RE = re.compile(
    r"\b(\d+)\s*(?:từ|words?|unit|units|câu|sentences?|mục|items?)\b",
    re.IGNORECASE,
)

#: Cụm nói rằng KB **không** có dữ liệu — đây là câu trả lời trung
#: thực, không phải một khẳng định nội dung.
_NO_DATA_RE = re.compile(
    r"chưa\s+có\s+dữ\s+liệu|không\s+có\s+dữ\s+liệu|chưa\s+biết|"
    r"chưa\s+hỗ\s+trợ|không\s+tìm\s+thấy|chưa\s+được\s+nạp",
    re.IGNORECASE,
)

#: Một dòng **nguồn** ("Nguồn: trang 12; nguồn: book.pdf") — nó nêu
#: nơi câu trả lời đến từ đâu, không phải một khẳng định nội dung.
_PROVENANCE_LINE_RE = re.compile(
    r"^\s*(?:nguồn|source|nhan\s+nguồn)\s*:", re.IGNORECASE
)

#: Cụm nói rằng câu trả lời là **suy luận**, không phải trích nguyên
#: văn.  Một câu trả lời có suy luận vẫn trung thực nếu nói rõ.
_INFERENCE_RE = re.compile(
    r"suy\s+luận|dự\s+đoán|dường\s+như|có\s+thể\s+là|theo\s+ngữ\s+cảnh",
    re.IGNORECASE,
)

#: Nhãn tiếng Việt của từng loại nội dung — dùng để đối chiếu câu
#: trả lời với loại nội dung mà câu hỏi yêu cầu.
_ASPECT_LABELS: dict[str, tuple[str, ...]] = {
    "vocabulary": ("từ vựng", "tu vung", "vocabulary"),
    "dialogue": ("hội thoại", "hoi thoai", "dialogue"),
    "activity": ("hoạt động", "hoat dong", "activity"),
    "exercise": ("bài tập", "bai tap", "exercise"),
    "track": ("track",),
    "review": ("ôn tập", "on tap", "review"),
    "grammar": ("ngữ pháp", "ngu phap", "grammar"),
    "sentence": ("mẫu câu", "câu", "sentence"),
    "topic": ("chủ đề", "chu de", "topic"),
    "lesson": ("bài học", "bai hoc", "lesson"),
}


def _norm(text: str) -> str:
    """Normalise for comparison: case-fold, collapse whitespace."""
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _claims(answer_text: str) -> list[str]:
    """The **content claims** of an answer — its bullet items.

    Only the bullet items are claims about *content*: the answer builder
    prints the retrieved items as bullets, and everything else it writes
    is commentary ("Thuộc Unit: …", "Nguồn: …", "Lưu ý: …").  A
    commentary line is not checked against the evidence, otherwise the
    answer would be punished for its own explanation.
    """
    text = (answer_text or "").strip()
    if not text:
        return []
    claims: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if not _BULLET_RE.match(stripped):
            continue
        line = _BULLET_RE.sub("", stripped).strip().strip("*` ").strip()
        # Underlines encode letters that pupils must fill in: "_uiz",
        # "___illage", "___, please!". Never strip them as Markdown.
        if not line:
            continue
        # A provenance footer is not a content claim.
        if _PROVENANCE_LINE_RE.match(line):
            continue
        # A heading ("**Từ vựng**:") is not a content claim.
        if line.endswith(":") and len(line) <= 60:
            continue
        if len(line) < MIN_CLAIM_LENGTH:
            continue
        claims.append(line)
    return claims


def _tokens_of(text: str) -> list[str]:
    """The comparable tokens of a text: case-folded, without the
    punctuation that only marks the boundary of the word."""
    out: list[str] = []
    for token in (text or "").split():
        cleaned = token.strip(".,;:!?\"'()[]{}…").lower()
        if cleaned:
            out.append(cleaned)
    return out


def _mentions_any(text: str, labels: list[str]) -> bool:
    """True when ``text`` mentions one of the evidence labels.

    The match is **token based**, not a substring test: the claim
    "pineapple" must not count as a mention of the evidence label
    "apple" just because the characters are there.  A label matches
    when every one of its words is present in the claim, so "an apple
    a day" still matches the label "apple" and "A: What colour is
    it?" still matches the label "A:".
    """
    claim_tokens = _tokens_of(text)
    if not claim_tokens:
        return False
    claim_set = set(claim_tokens)
    for label in labels:
        label_tokens = _tokens_of(label)
        if not label_tokens:
            continue
        if all(token in claim_set for token in label_tokens):
            return True
    return False


def _row_labels(rows: list[dict[str, str]]) -> list[str]:
    """The human-readable label of every retrieved row."""
    out: list[str] = []
    for row in rows or []:
        for key in ("label", "text", "unitTitle", "vocab", "lemma"):
            value = (row.get(key) or "").strip()
            if value:
                out.append(value)
                break
    return out


def _pages_of(rows: list[dict[str, str]]) -> list[str]:
    out: list[str] = []
    for row in rows or []:
        page = (row.get("pageNum") or row.get("page") or "").strip()
        if page and page not in out:
            out.append(page)
    return out


@dataclass
class AnswerVerification:
    """The verdict of the completeness / faithfulness check.

    Attributes:
        complete: every aspect the question asked for is answered.
        missing_aspects: the content types the question asked for that
            the answer does not cover.
        faithful: no claim in the answer contradicts the evidence.
        issues: human-readable problems (each one names what is
            wrong).
        issue_codes: the machine-readable code of each issue
            (``empty_answer``, ``scope_mismatch``, ``unsupported_claim``,
            ``unsupported_count``, ``missing_provenance``).
        coverage: fraction of the asked aspects that are covered.
        evidence_coverage: fraction of the retrieved rows that the
            answer actually mentions.
        unused_evidence: the retrieved rows the answer never mentions.
    """

    complete: bool
    faithful: bool
    missing_aspects: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    issue_codes: list[str] = field(default_factory=list)
    coverage: float = 0.0
    evidence_coverage: float = 0.0
    unused_evidence: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """The gate: an answer may only be delivered complete *and* faithful."""
        return self.complete and self.faithful

    @property
    def warnings(self) -> list[str]:
        """Human-readable summary of what went wrong."""
        out: list[str] = []
        if self.missing_aspects:
            out.append(
                "Thiếu: " + ", ".join(self.missing_aspects)
            )
        out.extend(self.issues)
        return out

    def to_dict(self) -> dict[str, object]:
        return {
            "complete": self.complete,
            "faithful": self.faithful,
            "missing_aspects": list(self.missing_aspects),
            "issues": list(self.issues),
            "issue_codes": list(self.issue_codes),
            "coverage": self.coverage,
            "evidence_coverage": self.evidence_coverage,
            "unused_evidence": list(self.unused_evidence),
            "passed": self.passed,
        }


def _aspect_present(aspect: str, answer_text: str, rows: list[dict[str, str]]) -> bool:
    """True when the answer (or its evidence) covers ``aspect``.

    The answer may cover an aspect either by **naming** it (the section
    heading) or by **showing** it (a row of that kind is in the
    evidence and the answer mentions the row's label).

    An aspect with **no evidence at all** is never covered: an answer
    that says "the KB has no vocabulary for this page" is *honest*, but
    it did not answer the question — the answer stays **incomplete**.
    """
    if not rows:
        # Nothing was retrieved: no aspect could be answered.
        return False

    answer = _norm(answer_text)
    labels = _ASPECT_LABELS.get(aspect, (aspect,))
    named = any(label and label in answer for label in labels)

    kind_map = {
        "vocabulary": "VocabularyItem",
        "dialogue": "Dialogue",
        "activity": "Activity",
        "exercise": "Exercise",
        "grammar": "GrammarPoint",
        "sentence": "SentencePattern",
        "lesson": "Lesson",
        "topic": "Topic",
        "track": "Track",
        "review": "Review",
    }
    wanted_kind = kind_map.get(aspect)
    if wanted_kind:
        for row in rows:
            kind = (row.get("kind") or "").rsplit("#", 1)[-1].rsplit("/", 1)[-1]
            if kind != wanted_kind:
                continue
            # The row exists — the answer must show it (or name the
            # aspect in its heading).
            if named:
                return True
            for label in _row_labels([row]):
                if label and _norm(label) in answer:
                    return True
        # No row of that kind: the answer may still *name* the aspect,
        # but the evidence does not back it.
        return named

    return named


_SOURCE_PAGE_UNIT_RUNNING_HEAD_RE = re.compile(
    r"^\s*(?:[-•]\s*)?\d{1,3}\s*Unit\s+\d{1,2}\s*[-–—:]\s*\S",
    re.IGNORECASE,
)


def _source_exact_quote(claim: str, rows: list[dict[str, str]]) -> bool:
    """Verbatim source line, including OCR fragments, is not hallucination.

    Only exact case/whitespace/apostrophe normalized equality qualifies;
    a fabricated assertion merely containing a source word still fails.
    """
    def canonical(value: str) -> str:
        return _norm(value).replace("’", "\u0027").replace("‘", "\u0027")
    normalized=canonical(claim)
    return bool(normalized) and any(
        normalized==canonical(label) for label in _row_labels(rows)
    )


def _is_source_count_quote(line: str, rows: list[dict[str, str]]) -> bool:
    stripped=re.sub(r"^\s*[-*•]\s*", "", line).strip()
    return _source_exact_quote(stripped, rows)


def _count_claims(answer_text: str) -> list[int]:
    # Printed footer: "34 Unit 15 - Our health" names page 34 and Unit 15;
    # it does NOT claim that the lesson contains 34 Units. Distinguish
    # textbook source quotations from generated quantitative assertions.
    return [int(m.group(1))
            for line in (answer_text or "").splitlines()
            if not _SOURCE_PAGE_UNIT_RUNNING_HEAD_RE.match(line)
            for m in _COUNT_CLAIM_RE.finditer(line)]


def _count_is_supported(
    claimed: int,
    rows: list[dict[str, str]],
    answer_text: str,
) -> bool:
    """True when a number the answer states is backed by the evidence.

    A number in an answer may count four different things, and each
    of them is legitimate:

    * **every** retrieved row ("Trang 12 có 2 từ vựng");
    * the rows of **one kind** — the answer builder writes the size of
      a section in its heading ("**Từ vựng** (27 mục)");
    * the **distinct** items of one kind — the builder drops a label it
      has already printed, so the heading counts the distinct items of
      the section, not the rows that carry them;
    * the items the answer itself lists (the bullets).

    A number that matches none of them is a count the evidence does
    not support.
    """
    if not rows:
        return True

    if claimed == len(rows):
        return True

    # SPARQL SELECT (COUNT(...) AS ?n) produces ONE binding row whose
    # literal ?n is the aggregate count. Treating its row length (1) as
    # the count falsely flags every correct answer such as "20 Unit".
    # Accept only the exact one-field aggregate; never accept a number
    # merely because a row contains it somewhere in its source text.
    if len(rows) == 1 and set(rows[0]) == {"n"}:
        value = str(rows[0]["n"])
        if value.isdecimal() and int(value) == claimed:
            return True

    by_kind: dict[str, set[str]] = {}
    for row in rows:
        kind = (row.get("kind") or "").rsplit("#", 1)[-1].rsplit("/", 1)[-1]
        labels = by_kind.setdefault(kind, set())
        for key in ("label", "text", "unitTitle", "vocab", "lemma"):
            value = (row.get(key) or "").strip()
            if value:
                labels.add(value)
                break
    if any(claimed == len(labels) for labels in by_kind.values()):
        return True

    listed = len(_claims(answer_text))
    return claimed == listed


def _unresolved_pronouns(rows: list[dict[str, str]]) -> set[str]:
    """The pronouns in the evidence whose antecedent is unknown (M03.4).

    Only the **label** of a row is inspected: that is the text the answer
    quotes.  A pronoun that M03.4 could not resolve is reported so the
    answer can say "the reference is not determinable" instead of
    pretending it knows what the pronoun points at.
    """
    from src.mapping.coreference import resolve_coreference_in_block

    found: set[str] = set()
    for row in rows or []:
        label = str(row.get("label") or "")
        if not label.strip():
            continue
        resolution = resolve_coreference_in_block(label)
        if resolution is None:
            continue
        if not resolution.resolved:
            found.add(resolution.pronoun)
    return found


def verify_answer(
    *,
    question: str = "",
    wanted_content_types: list[str] | None = None,
    rows: list[dict[str, str]] | None = None,
    answer_text: str = "",
    asked_pages: list[int] | None = None,
    evidence_pages: list[str] | None = None,
    require_provenance: bool = False,
) -> AnswerVerification:
    """Check one answer for completeness and faithfulness.

    Args:
        question: the user's question (kept for the report; the aspects
            that matter are ``wanted_content_types``).
        wanted_content_types: the content types the question asked for
            ("vocabulary", "dialogue", …).
        rows: the retrieved evidence rows (SPARQL bindings).
        answer_text: the answer that was built from those rows.
        asked_pages: the pages the question named.
        evidence_pages: the pages the evidence actually comes from
            (defaults to the pages found in ``rows``).
        require_provenance: demand that the answer carries its source
            (page / PDF).

    Returns:
        An :class:`AnswerVerification`.
    """
    rows = rows or []
    wanted = list(wanted_content_types or [])
    answer_text = answer_text or ""
    answer_norm = _norm(answer_text)

    issues: list[str] = []
    codes: list[str] = []
    missing: list[str] = []

    # --- M09.2 completeness ------------------------------------------------
    if not answer_text.strip():
        issues.append("empty_answer: câu trả lời rỗng")
        codes.append("empty_answer")
        missing.extend(wanted or ["answer"])

    for aspect in wanted:
        if not _aspect_present(aspect, answer_text, rows):
            missing.append(aspect)

    # The scope of the answer must be the scope that was asked for.
    if asked_pages:
        asked = {str(p) for p in asked_pages}
        found = set(evidence_pages or _pages_of(rows))
        if found and not (asked & found):
            issues.append(
                "scope_mismatch: hỏi trang "
                + ", ".join(sorted(asked))
                + " nhưng bằng chứng ở trang "
                + ", ".join(sorted(found))
            )
            codes.append("scope_mismatch")

    coverage = 1.0
    if wanted:
        covered = len(wanted) - len([a for a in missing if a in wanted])
        coverage = covered / len(wanted)
    elif answer_text.strip():
        coverage = 1.0
    else:
        coverage = 0.0

    complete = not missing and "scope_mismatch" not in codes

    # --- M09.3 faithfulness ------------------------------------------------
    faithful = True
    labels = [_norm(label) for label in _row_labels(rows)]
    labels = [label for label in labels if label]

    if answer_text.strip() and not _NO_DATA_RE.search(answer_text):
        for claim in _claims(answer_text):
            claim_norm = _norm(claim)
            if not claim_norm:
                continue
            # Exact verbatim SourceBlock quotations can include incomplete
            # fill-in words, punctuation-only fragments, and writing-length
            # instructions. They are source facts, not model assertions.
            if _source_exact_quote(claim, rows):
                continue
            # A count claim must be supported by the number of rows.
            counts = _count_claims(claim)
            if counts:
                claimed = counts[0]
                if rows and not _count_is_supported(claimed, rows, answer_text):
                    faithful = False
                    issues.append(
                        f"unsupported_count: câu trả lời nói {claimed} "
                        f"nhưng bằng chứng có {len(rows)} dòng"
                    )
                    codes.append("unsupported_count")
                continue
            # A line that says it is an inference is not a verbatim
            # claim — it is checked by the evidence-coverage rule below.
            if _INFERENCE_RE.search(claim):
                continue
            if not labels:
                continue
            if _mentions_any(claim_norm, labels):
                continue
            # The claim names something the evidence does not contain.
            #
            # The answer builder prints the retrieved items as bullets,
            # so **every** bullet is a claim about a specific item of the
            # evidence.  A bullet that matches no label of the retrieved
            # rows is therefore a fabrication — and a short bullet (one
            # headword) is the most likely fabrication of all, so the
            # length of the claim is no excuse.
            faithful = False
            issues.append(
                f"unsupported_claim: {claim[:80]!r} không có trong bằng chứng"
            )
            codes.append("unsupported_claim")

    # A count may be stated in prose (not as a bullet) — check the whole
    # answer, not only its list items.
    for line in answer_text.splitlines():
        # A numeral inside an EXACT quoted SourceBlock (e.g. the printed
        # instruction "(40 words)") is not a claimed count of retrieved
        # vocabulary/answer items. Non-source assertions are still checked.
        if _is_source_count_quote(line, rows):
            continue
        for claimed in _count_claims(line):
            if not rows or _count_is_supported(claimed, rows, answer_text):
                continue
            faithful = False
            message = (
                f"unsupported_count: câu trả lời nói {claimed} "
                f"nhưng bằng chứng có {len(rows)} dòng"
            )
            if message not in issues:
                issues.append(message)
                codes.append("unsupported_count")

    if require_provenance:
        has_provenance = bool(
            re.search(
                r"trang\s+\d+|page\s+\d+|\.pdf|nguồn:|source:",
                answer_text,
                re.IGNORECASE,
            )
        )
        if not has_provenance:
            faithful = False
            issues.append("missing_provenance: câu trả lời không nêu nguồn")
            codes.append("missing_provenance")

    # --- evidence coverage --------------------------------------------------
    unused: list[str] = []
    if labels:
        used = 0
        for row in rows:
            row_labels = _row_labels([row])
            if not row_labels:
                continue
            if any(
                _norm(label) and _norm(label) in answer_norm for label in row_labels
            ):
                used += 1
            else:
                unused.append(row_labels[0])
        evidence_coverage = used / len(rows) if rows else 0.0
    else:
        evidence_coverage = 1.0 if not rows else 0.0

    if rows and not answer_text.strip():
        faithful = False
        issues.append(
            "empty_answer: bằng chứng đã truy xuất nhưng câu trả lời rỗng"
        )
        if "empty_answer" not in codes:
            codes.append("empty_answer")

    # --- M03.4: a pronoun in the answer must be resolvable --------------
    #
    # The answer quotes the source.  When the quoted text carries a
    # pronoun whose antecedent is **not** in the same block, the answer
    # hands the user a sentence whose meaning it cannot vouch for.  The
    # reference stays *unknown* (M03.4) — and the answer says so instead
    # of pretending the pronoun points at something.
    unresolved = _unresolved_pronouns(rows)
    # A page-content request asks for verbatim textbook transcription.
    # Quoting a question such as "What number is it?" does not assert
    # that the system has resolved "it". Penalise invented referents,
    # not the faithful reproduction of source language exercises.
    literal_page_request = bool(re.search(
        r"\bwhat(?:\s+is|\u0027s)?\s+on\s+page\s+\d+\b|"
        r"\b(?:nội\s+dung\s+trang|trang\s+\d+\s+có\s+gì)\b",
        question or "", re.IGNORECASE,
    ))
    # A request for the *verbatim* dialogue/exercises/vocabulary of a
    # numbered page likewise quotes the textbook; pronouns in those
    # quotations are not claims about their antecedents. Only suppress
    # this warning when every source label is actually present unchanged
    # in the answer (do not excuse fabricated summaries).
    quoted_page_evidence = (
        bool(re.search(r"\b(?:trang|page)\s+\d+\b", question or "", re.IGNORECASE))
        and bool(re.search(
            r"hội\s*thoại|dialogue|từ\s*vựng|vocab|bài\s*tập|exercise",
            question or "", re.IGNORECASE,
        ))
        and bool(rows)
        and all(
            str(row.get("label") or "").strip().casefold() in answer_text.casefold()
            for row in rows if str(row.get("label") or "").strip()
        )
    )
    # Only a verbatim *question* on a page is exempt here: copying
    # "What number is it?" does not assert what "it" refers to. A plain
    # declarative sentence such as "It is brown." still makes an unresolved
    # claim even when the user asks "What is on page 12?".
    interrogative_page_quote = (
        literal_page_request and bool(rows)
        and all(
            (label := str(row.get("label") or "").strip()).endswith("?")
            and label.casefold() in answer_text.casefold()
            for row in rows
        )
    )
    if (interrogative_page_quote or quoted_page_evidence) and rows and _claims(answer_text):
        unresolved = set()
    if unresolved:
        faithful = False
        issues.append(
            "unresolved_pronoun: câu trả lời chứa đại từ chưa xác định "
            f"({', '.join(sorted(unresolved))})"
        )
        codes.append("unresolved_pronoun")

    return AnswerVerification(
        complete=complete,
        faithful=faithful,
        missing_aspects=missing,
        issues=issues,
        issue_codes=codes,
        coverage=coverage,
        evidence_coverage=evidence_coverage,
        unused_evidence=unused,
    )


__all__ = [
    "AnswerVerification",
    "verify_answer",
]
