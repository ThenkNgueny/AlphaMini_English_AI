"""Map heading events sang ontology-class instances với parent links.

Nhiệm vụ:
- Mỗi ``HeadingEvent`` từ :mod:`src.structure.heading_detector` được gán về một
  class trong ontology: Section/Unit/Lesson/Activity/Track.
- Gom thành hierarchy theo thứ tự xuất hiện trên PDF: Section (icons/foreword/...)
  -> Unit -> Lesson -> Activity. Khi reading_order tăng và gặp 1 heading không có
  Unit cha rõ ràng (như 8 activity trên page 3 ICONS), ta giả định cùng Section
  (không tạo Unit ảo).
- Sinh ra ``ClassNode`` cho từng event, mỗi node có: ``class_uri`` (URI ontology
  cho class kiểu ``https://alphamini.edu.vn/ontology#Activity``) +
  ``instance_uri`` (URI instance ``https://alphamini.edu.vn/resource/...``) +
  ``parent_uri`` (link sang node cấp trên).

Đặc điểm:
- Deterministic: cùng list HeadingEvent -> cùng list ClassNode.
- Pure: không đụng tới Fuseki, không tạo file output. Chỉ trả dict.
- Audit-friendly: ``canonical_key`` + ``stable_key`` từ event giữ nguyên.

Module này là phần Task 3 trong pipeline KB-first (xem
`README.md` §6 *End-to-end pipeline*).
"""

from __future__ import annotations

__version__ = "1.5.0"

import logging
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from .heading_detector import HeadingEvent
from .orphan_classification import classify_parent_status
from .shape_requirements import (
    ClassRequirements,
    resolve_placement as resolve_placement_graph,
)

log = logging.getLogger(__name__)

# -----------------------------------------------------------------------------
# URI constants
# -----------------------------------------------------------------------------

ONTOLOGY_NS = "https://alphamini.edu.vn/ontology#"
RESOURCE_NS = "https://alphamini.edu.vn/resource/"

# Map heading classification -> ontology class URI (TBox).
#
# Every classification the heading detector can emit must appear here.
# A classification that is missing is *silently* skipped by
# :func:`route_headings` (``if cls is None: continue``), so its heading
# disappears from the graph without being counted, reported or tested.
# That is how the six real "Project" headings of the corpus were lost:
# ``project`` was recognised by the detector (it is part of the
# structural vocabulary in :mod:`src.structure.structure_labels`) but had
# no entry here, so it never became a node and never appeared in
# ``dropped_orphans`` either — the loss was invisible.
#
# The regression test
# (:mod:`tests.test_hierarchy_orphan_classification`) asserts that the
# detector's classification vocabulary and this table agree, so a new
# classification cannot be added without a mapping.
CLASS_FOR_HEADING: dict[str, str] = {
    "section":       ONTOLOGY_NS + "Section",
    "unit":          ONTOLOGY_NS + "Unit",
    "lesson":        ONTOLOGY_NS + "Lesson",
    "activity":      ONTOLOGY_NS + "Activity",
    "fun_time":      ONTOLOGY_NS + "Section",          # treat as Section variant
    "review":        ONTOLOGY_NS + "Section",
    "wordlist":      ONTOLOGY_NS + "Section",
    "glossary":      ONTOLOGY_NS + "Section",
    "track":         ONTOLOGY_NS + "Track",
    "story":         ONTOLOGY_NS + "Section",
    "self_check":    ONTOLOGY_NS + "Section",
    # ``project`` is a heading like a Review, a Fun Time or a
    # Self-Check: it is printed in English, it sits at the same level
    # inside the Unit and it is contained by a Lesson.  It therefore
    # maps to ``ex:Section`` — exactly like its siblings — so the
    # shape that constrains them constrains it too.
    #
    # (``ex:SupplementarySection`` is a class of the ontology that
    # describes the *same* kind of heading — "Phần bổ trợ (Fun Time,
    # Review, Project…)" — but no classification is mapped to it yet,
    # so it never appears in a published graph.  Activating it would
    # change the semantics of the three Datasets that carry a Project
    # and needs the republish approval; it is recorded as a migration
    # item, not applied here.)
    "project":       ONTOLOGY_NS + "Section",
    "topic":         ONTOLOGY_NS + "Topic",
}


@dataclass(frozen=True)
class ClassNode:
    """Một instance heading sẽ có ontology class URI + triple linkage."""

    heading: HeadingEvent
    class_uri: str
    instance_uri: str
    parent_uri: str | None
    # URI cố định cho instance (theo stable_key). Cùng stable_key => cùng URI.
    depth: int = 0

    @property
    def classification(self) -> str:
        """Shortcut tới ``heading.classification``."""
        return self.heading.classification

    @property
    def reading_order(self) -> int:
        return self.heading.reading_order

    @property
    def page_number(self) -> int:
        return self.heading.page_number

    @property
    def stable_key(self) -> str:
        return self.heading.stable_key

    def to_dict(self) -> dict:
        return {
            "class": self.class_uri,
            "classification": self.heading.classification,
            "instance": self.instance_uri,
            "parent": self.parent_uri,
            "depth": self.depth,
            "stable_key": self.heading.stable_key,
            "canonical_key": self.heading.canonical_key,
            "block_id": self.heading.block_id,
            "canonical_label_en": self.heading.canonical_label_en,
            "canonical_label_vi": self.heading.canonical_label_vi,
            "page_number": self.heading.page_number,
            "reading_order": self.heading.reading_order,
            "confidence": self.heading.confidence,
            "ocr_corrected": self.heading.ocr_corrected,
            "raw_text": self.heading.raw_text,
        }


#: Heading classes that break the parent-child chain (reset scoping).
#:
#: ``project`` was missing from this set: a "Project" heading did not
#: close the containers of its level, so a section that followed it
#: stayed attached to the section *before* it.  A Project is a
#: supplementary part of a Unit — the same level as a Section — so it
#: closes the containers of that level exactly like a Section does.
_CONTAINER_CLASSES: frozenset[str] = frozenset({
    "section",
    "unit",
    "lesson",
    "fun_time",
    "wordlist",
    "glossary",
    "project",
})

#: Ontology classes the heading router can produce as a hierarchy parent.
#:
#: These are the classes a *placement* link may point at.  The list is
#: derived from the ontology, not from the heading taxonomy: the router
#: only ever creates a Unit, a Lesson or a Section instance.
_HIERARCHY_CLASSES: frozenset[str] = frozenset({"Unit", "Lesson", "Section"})

#: Containment depth of every ontology class the router can produce.
#:
#: The hierarchy is **not** the order the headings appear in the PDF.  A
#: book that is ingested page range by page range can show "Lesson 3" on
#: an earlier page than "Unit 10" (the unit banner was on a page outside
#: the range).  Attaching every heading to the heading that merely came
#: before it therefore *inverted* the hierarchy: "Unit 10" became a child
#: of "Lesson 3" and the graph published ``Unit belongsTo Lesson`` plus
#: ``Unit partOfUnit Unit`` (a self-loop).
#:
#: The depth is the containment level of the class, so a heading may
#: only be attached to a container that is not deeper than itself:
#:
#:     Book -> Unit -> Lesson -> Section / Track -> Activity
#:
#: It is a property of the ontology classes, not of any document, so it
#: holds for every book in the series.
_HIERARCHY_DEPTH: dict[str, int] = {
    "Unit": 1,
    "Lesson": 2,
    "Section": 3,
    "Track": 3,
    "Topic": 3,
    "Activity": 4,
}

#: Cached placement requirements, derived from the SHACL shapes.
#:
#: The requirements are a property of the **ontology class** a heading is
#: mapped to — not of the heading classification.  ``review`` is mapped to
#: ``ex:Section`` exactly like ``section`` is, and ``ex:SectionShape``
#: demands ``ex:partOfUnit`` (-> ``ex:Unit``) and ``ex:belongsTo``
#: (-> ``ex:Lesson``).  A hard-coded classification set therefore missed
#: ``review`` and published an orphan ``Review`` heading, which broke the
#: SHACL gate of the whole Dataset (job 13d827aa: 2 violations on
#: ``GS-REVIEW-REVIEW-4``).
#:
#: Reading the requirements from the shapes file removes that whole class
#: of drift: a new heading classification, a new shape or a changed
#: constraint is picked up automatically.
_REQUIREMENTS_CACHE: dict[tuple[str, frozenset[str]], dict] = {}


def _shape_requirements() -> dict:
    """Return the placement requirements derived from the SHACL shapes.

    Falls back to an empty mapping when the shapes file cannot be loaded —
    the router then keeps its legacy behaviour instead of crashing.
    """
    from src.ontology.loader import load_shapes
    from .shape_requirements import load_requirements

    key = ("default", _HIERARCHY_CLASSES)
    cached = _REQUIREMENTS_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        shapes = load_shapes()
    except Exception as exc:  # pragma: no cover — defensive
        log.warning("cannot load SHACL shapes: %s — placement checks disabled", exc)
        _REQUIREMENTS_CACHE[key] = {}
        return {}
    requirements = load_requirements(
        shapes,
        hierarchy_classes=_HIERARCHY_CLASSES,
        cache_key="default",
    )
    _REQUIREMENTS_CACHE[key] = requirements
    return requirements


def _slug_for_uri(text: str) -> str:
    """Slug an toàn cho URI: chỉ [A-Za-z0-9-_], gom dấu "-"."""
    out = []
    for ch in text:
        if ch.isalnum():
            out.append(ch)
        else:
            out.append("-")
    s = "".join(out).strip("-")
    while "--" in s:
        s = s.replace("--", "-")
    return s or "node"


def _instance_uri(stable_key: str) -> str:
    """Biến stable_key (đã snake/UPPER) thành URI hợp lệ:
    ``https://alphamini.edu.vn/resource/<stable_key>``."""
    return RESOURCE_NS + stable_key


def _class_depth(class_uri: str) -> int:
    """Containment depth of an ontology class (see ``_HIERARCHY_DEPTH``).

    Unknown classes get a depth of ``0`` so they are never treated as a
    container of anything (they are leaves as far as the router knows).
    """
    return _HIERARCHY_DEPTH.get(_class_local(class_uri), 0)


def _class_local(class_uri: str) -> str:
    """Local name of an ontology class URI (``...#Unit`` -> ``Unit``)."""
    return str(class_uri).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


#: Cache of the classes a hierarchy parent may belong to.
_ALLOWED_PARENTS_CACHE: frozenset[str] | None = None


def _allowed_parent_classes() -> frozenset[str] | None:
    """The classes a node may point at through ``ex:belongsTo``.

    The parent of a node is published as ``ex:belongsTo``, and the TBox
    declares the **range** of that property.  The range is therefore
    the list of classes a parent may belong to — it is read from the
    ontology instead of being hard-coded, so the two layers cannot
    drift apart.

    An empty result means the TBox does not constrain the property: the
    router then keeps its previous behaviour (the depth rule alone).
    """
    global _ALLOWED_PARENTS_CACHE
    if _ALLOWED_PARENTS_CACHE is not None:
        return _ALLOWED_PARENTS_CACHE
    try:
        from src.ontology.constraints import allowed_parents

        allowed = allowed_parents("belongsTo")
    except Exception as exc:  # pragma: no cover - defensive
        log.warning(
            "cannot read the range of ex:belongsTo: %s — the parent "
            "classes are not constrained",
            exc,
        )
        return frozenset()
    _ALLOWED_PARENTS_CACHE = None if allowed is None else frozenset(allowed)
    return _ALLOWED_PARENTS_CACHE


def _nearest_container(
    container_stack: list[ClassNode],
    class_uri: str,
) -> ClassNode | None:
    """Return the nearest open container that may contain ``class_uri``.

    A heading may only be attached to a container whose containment depth
    is **strictly smaller** than its own.  Without that rule the router
    attached a heading to whichever heading happened to come before it in
    the PDF, which inverted the hierarchy whenever the source pages were
    not read in book order (an incremental ingest starts in the middle of
    a book, so "Lesson 3" can be seen before "Unit 10").

    The nearest container that satisfies the depth rule is returned; the
    containers that are too deep are skipped, not popped — they may still
    be the right container for a heading of their own level.

    The *parent* of a node is published as ``ex:belongsTo``, and the TBox
    declares the **range** of that property (``ex:Unit, ex:Lesson``).  A
    container the property may not point at is therefore not a valid
    parent at all, whatever its depth: a Section (a "Project", a
    "Review") is a *leaf* of the heading hierarchy in this model, so an
    Activity printed after it belongs to its Lesson, not to the Section.

    Reading the range from the ontology (see
    :mod:`src.ontology.constraints`) keeps the two layers in sync: a new
    class or a changed range is picked up automatically, and no class
    name is hard-coded here.
    """
    own_depth = _class_depth(class_uri)
    allowed = _allowed_parent_classes()
    for candidate in reversed(container_stack):
        if _class_depth(candidate.class_uri) >= own_depth:
            continue
        if allowed is not None and _class_local(candidate.class_uri) not in allowed:
            continue
        return candidate
    return None


def route_headings(events: Iterable[HeadingEvent]) -> list[ClassNode]:
    """Phân loại + xây hierarchy cho list HeadingEvent.

    Quy tắc thứ bậc: parent là container gần nhất trước đó cùng page mà ở depth
    thấp hơn. Khi không có parent (page đầu, chỉ có activity không có unit) thì
    ``parent_uri=None``.

    Stack handling
    --------------
    Mỗi container (``section``/``unit``/``lesson``/…) **đóng** các container
    cùng cấp đã mở trước đó.  Ví dụ ``Lesson 1`` phải đóng ``Lesson 3`` ở
    trang trước, nếu không ``Lesson 1`` sẽ bị gán parent là chính nó và
    ``Lesson 2`` sẽ trở thành con của ``Lesson 1`` (sai).  Đây là lý do
    ``_CONTAINER_CLASSES`` phải pop stack thay vì chỉ append.

    Containment level
    -----------------
    The parent is the nearest open container that may *contain* the
    heading, judged by the containment level of its ontology class (see
    ``_HIERARCHY_DEPTH``) — **not** by the order the headings happen to
    appear in the PDF.  A book ingested page range by page range can show
    "Lesson 3" before "Unit 10"; attaching "Unit 10" to "Lesson 3" would
    invert the hierarchy and publish ``Unit belongsTo Lesson``.

    Nodes without a container
    --------------------------
    A ``track``/``section``/``activity`` heading that has no container above
    it cannot satisfy its SHACL shape: ``ex:TrackShape`` requires
    ``ex:partOfUnit`` (-> ``ex:Unit``) *and* ``ex:belongsTo`` (-> ``ex:Lesson``),
    and ``ex:ActivityShape`` requires ``ex:partOfUnit``.  Such a node is
    dropped instead of published, because one orphan would make the whole
    Dataset fail the SHACL gate and block the publish of every other page.

    This happens in practice when a *continuation page* is ingested without
    the page that carries its lesson banner: the page repeats a ``Track``
    label, but the ``Lesson 1`` heading that would contain it lives on the
    previous page and is therefore not part of the Dataset.

    The dropped nodes are reported through :func:`route_headings_with_stats`
    so the loss is visible instead of silent.
    """
    sorted_events = sorted(events, key=lambda e: (e.page_number, e.reading_order))
    nodes: list[ClassNode] = []
    # Stack các container gần nhất theo depth; index 0 = root.
    container_stack: list[ClassNode] = []

    for ev in sorted_events:
        cls = CLASS_FOR_HEADING.get(ev.classification)
        if cls is None:
            continue
        inst_uri = _instance_uri(ev.stable_key)
        depth = 0
        parent_uri: str | None = None

        if ev.classification in _CONTAINER_CLASSES:
            # Đóng các container cùng cấp: một Lesson mới thay thế Lesson
            # cũ, một Unit mới thay thế Unit cũ.
            while container_stack and (
                container_stack[-1].heading.classification == ev.classification
            ):
                container_stack.pop()
            parent = _nearest_container(container_stack, cls)
            depth = (parent.depth + 1) if parent else 0
            parent_uri = parent.instance_uri if parent else None
            node = ClassNode(
                heading=ev,
                class_uri=cls,
                instance_uri=inst_uri,
                parent_uri=parent_uri,
                depth=depth,
            )
            nodes.append(node)
            container_stack.append(node)
        else:
            # Item phụ thuộp: gắn parent là container gần nhất.
            parent = _nearest_container(container_stack, cls)
            depth = (parent.depth + 1) if parent else 0
            parent_uri = parent.instance_uri if parent else None
            node = ClassNode(
                heading=ev,
                class_uri=cls,
                instance_uri=inst_uri,
                parent_uri=parent_uri,
                depth=depth,
            )
            nodes.append(node)
    return nodes


def route_headings_with_stats(
    events: Iterable[HeadingEvent],
    *,
    unit_context: dict[int, int | None] | None = None,
    pages: Sequence[int] | None = None,
    total_pages: int | None = None,
    source_sha256: str | None = None,
) -> tuple[list[ClassNode], dict]:
    """Route the headings and report the nodes that had to be dropped.

    A heading whose ontology class *requires* a hierarchy link (the
    requirement is read from the SHACL shapes, not from a hard-coded
    classification list) but whose container is missing cannot satisfy
    its shape, so it is dropped — otherwise a single unplaceable heading
    (a continuation page ingested without its lesson banner) makes the
    whole Dataset fail the SHACL gate and blocks the publish of every
    other page.

    The requirements are resolved per *instance*, not per heading: two
    headings that map onto the same instance URI describe the same thing
    in the graph, so one placeable occurrence keeps the instance.  The
    drop cascades to the descendants of a dropped instance.

    Args:
        unit_context: ``page -> unit number`` as the heading detector
            computed it.  It is what tells a page the source never
            structured into a unit from a page whose unit banner lies
            outside the ingested range.
        pages: the page numbers the Dataset holds.
        total_pages: the page count of the **source PDF**.  Together with
            ``pages`` it tells whether the Dataset is a partial range.

    Returns:
        ``(nodes, stats)`` where ``stats`` holds ``dropped_orphans`` (the
        number of dropped instances), ``orphan_instances`` (their URIs),
        ``unplaced_reasons`` (the missing link per dropped instance),
        ``placement`` (the resolved link target per kept instance) and
        ``parent_status`` (the classification of every instance — see
        :mod:`src.structure.orphan_classification`).
    """
    if source_sha256 is not None and (len(source_sha256) != 64 or
            any(ch not in '0123456789abcdef' for ch in source_sha256)):
        raise ValueError('Source-scoped heading URI requires full lowercase PDF SHA-256')
    sorted_events = sorted(events, key=lambda e: (e.page_number, e.reading_order))
    nodes: list[ClassNode] = []
    container_stack: list[ClassNode] = []

    for ev in sorted_events:
        cls = CLASS_FOR_HEADING.get(ev.classification)
        if cls is None:
            continue
        # v3: structural IDs must NEVER merge across different PDF books.
        # Keep stable Unit/Lesson identities within a source, and retain
        # shared Book/Grade ontology identities across source graphs.
        scoped_key = (f'GS-DS-{source_sha256}-{ev.stable_key}'
                      if source_sha256 is not None and ev.classification not in ('book','grade')
                      else ev.stable_key)
        inst_uri = _instance_uri(scoped_key)
        depth = 0
        parent_uri: str | None = None

        if ev.classification in _CONTAINER_CLASSES:
            while container_stack and (
                container_stack[-1].heading.classification == ev.classification
            ):
                container_stack.pop()
            parent = _nearest_container(container_stack, cls)
            depth = (parent.depth + 1) if parent else 0
            parent_uri = parent.instance_uri if parent else None
            node = ClassNode(
                heading=ev,
                class_uri=cls,
                instance_uri=inst_uri,
                parent_uri=parent_uri,
                depth=depth,
            )
            nodes.append(node)
            container_stack.append(node)
            continue

        # Item phụ thuộp: gắn parent là container gần nhất.
        parent = _nearest_container(container_stack, cls)
        depth = (parent.depth + 1) if parent else 0
        parent_uri = parent.instance_uri if parent else None
        node = ClassNode(
            heading=ev,
            class_uri=cls,
            instance_uri=inst_uri,
            parent_uri=parent_uri,
            depth=depth,
        )
        nodes.append(node)

    requirements = _shape_requirements()
    kept, stats = resolve_placement(nodes, requirements)
    stats["parent_status"] = _parent_status(
        nodes,
        stats,
        requirements=requirements,
        unit_context=unit_context,
        pages=pages,
        total_pages=total_pages,
    )
    # Lossless v3 recovery: retain the source block/position of every
    # unplaceable heading. Downstream can preserve it as source-linked
    # evidence without inventing a Unit/Lesson parent to satisfy SHACL.
    missing = set(stats.get("orphan_instances") or [])
    stats["unplaced_heading_nodes"] = [n.to_dict() for n in nodes if n.instance_uri in missing]
    return kept, stats


def _parent_status(
    nodes: Sequence[ClassNode],
    stats: dict,
    *,
    requirements: Mapping[str, ClassRequirements],
    unit_context: dict[int, int | None] | None,
    pages: Sequence[int] | None,
    total_pages: int | None,
) -> dict:
    """Classify why every instance has (or has not) a parent.

    The count of dropped instances does not say whether the loss is a
    defect of the router, a gap in the source or the consequence of a
    partial page range.  The classification does, and it is derived from
    facts the pipeline already has — no document is named.
    """
    dropped = {
        uri: tuple(reasons)
        for uri, reasons in (stats.get("unplaced_reasons") or {}).items()
    }
    # The class each missing link demands — read from the SHACL shapes,
    # so a new shape is picked up automatically.
    class_of = {n.instance_uri: n.class_uri for n in nodes}
    missing_targets: dict[str, tuple[str, ...]] = {}
    for uri, reasons in dropped.items():
        req = requirements.get(class_of.get(uri, ""))
        if req is None:
            continue
        targets = tuple(
            link.target_class for link in req.placement_links if link.path in reasons
        )
        if targets:
            missing_targets[uri] = targets

    report = classify_parent_status(
        nodes,
        dropped=dropped,
        missing_targets=missing_targets,
        requirements=requirements,
        unit_context=unit_context,
        pages=pages,
        total_pages=total_pages,
    )
    payload = report.to_dict()
    payload["counts"] = dict(payload.get("counts") or {})
    payload["gaps"] = list(payload.get("gaps") or [])
    return payload


def resolve_placement(
    nodes: Sequence[ClassNode],
    requirements: Mapping[str, ClassRequirements] | None = None,
) -> tuple[list[ClassNode], dict]:
    """Drop the nodes whose required hierarchy links cannot be resolved.

    The requirements are read from the SHACL shapes: an instance of a
    class whose shape demands ``ex:partOfUnit`` (-> ``ex:Unit``) and/or
    ``ex:belongsTo`` (-> ``ex:Lesson``) is only publishable when those
    ancestors are actually present in the source.  A parent relation is
    never invented: the node is dropped and the reason is reported.

    Returns:
        ``(kept_nodes, stats)``.
    """
    if requirements is None:
        requirements = _shape_requirements()

    result = resolve_placement_graph(nodes, requirements)

    dropped_instances = set(result.dropped)
    kept = [n for n in nodes if n.instance_uri not in dropped_instances]

    placement = {
        uri: dict(p.links) for uri, p in result.placements.items()
    }
    # The counters of this stage must speak **one** unit.  A node is a
    # heading occurrence; an instance is the resource the graph holds.
    # Two headings that name the same thing share one instance, so
    # ``len(nodes)`` and ``len(instances)`` differ whenever the book
    # prints the same activity label twice ("Listen and repeat.").
    #
    # Reporting only the node count against a drop count in instances
    # makes the stage look unbalanced (``input - output - dropped !=
    # 0``) even when nothing was lost, which hides a real imbalance.
    # Both units are therefore reported explicitly.
    all_instances = {n.instance_uri for n in nodes}
    kept_instances = {n.instance_uri for n in kept}
    stats = {
        "dropped_orphans": len(dropped_instances),
        "orphan_instances": list(result.dropped_instances),
        "unplaced_reasons": {
            uri: list(reasons) for uri, reasons in result.dropped.items()
        },
        "placement": placement,
        # --- the unit-explicit counters -------------------------------
        "node_count": len(nodes),
        "instance_count": len(all_instances),
        "kept_node_count": len(kept),
        "kept_instance_count": len(kept_instances),
        "dropped_instance_count": len(dropped_instances),
        # A heading occurrence that shares its instance with another
        # occurrence: the two describe the same resource in the graph.
        "merged_occurrences": len(nodes) - len(all_instances),
    }
    return kept, stats


def nodes_by_class(nodes: Iterable[ClassNode]) -> dict[str, list[ClassNode]]:
    out: dict[str, list[ClassNode]] = {}
    for n in nodes:
        key = n.heading.classification
        out.setdefault(key, []).append(n)
    return out


__all__ = [
    "ONTOLOGY_NS",
    "RESOURCE_NS",
    "CLASS_FOR_HEADING",
    "ClassNode",
    "route_headings",
    "route_headings_with_stats",
    "nodes_by_class",
]
