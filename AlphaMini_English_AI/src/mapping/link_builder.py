"""Sinh triple liên kết tự động cho KB — Phase 14.

Vấn đề
------
KB graph chỉ phát hành các triple *còn lẻ*::

    ex:Unit   ex:unitNumber  3
    ex:Lesson ex:labelEn     "Lesson 1"

Các link **từ cha tới con** (``ex:hasUnit``, ``ex:hasLesson``,
``ex:hasVocabulary``, ``ex:appearsOnPage`` …) không bao giờ được sinh,
dù ontology đã khai báo chúng và SHACL shapes đã mô tả.  Hệ quả:

* truy vấn "vocabulary nào thuộc Unit 3" phải đi vòng qua
  ``ex:partOfUnit`` ngược chiều;
* ``ex:hasUnit`` / ``ex:hasLesson`` trả về 0 kết quả dù cấu trúc
  sách rõ ràng;
* shape ``ex:UnitShape.sh:hasLesson`` không bao giờ được kiểm tra.

Nguyên nhân
-----------
``src/mapping/triple_builder.py`` chỉ sinh link **đi xuống** theo hệ
từ cấp điều hướng, và link **đi lên** (``ex:partOfUnit``,
``ex:belongsTo``).  Không có bước nào đảo ngược các link đó thành
link cha → con.

Cách sửa
--------
Module này sinh link cha → con **từ cấu trúc đã có**, không cần
hard-code tài liệu:

* ``ex:partOfUnit`` (Lesson → Unit) đảo thành ``ex:hasLesson``
  (Unit → Lesson);
* ``ex:partOfBook`` (Unit → Book) đảo thành ``ex:hasUnit``
  (Book → Unit);
* ``ex:partOfGrade`` (Book → Grade) đảo thành ``ex:hasBook``
  (Grade → Book);
* ``ex:belongsTo`` (Section/Activity → Lesson) đảo thành
  ``ex:hasSection`` / ``ex:hasActivity``;
* ``ex:relatedTo`` (entity → node cấu trúc) đảo thành
  ``ex:hasVocabulary`` / ``ex:hasSentencePattern`` /
  ``ex:hasGrammarPoint`` / ``ex:hasPhonics`` / ``ex:hasQuestion``;
* ``ex:sourcePage`` (node → SourcePage) sinh ``ex:appearsOnPage``;
* ``ex:sourceBlock`` (entity → SourceBlock) sinh
  ``ex:derivedFromBlock``.

Bảng ánh xạ ở trên là **cấu trúc liên kết của ontology** (property →
property, lớp → lớp), không phải dữ liệu của một cuốn sách cụ thể,
nên nó áp dụng cho mọi sách trong bộ.

Bảo đảm shape (SHACL)
---------------------
Mỗi link sinh ra đều được kiểm tra lại với **shape graph**:

* nếu shape của lớp *nguồn* khai property này với ``sh:class``, thì
  đối tượng phải đúng lớp đó;
* nếu **mọi** shape khai property này đều kèm ``sh:class`` và đối
  tượng không khớp lớp nào, link bị bỏ.

Nhờ vậy link sinh ra không làm hỏng SHACL gate, và một shape mới
được thêm vào ontology sẽ tự động được tôn trọng.

Quy tắc bất di bất dịch
-----------------------
* Một link chỉ được sinh khi **cả hai đầu** đều tồn tại trong graph.
  Không có nguồn thì không có con: quan hệ cha-con không được bịa.
* Việc sinh link là **idempotent** — chạy lại cho cùng graph cho
  cùng kết quả.
"""
from __future__ import annotations

__version__ = "1.0.0"

import logging
from typing import Iterable

from rdflib import Graph, URIRef
from rdflib.namespace import RDF

from src.ontology.loader import ONTOLOGY_NS

log = logging.getLogger(__name__)


#: Chế độ đảo chiều.
SAME = "same"      # (subject, pred_đích, object) — cùng hướng
INVERSE = "inverse"  # (object, pred_đích, subject) — đảo hướng

#: Bảng ánh xạ link.  Mỗi phần tử là
#: ``(pred_nguồn, pred_đích, lớp_của_node_nguồn, chế_độ)``.
#:
#: Đây là *cấu trúc liên kết của ontology*, không phải tên lớp hay
#: tên tài liệu cụ thể, nên bảng áp dụng cho mọi sách trong bộ.
_LINK_TABLE: tuple[tuple[str, str, str, str], ...] = (
    # --- hierarchy: child -> parent, đảo thành parent -> child -------
    ("partOfUnit", "hasLesson", "Lesson", INVERSE),
    ("partOfBook", "hasUnit", "Unit", INVERSE),
    ("partOfGrade", "hasBook", "Book", INVERSE),
    ("belongsTo", "hasSection", "Section", INVERSE),
    ("belongsTo", "hasActivity", "Activity", INVERSE),
    ("relatedTo", "hasVocabulary", "VocabularyItem", INVERSE),
    ("relatedTo", "hasSentencePattern", "SentencePattern", INVERSE),
    ("relatedTo", "hasGrammarPoint", "GrammarPoint", INVERSE),
    ("relatedTo", "hasPhonics", "PhonicsLetter", INVERSE),
    ("relatedTo", "hasQuestion", "Question", INVERSE),
    # --- provenance: cùng hướng, tên property khác -------------------
    ("sourcePage", "appearsOnPage", "Lesson", SAME),
    ("sourcePage", "appearsOnPage", "VocabularyItem", SAME),
    ("sourcePage", "appearsOnPage", "GrammarPoint", SAME),
    ("sourcePage", "appearsOnPage", "Activity", SAME),
    ("sourcePage", "appearsOnPage", "Exercise", SAME),
    ("sourceBlock", "derivedFromBlock", "VocabularyItem", SAME),
    ("sourceBlock", "derivedFromBlock", "GrammarPoint", SAME),
)

#: Những lớp không được sinh link đảo (một node không thể "chứa" chính
#: nó qua vòng đảo).
_SKIP_INVERSE_SOURCE_CLASSES = frozenset({
    "SourcePage",
    "SourceBlock",
    "CurriculumSeries",
    "Grade",
    "Book",
})


def _local(uri: object) -> str:
    text = str(uri)
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _pred(name: str) -> URIRef:
    return URIRef(ONTOLOGY_NS + name)


def _types_by_subject(graph: Graph) -> dict[URIRef, set[str]]:
    out: dict[URIRef, set[str]] = {}
    for subject, obj in graph.subject_objects(RDF.type):
        out.setdefault(subject, set()).add(_local(obj))
    return out


def _shape_constraints(shapes: Graph | None) -> dict[str, list[str | None]]:
    """``property_local -> [lớp_đích được ràng buộc, ...]``.

    Mỗi phần tử là lớp đích mà shape **bắt buộc** (``sh:class``), hoặc
    ``None`` khi shape khai property mà không ràng buộc lớp.  Danh
    sách rỗng nghĩa là property đó không bị shape nào ràng buộc.
    """
    out: dict[str, list[str | None]] = {}
    if shapes is None:
        return out
    SH = "http://www.w3.org/ns/shacl#"
    for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
        for prop in shapes.objects(shape, URIRef(SH + "property")):
            path = shapes.value(prop, URIRef(SH + "path"))
            if path is None:
                continue
            target = shapes.value(prop, URIRef(SH + "class"))
            out.setdefault(_local(path), []).append(
                _local(target) if target is not None else None
            )
    return out


def _link_allowed(
    target_pred: str,
    target_types: set[str],
    constraints: dict[str, list[str | None]],
) -> bool:
    """Kiểm tra link có hợp lệ với SHACL hay không.

    Quy tắc:

    * nếu không shape nào ràng buộc property → cho qua;
    * nếu có shape ràng buộc bằng ``sh:class``, đối tượng phải thuộc
      ít nhất một lớp được ràng buộc;
    * một shape khai property mà *không* ràng buộc lớp không cấm
      đối tượng — nên chỉ cần khớp *một* trong các ràng buộc.
    """
    rules = constraints.get(target_pred)
    if not rules:
        return True
    class_rules = [r for r in rules if r is not None]
    if not class_rules:
        # Shape khai property nhưng không ràng buộc lớp → không cấm.
        return True
    return any(rule in target_types for rule in class_rules)


def build_inverse_links(
    graph: Graph,
    *,
    ontology: Graph | None = None,
    shapes: Graph | None = None,
) -> Graph:
    """Sinh các link cha → con từ các link con → cha đã có.

    Args:
        graph: graph đích; triple mới được thêm vào chính graph này.
        ontology: graph TBox (giữ cho tương thích với API cũ; bảng
            ánh xạ nằm trong module này vì nó mô tả *cặp property*,
            không chỉ một property).
        shapes: graph SHACL; dùng để bảo đảm link sinh ra không vi
            phạm shape.  Khi ``None`` thì không có kiểm tra nào.

    Returns:
        Graph chứa **chỉ** các triple mới được sinh (để caller đếm
        và report).
    """
    added = Graph()
    types = _types_by_subject(graph)
    constraints = _shape_constraints(shapes)

    for source_pred, target_pred, source_class, mode in _LINK_TABLE:
        source_uri = _pred(source_pred)
        for subject, obj in graph.subject_objects(source_uri):
            subject_types = types.get(subject, set())
            if source_class not in subject_types:
                continue
            if mode == INVERSE and subject_types & _SKIP_INVERSE_SOURCE_CLASSES:
                continue
            if mode == INVERSE:
                new_subject, new_object = obj, subject
            else:
                new_subject, new_object = subject, obj
            target_types = types.get(new_object, set())
            if not _link_allowed(target_pred, target_types, constraints):
                continue
            # Both ends of a link must exist in the graph.  A link that
            # points at a node the graph does not contain is a *dangling*
            # reference: the SHACL ``sh:class`` constraint looks the
            # target up in the validated graph, so a dangling target is
            # a violation — and the consumer that follows the link
            # finds nothing.
            if not target_types:
                continue
            if not types.get(new_subject):
                continue
            triple = (new_subject, _pred(target_pred), new_object)
            if triple in graph:
                continue
            added.add(triple)
            graph.add(triple)
    return added


def link_statistics(graph: Graph, added: Graph) -> dict:
    """Thống kê ngắn gọn về các link vừa sinh."""
    counts: dict[str, int] = {}
    for _, pred, _ in added:
        name = _local(pred)
        counts[name] = counts.get(name, 0) + 1
    return {"total": len(added), "by_predicate": dict(sorted(counts.items()))}


__all__ = [
    "build_inverse_links",
    "link_statistics",
    "SAME",
    "INVERSE",
]
