"""M05.2 — Relation extraction (rule-based, evidence-bound).

Vấn đề
-------
Trước PHASE 31 tầng mapping chỉ publish từng entity **độc lập**: không
entity nào trỏ tới entity khác ngoài link cấu trúc (``ex:relatedTo`` →
Track / Lesson).  Đặc tả M05.2 yêu cầu *"phân tích và biểu diễn những
quan hệ thực sự có trong dữ liệu"* và *"không được tự ý tạo ra quan hệ
mà câu nguồn không hỗ trợ"*.

Quan hệ có bằng chứng thật trong corpus này
-------------------------------------------
Một mục từ vựng được dạy ở trang N và một câu **dùng từ đó** ở cùng
trang N.  "cooking" được dạy ở trang 36, và "I like cooking." được in
ngay bên dưới — đó là quan hệ *vocabulary → example* mà sách thể hiện.

Chỗ để nằm trong ontology
-------------------------
``ex:exampleSentence`` đã khai báo với ``rdfs:domain ex:VocabularyItem``
và shape ``ex:VocabularyItemShape`` đã ràng buộc nó (``sh:maxCount 1``,
Literal).  Vì vậy M05.2 **không thêm** class hay property nào — ontology
đã commit là nguồn sự thật (M04.2 / AC-06 "không tạo class/property
không có căn cứ").

Nguyên tắc
----------
* Quan hệ chỉ được sinh khi **nguồn in ra** quan hệ đó: headword phải
  xuất hiện trong câu (token nguyên vẹn, không phải chuỗi con) và câu
  phải ở **một trang mà headword cũng được in** — headword có thể nằm ở
  nhiều trang (M03.3), khi đó mọi trang đó đều là phạm vi hợp lệ.
* Không có ứng viên ⇒ **không** có quan hệ.  Thiếu bằng chứng là "không
  có quan hệ", không phải "chưa biết".
* Một mục từ vựng nhận **một** câu ví dụ — ``sh:maxCount 1`` không cho
  phép nhiều hơn.

Layer: src/mapping/relation_extractor.py
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from src.mapping.entity_extractor import EntitySuggestion

__version__ = "1.1.0"


#: Loại nội dung **được dạy** — chỉ những loại này mới là "câu ví dụ".
#: Chỉ dẫn ("Listen and number.") và bài tập ("1. cooking") không phải
#: câu dùng từ vựng.
EXAMPLE_KINDS: tuple[str, ...] = (
    "example_sentence",
    "sentence_pattern",
    "dialogue",
)

#: Thứ tự ưu tiên khi nhiều ứng viên khớp: câu ví dụ thật hơn hội thoại,
#: mẫu câu ở giữa.  Đây là *thứ tự loại nội dung*, không phải tên sách.
_KIND_PRIORITY: dict[str, int] = {
    "example_sentence": 0,
    "sentence_pattern": 1,
    "dialogue": 2,
}

#: Số từ tối thiểu để một câu được coi là *câu* chứ không phải từ đơn
#: lặp lại ("Painting." là một từ — nó không phải câu ví dụ).
_MIN_SENTENCE_TOKENS = 2

_WORD_RE = re.compile(r"[A-Za-zÀ-ỹĐđ]+(?:'[A-Za-z]+)?")


@dataclass(frozen=True)
class ExtractedRelation:
    """Một quan hệ có bằng chứng, sẵn sàng publish thành RDF triple.

    Attributes:
        subject_instance_uri: entity nguồn (mục từ vựng).
        object_instance_uri: entity đích (câu ví dụ).
        object_label: nội dung câu ví dụ — giá trị literal mà quan hệ
            được publish (``ex:exampleSentence`` là datatype property).
        relation: tên property trong ontology.
        evidence: mã bằng chứng để truy ngược vì sao quan hệ tồn tại.
        source_block_id: block của câu ví dụ — nơi quan hệ được đọc ra.
    """

    subject_instance_uri: str
    object_instance_uri: str
    object_label: str
    relation: str
    evidence: str
    source_block_id: str = ""


def _tokens(text: str) -> list[str]:
    """Các từ của câu, đã hạ chữ thường."""
    return [m.group(0).lower() for m in _WORD_RE.finditer(text or "")]


def _mentions(text: str, phrase: str) -> bool:
    """``phrase`` có xuất hiện trong ``text`` như một cụm từ nguyên vẹn?

    So khớp theo **token**, không theo chuỗi con: "run" không khớp
    "running", và "play volleyball" chỉ khớp khi **cả hai** từ có mặt
    liên nhau.
    """
    words = _tokens(phrase)
    if not words:
        return False
    haystack = _tokens(text)
    n = len(words)
    if n > len(haystack):
        return False
    for i in range(len(haystack) - n + 1):
        if haystack[i : i + n] == words:
            return True
    return False


def _is_sentence(text: str) -> bool:
    """Câu dạng được có ít nhất hai từ.

    Một từ đơn ("Painting.") không phải câu — nó là mảnh vỡ của bảng, và
    dùng nó làm "câu ví dụ" sẽ tạo quan hệ không có ý nghĩa.
    """
    return len(_tokens(text)) >= _MIN_SENTENCE_TOKENS


def _scope_pages(entity: EntitySuggestion) -> tuple[int, ...]:
    """Các trang mà entity **thực sự** xuất hiện.

    M03.3 cho một entity nhiều trang: ``page_numbers`` là union của mọi
    trang mà headword được in.  Quan hệ phải được tìm trên **mọi** trang
    đó — bỏ qua các trang còn lại là mất quan hệ có bằng chứng thật.

    Entity chưa qua bước gộp (không có ``page_numbers``) dùng trang
    chính của nó.
    """
    pages = tuple(getattr(entity, "page_numbers", ()) or ())
    if pages:
        return pages
    return (int(entity.page_number or 0),)


def _candidate_rank(entity: EntitySuggestion) -> tuple[int, int, int]:
    """Thứ tự ưu tiên của một ứng viên: nhỏ hơn là tốt hơn.

    1. loại nội dung (``example_sentence`` trước ``dialogue``);
    2. câu **dài** hơn — câu đầy đủ đưa nhiều ngữ cảnh hơn mảnh vỡ;
    3. thứ tự đọc — ổn định, không ngẫu nhiên.
    """
    return (
        _KIND_PRIORITY.get(entity.kind, len(_KIND_PRIORITY)),
        -len(_tokens(entity.label)),
        entity.reading_order,
    )


def extract_relations(
    entities: Sequence[EntitySuggestion],
) -> list[ExtractedRelation]:
    """Trích các quan hệ có bằng chứng từ danh sách entity.

    Bằng chứng: **headword_mention** — headword xuất hiện trực tiếp trong
    câu, trên **một trang mà headword cũng được in** (một entity có thể
    nằm ở nhiều trang — M03.3).

    M03.4 (coreference) **không** mở thêm quan hệ nào ở đây, và điều đó
    được **đo** trên corpus thật: khi headword nằm trong lượt nói trước
    thì nhắc trực tiếp đã bắt được trước; khi lượt nói chỉ dùng đại từ
    thì M03.4 giữ trạng thái *chưa xác định* và quan hệ **không** được
    bịa ra.  Vì vậy ở tầng này chỉ có một loại bằng chứng.

    Args:
        entities: các entity đã trích (vocabulary + nội dung dạy được).

    Returns:
        Danh sách :class:`ExtractedRelation` — mỗi mục từ vựng có tối đa
        một quan hệ ``exampleSentence``.
    """
    items = list(entities)

    vocabularies = [e for e in items if e.kind == "vocabulary"]
    if not vocabularies:
        return []

    candidates = [
        e
        for e in items
        if e.kind in EXAMPLE_KINDS and _is_sentence(e.label)
    ]
    if not candidates:
        return []

    by_page: dict[int, list[EntitySuggestion]] = {}
    for e in candidates:
        for page in _scope_pages(e):
            by_page.setdefault(page, []).append(e)

    relations: list[ExtractedRelation] = []
    for vocab in vocabularies:
        best: EntitySuggestion | None = None
        # The headword and the sentence must share **a page**: the page
        # the entity is printed on and the page the sentence is printed
        # on.  Both sides may be a multi-page entity (M03.3), so the
        # scope is the union of their pages.
        for page in _scope_pages(vocab):
            for candidate in by_page.get(page, []):
                if not _mentions(candidate.label, vocab.label):
                    continue
                if best is None or _candidate_rank(candidate) < _candidate_rank(best):
                    best = candidate
        if best is None:
            # Không có ứng viên nào khớp ⇒ không có quan hệ.  Không sinh
            # quan hệ "chờ xác nhận": quan hệ không có bằng chứng thì
            # không được publish.
            continue
        relations.append(
            ExtractedRelation(
                subject_instance_uri=vocab.instance_uri,
                object_instance_uri=best.instance_uri,
                object_label=best.label,
                relation="exampleSentence",
                evidence="headword_mention",
                source_block_id=best.block_id,
            )
        )
    return relations


def relations_by_subject(
    relations: Iterable[ExtractedRelation],
) -> dict[str, list[ExtractedRelation]]:
    """Nhóm quan hệ theo entity nguồn."""
    out: dict[str, list[ExtractedRelation]] = {}
    for rel in relations:
        out.setdefault(rel.subject_instance_uri, []).append(rel)
    return out


__all__ = [
    "ExtractedRelation",
    "EXAMPLE_KINDS",
    "extract_relations",
    "relations_by_subject",
]
