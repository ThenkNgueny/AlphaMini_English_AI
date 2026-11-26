"""Why a heading has no parent — the classification of the hierarchy gaps.

The problem this module solves
------------------------------
The class router reports *how many* headings it dropped because their
required container was not in the source.  A count alone does not tell the
operator what to do:

* a count of 14 could be a broken router (a bug that must be fixed), a
  page range that does not cover the unit banner (nothing to fix — ingest
  more pages), a page the source itself does not structure (nothing to fix
  at all), or a heading that legitimately stands alone (nothing to fix).

The master task therefore asks for the orphans to be **classified**
rather than merely counted.

The classification is evidence-based
------------------------------------
Every verdict below is derived from facts the pipeline already has; no
document, book or unit is named anywhere:

* ``unit_context`` — the unit each page belongs to (``page -> unit``).
  A page that states no unit is a page the source does not structure
  into a unit (front matter, an icon legend, a contents page).
* the **pages present** in the Dataset and the **total page count** of the
  source PDF — a Dataset that does not cover every page is a *partial
  range*, and a container that is missing may simply live on a page
  outside the range.
* the **nodes** the router produced — if the required container *is*
  present and stands before the orphan, the router failed to attach it:
  that is an algorithm error, not a data gap.

The five verdicts
-----------------
``linked``
    The node has a parent.  Nothing is missing.

``standalone_by_design``
    The node has no parent **and its ontology class does not require
    one** (a ``Unit`` hangs under the Book of the catalogue scaffold, not
    under another heading).  It is not an orphan at all.

``algorithm_error``
    The required container is present in the Dataset, stands before the
    orphan and was nevertheless not attached.  This is a defect of the
    router and must be fixed, not accepted.

``partial_page_range``
    The Dataset does not cover every page of the source, and the
    container the orphan needs is not in the range.  The remedy is to
    ingest the missing pages, not to change the code.

``missing_source_data``
    The Dataset covers the whole source, the page states a unit, and the
    unit the orphan needs is nevertheless absent — the source itself
    does not carry the container (an OCR miss on the banner).

``no_parent_in_source``
    The page the orphan is printed on states no unit at all, so the
    source never put it inside a unit.  The heading is not lost because
    of a defect: there is no parent to find.
"""
from __future__ import annotations

__version__ = "1.1.0"

import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

#: The node has a parent.
LINKED = "linked"

#: The node has no parent and its class does not require one.
STANDALONE_BY_DESIGN = "standalone_by_design"

#: The required container was present but not attached — a router defect.
ALGORITHM_ERROR = "algorithm_error"

#: The Dataset does not cover the whole source; the container is outside
#: the ingested range.
PARTIAL_PAGE_RANGE = "partial_page_range"

#: The Dataset covers the whole source and the container is not in it.
MISSING_SOURCE_DATA = "missing_source_data"

#: The page states no unit, so the source never gave the node a parent.
NO_PARENT_IN_SOURCE = "no_parent_in_source"

#: Every verdict this module can produce.
VERDICTS = (
    LINKED,
    STANDALONE_BY_DESIGN,
    ALGORITHM_ERROR,
    PARTIAL_PAGE_RANGE,
    MISSING_SOURCE_DATA,
    NO_PARENT_IN_SOURCE,
)

#: The number in a Unit / Lesson label ("Unit 5" -> 5).
_NUMBER = re.compile(r"(\d{1,3})")


@dataclass(frozen=True)
class ParentStatus:
    """Why one instance has (or has not) a parent."""

    instance_uri: str
    class_uri: str
    page_number: int
    #: One of :data:`VERDICTS`.
    verdict: str
    #: The hierarchy links that could not be resolved (empty when the
    #: instance was placed).
    missing_links: tuple[str, ...] = ()
    #: The class each missing link demands ("Unit", "Lesson", …).
    missing_targets: tuple[str, ...] = ()
    #: The unit the page belongs to, when the source states one.
    unit_number: int | None = None
    #: A human-readable explanation of the verdict.
    detail: str = ""

    @property
    def is_gap(self) -> bool:
        """True when the instance is a hierarchy gap (not a plain link)."""
        return self.verdict not in (LINKED, STANDALONE_BY_DESIGN)

    def to_dict(self) -> dict:
        return {
            "instance_uri": self.instance_uri,
            "class_uri": self.class_uri,
            "page_number": self.page_number,
            "verdict": self.verdict,
            "missing_links": list(self.missing_links),
            "missing_targets": list(self.missing_targets),
            "unit_number": self.unit_number,
            "detail": self.detail,
        }


@dataclass
class ParentStatusReport:
    """The classification of every instance the router produced."""

    statuses: dict[str, ParentStatus] = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for status in self.statuses.values():
            out[status.verdict] = out.get(status.verdict, 0) + 1
        return dict(sorted(out.items()))

    @property
    def gaps(self) -> list[ParentStatus]:
        return [s for s in self.statuses.values() if s.is_gap]

    def to_dict(self) -> dict:
        return {
            "counts": self.counts,
            "gaps": [s.to_dict() for s in self.gaps],
        }


def _local(uri: object) -> str:
    text = str(uri)
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _unit_number(node) -> int | None:
    """The number carried by a Unit heading ("Unit 5" -> 5)."""
    label = ""
    heading = getattr(node, "heading", None)
    if heading is not None:
        label = (
            getattr(heading, "canonical_label_en", "")
            or getattr(heading, "raw_text", "")
            or ""
        )
    m = _NUMBER.search(str(label))
    return int(m.group(1)) if m else None


def _page_number(node) -> int:
    try:
        return int(getattr(node, "page_number", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _coverage_is_partial(pages: Sequence[int], total_pages: int | None) -> bool:
    """True when the Dataset does not cover every page of the source.

    ``total_pages`` is the page count of the **source PDF**, not of the
    Dataset: a Dataset that holds 2 of 76 pages is a partial range even
    though its own pages are contiguous.
    """
    if not pages:
        return False
    if total_pages is not None and total_pages > 0:
        return len(set(pages)) < total_pages
    # Without the page count of the source, a range that does not start
    # at the first page is at least *possibly* partial.  A range that
    # starts at page 1 and has no gap is treated as complete.
    if min(pages) != 1:
        return True
    ordered = sorted(set(pages))
    return any(b - a != 1 for a, b in zip(ordered, ordered[1:]))


def _container_precedes(
    nodes: Iterable,
    *,
    target_class: str,
    node_page: int,
    unit_number: int | None,
) -> bool:
    """True when the required container is in the Dataset *before* the node.

    A container that stands *after* the node cannot be its parent (a
    parent precedes its children in reading order), so it does not prove
    that the router missed an available container.
    """
    for candidate in nodes:
        if _local(candidate.class_uri) != target_class:
            continue
        if target_class == "Unit" and unit_number is not None:
            number = _unit_number(candidate)
            if number is not None and number != unit_number:
                continue
        if _page_number(candidate) <= node_page:
            return True
    return False


def classify_parent_status(
    nodes: Sequence,
    *,
    dropped: Mapping[str, tuple[str, ...]] | None = None,
    missing_targets: Mapping[str, tuple[str, ...]] | None = None,
    requirements: Mapping[str, object] | None = None,
    unit_context: Mapping[int, int | None] | None = None,
    pages: Sequence[int] | None = None,
    total_pages: int | None = None,
) -> ParentStatusReport:
    """Classify every node the router produced.

    Args:
        nodes: every :class:`~src.structure.class_router.ClassNode` the
            router built, dropped ones included.
        dropped: ``instance_uri -> missing link paths`` — the links that
            could not be resolved.
        missing_targets: ``instance_uri -> class each missing link
            demands``.  It is read from the SHACL shapes by the caller.
        requirements: the placement requirements per class, used to tell
            a class that *requires* a parent from one that does not.
        unit_context: ``page -> unit number`` as the heading detector
            computed it.
        pages: the page numbers the Dataset holds.
        total_pages: the page count of the source PDF.

    Returns:
        A :class:`ParentStatusReport` with one verdict per instance.
    """
    dropped = dropped or {}
    missing_targets = missing_targets or {}
    unit_context = unit_context or {}
    page_list = list(pages or [])
    partial = _coverage_is_partial(page_list, total_pages)

    # The nodes of each class, so a container can be looked up by class.
    by_class: dict[str, list] = {}
    for node in nodes:
        by_class.setdefault(_local(node.class_uri), []).append(node)

    report = ParentStatusReport()
    for node in nodes:
        uri = node.instance_uri
        page = _page_number(node)
        unit_number = unit_context.get(page)
        missing = tuple(dropped.get(uri) or ())
        targets = tuple(missing_targets.get(uri) or ())

        if not missing and node.parent_uri:
            report.statuses[uri] = ParentStatus(
                instance_uri=uri,
                class_uri=node.class_uri,
                page_number=page,
                verdict=LINKED,
                unit_number=unit_number,
                detail="the node has a parent",
            )
            continue

        if not missing:
            # No parent, but nothing was missing either: the class does
            # not require a hierarchy link (a Unit hangs under the Book
            # of the catalogue scaffold, not under another heading).
            verdict = STANDALONE_BY_DESIGN
            report.statuses[uri] = ParentStatus(
                instance_uri=uri,
                class_uri=node.class_uri,
                page_number=page,
                verdict=verdict,
                unit_number=unit_number,
                detail=(
                    "the class does not require a hierarchy link, so the "
                    "node stands on its own"
                ),
            )
            continue

        # --- the node is a gap: why? ---------------------------------
        if unit_number is None and not _container_precedes(
            nodes,
            target_class="Unit",
            node_page=page,
            unit_number=None,
        ):
            # The page states no unit and no Unit stands before it.
            if partial:
                verdict = PARTIAL_PAGE_RANGE
                detail = (
                    "the Dataset covers only part of the source and the "
                    "page states no unit: the unit banner is very likely "
                    "on a page outside the ingested range"
                )
            else:
                verdict = NO_PARENT_IN_SOURCE
                detail = (
                    "the page states no unit, so the source never put "
                    "this heading inside a unit"
                )
            report.statuses[uri] = ParentStatus(
                instance_uri=uri,
                class_uri=node.class_uri,
                page_number=page,
                verdict=verdict,
                missing_links=missing,
                missing_targets=targets,
                unit_number=unit_number,
                detail=detail,
            )
            continue

        # The page states a unit (or a Unit stands before the node): the
        # container the node needs must have been available.
        required_classes = targets or ("Unit",)
        if any(
            _container_precedes(
                nodes,
                target_class=target,
                node_page=page,
                unit_number=unit_number,
            )
            for target in required_classes
        ):
            verdict = ALGORITHM_ERROR
            detail = (
                "the required container is present in the Dataset and "
                "stands before the node, but it was not attached"
            )
        elif partial:
            verdict = PARTIAL_PAGE_RANGE
            detail = (
                "the Dataset covers only part of the source and the "
                "required container is not in the ingested range"
            )
        else:
            verdict = MISSING_SOURCE_DATA
            detail = (
                "the Dataset covers the whole source but the required "
                "container is not in it: the source itself does not "
                "carry it"
            )
        report.statuses[uri] = ParentStatus(
            instance_uri=uri,
            class_uri=node.class_uri,
            page_number=page,
            verdict=verdict,
            missing_links=missing,
            missing_targets=targets,
            unit_number=unit_number,
            detail=detail,
        )
    return report


__all__ = [
    "ALGORITHM_ERROR",
    "LINKED",
    "MISSING_SOURCE_DATA",
    "NO_PARENT_IN_SOURCE",
    "PARTIAL_PAGE_RANGE",
    "ParentStatus",
    "ParentStatusReport",
    "STANDALONE_BY_DESIGN",
    "VERDICTS",
    "classify_parent_status",
]
