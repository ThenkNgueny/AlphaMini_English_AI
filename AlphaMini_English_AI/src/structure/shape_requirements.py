"""Placement requirements derived from the SHACL shapes.

Why this module exists
-----------------------
``src/structure/class_router.py`` used to hard-code the set of heading
classifications that need a container::

    _CONTAINER_REQUIRED_CLASSES = frozenset({"track", "section", "activity"})

The requirement itself is **not** a property of the heading
classification — it is a property of the *ontology class* the heading is
mapped to.  ``review`` is mapped to ``ex:Section`` exactly like ``section``
is, and ``ex:SectionShape`` demands ``ex:partOfUnit`` (-> ``ex:Unit``) and
``ex:belongsTo`` (-> ``ex:Lesson``).  Because ``"review"`` was missing from
the hard-coded set, an orphaned ``Review`` heading was published and broke
the SHACL gate of the *whole* Dataset:

    job 13d827aa — 2 violations on ``GS-REVIEW-REVIEW-4``
                   (``ex:partOfUnit`` + ``ex:belongsTo``)

Reading the requirements from the shapes file removes that whole class of
drift: a new heading classification, a new shape or a changed constraint is
picked up automatically, with no code change.

How the requirements are derived
--------------------------------
1. Every ``sh:NodeShape`` with a ``sh:targetClass`` contributes its
   **required** property constraints (``sh:minCount >= 1``) that also carry
   an ``sh:class`` — the target class of that link.
2. A link is a *placement* link when its target class is one the heading
   router can produce as a hierarchy parent.  The set of hierarchy classes
   is passed in by the caller, so this module stays free of any knowledge
   about the heading taxonomy.
3. Provenance links (``ex:sourcePage`` -> ``ex:SourcePage``) and content
   links (``ex:hasVocabulary`` -> ``ex:VocabularyItem``) are *not*
   placement links: they are satisfied by the provenance / mapping stages,
   not by the heading hierarchy.

Data rule for the ambiguous / missing case
-------------------------------------------
A node that cannot satisfy one of its placement links is **not published**
— it is dropped and reported.  The established project rule (see the
``class_router`` docstring) is that a single unplaceable heading must not
block the publish of every other page of the Dataset.  The rule is applied
per *instance*, so a node whose sibling instance (same URI, another page)
does have a container is kept, and the drop cascades to the descendants of
a dropped node.

A parent relation is **never invented**: when the source does not contain
the required container, the node is dropped and the reason is reported —
the graph never claims a hierarchy the PDF does not show.
"""
from __future__ import annotations

__version__ = "1.0.0"

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from rdflib import Graph, URIRef
from rdflib.namespace import RDF

SH = "http://www.w3.org/ns/shacl#"

#: Cache: ``(shapes_key, hierarchy_classes)`` -> requirements.
_REQUIREMENTS_CACHE: dict[tuple[str, frozenset[str]], dict[str, "ClassRequirements"]] = {}


@dataclass(frozen=True)
class PlacementLink:
    """One required hierarchy link of a class.

    Attributes:
        path: the predicate, e.g. ``"partOfUnit"``.
        target_class: the ontology class the link must point at, e.g.
            ``"Unit"``.  It is the *local* name of the class.
    """

    path: str
    target_class: str


@dataclass(frozen=True)
class ClassRequirements:
    """The placement requirements of one ontology class."""

    class_uri: str
    placement_links: tuple[PlacementLink, ...]

    @property
    def needs_placement(self) -> bool:
        return bool(self.placement_links)


@dataclass(frozen=True)
class Placement:
    """Resolved placement of one instance."""

    instance_uri: str
    class_uri: str
    links: Mapping[str, str]
    unplaced: tuple[str, ...]


@dataclass(frozen=True)
class PlacementResult:
    """Outcome of the placement resolution."""

    placements: Mapping[str, Placement]
    dropped: Mapping[str, tuple[str, ...]]

    @property
    def dropped_instances(self) -> tuple[str, ...]:
        return tuple(self.dropped)


def _local(uri: object) -> str:
    text = str(uri)
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


class Requirements(dict):
    """The placement requirements, keyed by the **full** class URI.

    A lookup by the *local* name (``"Unit"``) is supported as well, so a
    caller does not have to know the namespace to ask for the
    requirements of a class.
    """

    def __missing__(self, key: str):
        local = _local(key)
        for class_uri, requirements in self.items():
            if _local(class_uri) == local:
                return requirements
        raise KeyError(key)

    def by_local_name(self) -> dict[str, "ClassRequirements"]:
        """Return a copy keyed by the local class name."""
        return {_local(uri): req for uri, req in self.items()}


def _required_links(shapes: Graph) -> dict[str, list[tuple[str, str]]]:
    """Collect the required class-constrained links of every target class."""
    out: dict[str, list[tuple[str, str]]] = {}
    for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
        for target in shapes.objects(shape, URIRef(SH + "targetClass")):
            for prop in shapes.objects(shape, URIRef(SH + "property")):
                path = shapes.value(prop, URIRef(SH + "path"))
                # A complex path is a blank node — it is not a simple
                # predicate and cannot be resolved by the router.
                if not isinstance(path, URIRef):
                    continue
                min_count = shapes.value(prop, URIRef(SH + "minCount"))
                if min_count is None or int(min_count) < 1:
                    continue
                target_class = shapes.value(prop, URIRef(SH + "class"))
                if target_class is None:
                    continue
                out.setdefault(str(target), []).append(
                    (str(path).rsplit("#", 1)[-1], _local(target_class))
                )
    return out


def load_requirements(
    shapes: Graph,
    *,
    hierarchy_classes: Iterable[str],
    cache_key: str = "default",
) -> "Requirements":
    """Return ``{class_uri: ClassRequirements}`` derived from the shapes.

    Args:
        shapes: the SHACL shapes graph.
        hierarchy_classes: the ontology classes the heading router can
            produce as a hierarchy parent.  Only these can be the target
            of a placement link.
        cache_key: identifies the shapes graph for the cache.

    The result is cached — parsing the shapes file is not free and the
    requirements never change at runtime.
    """
    hierarchy = frozenset(hierarchy_classes)
    key = (cache_key, hierarchy)
    cached = _REQUIREMENTS_CACHE.get(key)
    if cached is not None:
        return cached

    required = _required_links(shapes)
    placement_targets = {
        target_class
        for links in required.values()
        for _, target_class in links
        if target_class in hierarchy
    }

    out = Requirements()
    for class_uri, links in required.items():
        placement = tuple(
            PlacementLink(path, target_class)
            for path, target_class in links
            if target_class in placement_targets
        )
        out[class_uri] = ClassRequirements(
            class_uri=class_uri,
            placement_links=placement,
        )
    _REQUIREMENTS_CACHE[key] = out
    return out


def requirements_for(
    requirements: Mapping[str, ClassRequirements],
    class_uri: str | None,
) -> ClassRequirements:
    """Return the requirements of ``class_uri`` (empty when unknown)."""
    if not class_uri:
        return ClassRequirements(class_uri="", placement_links=())
    return requirements.get(class_uri, ClassRequirements(class_uri, ()))


def _instance_groups(nodes: Sequence) -> dict[str, list]:
    """Group nodes by instance URI.

    Two headings that map onto the same instance URI describe the *same*
    thing in the graph, so their containers are resolved together.
    """
    groups: dict[str, list] = {}
    for node in nodes:
        groups.setdefault(node.instance_uri, []).append(node)
    return groups


def _instance_class(groups: Mapping[str, list]) -> dict[str, str]:
    out: dict[str, str] = {}
    for uri, group in groups.items():
        out[uri] = group[0].class_uri
    return out


def _parent_map(groups: Mapping[str, list]) -> dict[str, list[str]]:
    """Map an instance to its parent instances (union over its nodes)."""
    out: dict[str, list[str]] = {}
    for uri, group in groups.items():
        parents: list[str] = []
        for node in group:
            parent = node.parent_uri
            if not parent or parent == uri:
                continue
            if parent not in parents:
                parents.append(parent)
        out[uri] = parents
    return out


def _ancestors(
    uri: str,
    parents: Mapping[str, list[str]],
    dropped: set[str],
) -> list[str]:
    """Breadth-first ancestor chain of an instance (nearest first).

    Dropped instances are skipped: a node whose only container was
    dropped is itself unplaceable.
    """
    seen = {uri}
    order: list[str] = []
    frontier = list(parents.get(uri, []))
    while frontier:
        nxt: list[str] = []
        for candidate in frontier:
            if candidate in seen or candidate in dropped:
                continue
            seen.add(candidate)
            order.append(candidate)
            nxt.extend(parents.get(candidate, []))
        frontier = nxt
    return order


def resolve_placement(
    nodes: Sequence,
    requirements: Mapping[str, ClassRequirements],
) -> PlacementResult:
    """Resolve the placement of every instance and report the unplaceable ones.

    The resolution is iterative: dropping an instance removes it from the
    ancestor chains of its descendants, so a descendant that only had that
    instance as a container becomes unplaceable too.

    Returns:
        A :class:`PlacementResult` with the resolved links per instance
        and the missing link paths per dropped instance.
    """
    groups = _instance_groups(nodes)
    class_of = _instance_class(groups)
    parents = _parent_map(groups)

    dropped: dict[str, tuple[str, ...]] = {}
    resolved_links: dict[str, dict[str, str]] = {}

    while True:
        changed = False
        dropped_set = set(dropped)
        for uri, group in groups.items():
            req = requirements_for(requirements, class_of.get(uri))
            links: dict[str, str] = {}
            unplaced: list[str] = []
            for link in req.placement_links:
                target = _find_ancestor_of_class(
                    uri, link.target_class, parents, class_of, dropped_set
                )
                if target is None:
                    unplaced.append(link.path)
                else:
                    links[link.path] = target
            if unplaced:
                reasons = tuple(unplaced)
                if dropped.get(uri) != reasons:
                    # The reasons are refreshed on every pass: a link that
                    # was still resolvable before can become unresolvable
                    # when its target is dropped in a later pass.
                    changed = True
                dropped[uri] = reasons
                resolved_links.pop(uri, None)
            else:
                if uri in dropped:
                    # The instance became placeable again — the ancestor
                    # it needed is back (it cannot happen with a shrinking
                    # drop set, but the state must stay consistent).
                    dropped.pop(uri, None)
                    changed = True
                resolved_links[uri] = links
        if not changed:
            break

    placements = {
        uri: Placement(
            instance_uri=uri,
            class_uri=class_of.get(uri, ""),
            links=dict(resolved_links.get(uri, {})),
            unplaced=(),
        )
        for uri in groups
        if uri not in dropped
    }
    return PlacementResult(placements=placements, dropped=dropped)


def _find_ancestor_of_class(
    uri: str,
    target_class: str,
    parents: Mapping[str, list[str]],
    class_of: Mapping[str, str],
    dropped: set[str],
) -> str | None:
    """Return the nearest ancestor instance of ``target_class``.

    ``target_class`` is the *local* name of the class (e.g. ``"Unit"``)
    while ``class_of`` holds the full class URI, so the comparison is done
    on the local name.
    """
    for ancestor in _ancestors(uri, parents, dropped):
        if _local(class_of.get(ancestor, "")) == target_class:
            return ancestor
    return None


__all__ = [
    "ClassRequirements",
    "Placement",
    "PlacementLink",
    "PlacementResult",
    "load_requirements",
    "requirements_for",
    "resolve_placement",
]
