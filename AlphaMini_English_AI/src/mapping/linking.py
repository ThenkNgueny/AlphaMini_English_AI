"""Linking step: resolve cross-refs giữa ClassNode + EntitySuggestion.

Đầu vào: list ClassNode + list EntitySuggestion (output từ Task 3+4).
Đầu ra: cleaned + verified versions, sẵn sàng build triples (Task 5).

Việc làm:
1. Dedup entities theo stable_key (cùng key -> cùng instance)
2. Entity thiếu related_node_uri -> gán về node gần nhất cùng page
3. ClassNode.parent_uri dangling (target không tồn tại) -> set None
4. Sắp xếp nodes/entities theo (page, reading_order) deterministic.
"""

from __future__ import annotations

__version__ = "1.5.1"

import hashlib
import logging
from typing import Sequence, Tuple

from src.structure.class_router import ClassNode
from src.mapping.entity_extractor import EntitySuggestion

log = logging.getLogger(__name__)


def _same_identity_evidence(first: EntitySuggestion, other: EntitySuggestion) -> bool:
    """A stable key finds candidates but never proves same semantic identity.

    Only coalesce occurrences with identical observable meaning and scope.
    Missing Word Sense evidence is not a reason to merge conflicting data.
    """
    from src.mapping.semantic_identity import IdentityEvidence, IdentityDecision, decide_identity

    left = IdentityEvidence(
        kind="lexical_entry" if first.class_uri.endswith("VocabularyItem") else "structure",
        label=first.label, source_block_id=first.block_id or f"p{first.page_number}-r{first.reading_order}",
        pos=first.pos, sense_id=first.sense_id,
    )
    right = IdentityEvidence(
        kind="lexical_entry" if other.class_uri.endswith("VocabularyItem") else "structure",
        label=other.label, source_block_id=other.block_id or f"p{other.page_number}-r{other.reading_order}",
        pos=other.pos, sense_id=other.sense_id,
    )
    decision = decide_identity(left, right)
    if decision == IdentityDecision.NO_MATCH:
        return False
    if first.sense_id or other.sense_id or first.pos or other.pos:
        # One-sided Word Sense/POS evidence is inconclusive, never a merge.
        if decision != IdentityDecision.MATCH:
            return False
    return (
        first.kind == other.kind
        and first.class_uri == other.class_uri
        and first.label.casefold().strip() == other.label.casefold().strip()
        and (first.label_alt or "").casefold().strip() == (other.label_alt or "").casefold().strip()
        and first.source_text.casefold().strip() == other.source_text.casefold().strip()
        and first.related_node_uri == other.related_node_uri
        and first.part_of_unit_uri == other.part_of_unit_uri
    )


def _scoped_collision_entity(entity: EntitySuggestion) -> EntitySuggestion:
    """Do not merge unresolved same-key occurrences; give a separate URI.

    The original primary URI and ontology schema remain unchanged.
    The occurrence URI does not assert owl:sameAs or a shared Word Sense.
    """
    evidence = "|".join((
        entity.stable_key, entity.kind, entity.class_uri,
        entity.block_id or f"{entity.page_number}:{entity.reading_order}",
        entity.label_alt or "", entity.source_text, entity.related_node_uri or "",
    ))
    suffix = hashlib.sha256(evidence.encode("utf-8")).hexdigest()[:16]
    return entity.__class__(**{
        **entity.__dict__,
        "stable_key": f"{entity.stable_key}--occ-{suffix}",
        "instance_uri": f"{entity.instance_uri}--occ-{suffix}",
    })



def _collision_verdict(
    first: EntitySuggestion, other: EntitySuggestion,
    unit_context: dict | None,
) -> tuple[str, str]:
    """Classify a collision using *known* contradictory facts only.

    A different structural parent is evidence of different exercise /
    instruction instances, not necessarily a different vocabulary sense.
    Unknown word senses stay UNKNOWN, never guessed from the stable key.
    """
    if first.kind != other.kind or first.class_uri != other.class_uri:
        return "NO_MATCH", "different_entity_kind"
    if first.pos and other.pos and first.pos.casefold() != other.pos.casefold():
        return "NO_MATCH", "different_pos"
    if first.sense_id and other.sense_id and first.sense_id != other.sense_id:
        return "NO_MATCH", "different_reviewed_sense"
    if not first.class_uri.endswith("VocabularyItem"):
        if first.related_node_uri and other.related_node_uri and first.related_node_uri != other.related_node_uri:
            return "NO_MATCH", "different_structural_container"
        if unit_context:
            left = unit_context.get(first.page_number)
            right = unit_context.get(other.page_number)
            if left is not None and right is not None and left != right:
                return "NO_MATCH", "different_unit"
    return "UNKNOWN", "insufficient_semantic_evidence"

def _page_index(nodes):
    """Map (page, reading_order) -> ClassNode đầu tiên."""
    idx = {}
    for n in nodes:
        idx.setdefault((n.page_number, n.reading_order), n)
    return idx


def _unit_number_of(nodes_by_uri: dict, node, unit_context: dict) -> int | None:
    """The unit number of the Unit ancestor of ``node``.

    The unit is what decides whether a structure node on an *earlier*
    page still belongs to the page of an entity: the Track printed on
    page 38 is the container of the dialogue printed on page 39 as long
    as both pages belong to the same unit.
    """
    from src.ontology.loader import ONTOLOGY_NS

    unit_class = ONTOLOGY_NS + "Unit"
    current = node
    seen: set[str] = set()
    while current is not None:
        uri = current.instance_uri
        if uri in seen:
            return None
        seen.add(uri)
        if current.class_uri == unit_class:
            return unit_context.get(current.page_number)
        parent_uri = current.parent_uri
        if not parent_uri:
            return None
        current = nodes_by_uri.get(parent_uri)
    return None


def _attach_to_nearest(ent, page_idx, nodes, unit_context=None):
    """Attach an entity to the structure node it belongs to.

    An entity is extracted from one line of one page, so the structure
    node it belongs to is the one printed above it *on that page*.  When
    the page carries no heading of its own, the container may be on an
    earlier page — but only if that page belongs to the **same unit**.

    The search used to walk backwards through the whole book without
    looking at the unit, so the words printed on page 67 ("black",
    "blue", "brown", "orange" — the vocabulary of Unit 8) were attached
    to the last heading of page 40, a Review section of Unit 5.  The
    graph then stated that the vocabulary of one unit belongs to the
    review of another.

    An entity whose page states no unit at all keeps only its
    provenance (``ex:sourcePage`` / ``ex:sourceBlock``): no hierarchy
    link is invented for it.
    """
    if ent.related_node_uri:
        return ent

    # 1. The nearest preceding node on the *same* page.
    candidates = [
        n for n in nodes
        if n.page_number == ent.page_number
        and (n.page_number, n.reading_order) <= (ent.page_number, ent.reading_order)
    ]
    if candidates:
        cand = sorted(candidates, key=lambda x: (x.page_number, x.reading_order))[-1]
        new_ent = ent.__class__(**{**ent.__dict__, "related_node_uri": cand.instance_uri})
        return new_ent

    # 2. A node of an earlier page — only within the same unit.
    if unit_context is None:
        return ent
    page_unit = unit_context.get(ent.page_number)
    if page_unit is None:
        return ent
    nodes_by_uri = {n.instance_uri: n for n in nodes}
    earlier = [
        n for n in nodes
        if (n.page_number, n.reading_order) < (ent.page_number, ent.reading_order)
    ]
    for cand in sorted(earlier, key=lambda x: (x.page_number, x.reading_order), reverse=True):
        if _unit_number_of(nodes_by_uri, cand, unit_context) == page_unit:
            new_ent = ent.__class__(**{**ent.__dict__, "related_node_uri": cand.instance_uri})
            return new_ent
    return ent


def _unit_ancestor_uri(
    nodes_by_uri: dict,
    start_uri: str | None,
) -> str | None:
    """Return the nearest ``ex:Unit`` ancestor of ``start_uri``.

    The chain is walked through ``parent_uri`` exactly like the class
    router walks it, so an entity inherits the Unit of the structure
    node it is attached to — the Unit the *source* shows, not one the
    mapping guesses.
    """
    from src.ontology.loader import ONTOLOGY_NS

    unit_class = ONTOLOGY_NS + "Unit"
    current_uri = start_uri
    seen: set[str] = set()
    while current_uri and current_uri not in seen:
        seen.add(current_uri)
        node = nodes_by_uri.get(current_uri)
        if node is None:
            return None
        if node.class_uri == unit_class:
            return node.instance_uri
        current_uri = node.parent_uri
    return None


def _entity_requires_unit(class_uri: str) -> bool:
    """True when the SHACL shape of ``class_uri`` demands ``ex:partOfUnit``.

    The requirement is read from the **shapes file**, not from a
    hard-coded class list, so a new shape is picked up automatically.
    ``ex:ExerciseShape`` and ``ex:PronunciationNoteShape`` demand it;
    ``ex:VocabularyItemShape`` does not.
    """
    try:
        from src.ontology.loader import load_shapes
        from src.structure.shape_requirements import load_requirements

        requirements = load_requirements(
            load_shapes(),
            hierarchy_classes={"Unit"},
            cache_key="entity-placement",
        )
        req = requirements.get(class_uri)
    except Exception:  # pragma: no cover - defensive
        return False
    if req is None:
        return False
    return any(link.path == "partOfUnit" for link in req.placement_links)


def _resolve_entity_units(
    nodes: Sequence[ClassNode],
    entities: Sequence[EntitySuggestion],
    unplaced_details: list[dict] | None = None,
) -> tuple[list[EntitySuggestion], list[str]]:
    """Give every entity that needs a Unit the Unit of its container.

    ``ex:ExerciseShape`` and ``ex:PronunciationNoteShape`` require
    ``ex:partOfUnit`` (-> ``ex:Unit``).  An entity is **not** a heading
    node: it never passes through the class router, so it never got a
    ``placement`` map, and the triple builder therefore never published
    the property — every Exercise of every Dataset violated its shape
    (19 violations over 5 Datasets).

    The Unit is resolved from the hierarchy the source shows: the
    nearest ``ex:Unit`` ancestor of the structure node the entity is
    attached to.  When no Unit can be resolved the entity is **dropped**
    and reported, because a parent relation is never invented — the
    same rule the class router applies to an orphan heading.

    Returns:
        ``(kept_entities, dropped_stable_keys)``.
    """
    nodes_by_uri = {n.instance_uri: n for n in nodes}
    kept: list[EntitySuggestion] = []
    dropped: list[str] = []
    for ent in entities:
        if not _entity_requires_unit(ent.class_uri):
            kept.append(ent)
            continue
        unit_uri = _unit_ancestor_uri(nodes_by_uri, ent.related_node_uri)
        if unit_uri is None:
            dropped.append(ent.stable_key)
            if unplaced_details is not None:
                unplaced_details.append({
                    "stable_key":ent.stable_key,"block_id":ent.block_id,
                    "page_number":ent.page_number,"label":ent.label,
                    "class_uri":ent.class_uri,
                })
            continue
        kept.append(
            ent.__class__(**{**ent.__dict__, "part_of_unit_uri": unit_uri})
        )
    return kept, dropped


def link(
    nodes: Sequence[ClassNode],
    entities: Sequence[EntitySuggestion],
    unit_context: dict | None = None,
    stats: dict | None = None,
) -> Tuple[list, list]:
    """Resolve the cross-references between the structure and the entities.

    ``unit_context`` maps a page number to the unit that page belongs to
    (``page -> unit number``).  It is needed to decide whether a
    structure node of an *earlier* page may hold an entity of this page:
    only a node of the **same unit** may.

    ``stats`` is an optional dict the caller passes in; it is filled
    with the counters of this call (``deduplicated``,
    ``unplaced_entities``) so the pipeline can report *what* was
    removed instead of only *how many*.
    """
    nodes = list(nodes)
    entities = list(entities)

    # 2. Resolve dangling parent_uri in nodes
    valid_uris = {n.instance_uri for n in nodes}
    fixed_nodes = []
    for n in nodes:
        if n.parent_uri and n.parent_uri not in valid_uris:
            new_n = n.__class__(**{**n.__dict__, "parent_uri": None})
            fixed_nodes.append(new_n)
        else:
            fixed_nodes.append(n)
    nodes = fixed_nodes

    # 3. Drop the entity links that point at a node which is not in the
    #    graph.  The entity extractor attaches an entity to the nearest
    #    heading of its page, but a heading without a container is
    #    dropped by the router (it cannot satisfy its SHACL shape), so
    #    the entity would keep a link to a node that does not exist.
    cleaned_entities = []
    for e in entities:
        if e.related_node_uri and e.related_node_uri not in valid_uris:
            e = e.__class__(**{**e.__dict__, "related_node_uri": None})
        cleaned_entities.append(e)
    entities = cleaned_entities

    # 4. Attach related_node_uri if missing
    new_entities = [
        _attach_to_nearest(e, _page_index(nodes), nodes, unit_context)
        for e in entities
    ]
    entities = new_entities

    # 5. Dedup only after actual source-container attachment
    #
    #    M03.3: the *same* entity may be printed on several pages.  It
    #    keeps one identity, but the entity must remember every page it
    #    appears on -- otherwise "which words are on page 22?" answers
    #    with the words of page 12.
    seen: dict[str, list[int]] = {}
    representatives: dict[str, EntitySuggestion] = {}
    deduped = []
    ambiguous_collisions: list[dict[str, str]] = []
    for e in entities:
        candidate_key = e.stable_key
        representative = representatives.get(candidate_key)
        same_unit = (
            unit_context is None
            or unit_context.get(representative.page_number) == unit_context.get(e.page_number)
        ) if representative is not None else True
        if representative is not None and (not same_unit or not _same_identity_evidence(representative, e)):
            # UNKNOWN is not MATCH: preserve the alternative source evidence.
            verdict, reason = _collision_verdict(representative, e, unit_context)
            earlier_block = representative.block_id
            earlier_page = representative.page_number
            e = _scoped_collision_entity(e)
            ambiguous_collisions.append({
                "candidate_key": candidate_key,
                "scoped_key": e.stable_key,
                "block_id": e.block_id,
                "page_number": e.page_number,
                "first_block_id": earlier_block,
                "first_page_number": earlier_page,
                "decision": verdict,
                "reason": reason,
            })
        pages = seen.get(e.stable_key)
        if pages is None:
            pages = []
            seen[e.stable_key] = pages
            representatives[e.stable_key] = e
            deduped.append(e)
        page = int(getattr(e, "page_number", 0) or 0)
        if page >= 1 and page not in pages:
            pages.append(page)
    deduplicated_count = len(entities) - len(deduped)
    entities = deduped
    # Attach the collected pages to the surviving entity.
    entities = [
        e.__class__(**{**e.__dict__, "page_numbers": tuple(sorted(seen[e.stable_key]))})
        for e in entities
    ]

    # 5. Deterministic sort
    nodes.sort(key=lambda n: (n.page_number, n.reading_order))
    entities.sort(key=lambda e: (e.page_number, e.reading_order))

    # 6. Resolve the Unit of every entity whose shape demands one.
    #
    # An entity is not a heading node: it never passes through the
    # class router, so it never got a ``placement`` map.  A class whose
    # shape requires ``ex:partOfUnit`` (-> ``ex:Unit``) would therefore
    # violate its shape for every instance.  The Unit is resolved from
    # the hierarchy the source shows; an entity with no resolvable Unit
    # is dropped and reported (a parent relation is never invented).
    unplaced_entity_details=[]
    entities, unplaced_entities = _resolve_entity_units(
        nodes, entities, unplaced_details=unplaced_entity_details
    )

    if stats is not None:
        stats["deduplicated"] = deduplicated_count
        stats["ambiguous_collision_count"] = len(ambiguous_collisions)
        stats["identity_unknown_count"] = sum(
            c["decision"] == "UNKNOWN" for c in ambiguous_collisions
        )
        stats["identity_no_match_count"] = sum(
            c["decision"] == "NO_MATCH" for c in ambiguous_collisions
        )
        stats["ambiguous_collisions"] = ambiguous_collisions
        stats["unplaced_entities"] = list(unplaced_entities)
        stats["unplaced_entity_details"] = unplaced_entity_details

    return nodes, entities


__all__ = [
    "link",
    "_page_index",
    "_attach_to_nearest",
    "_resolve_entity_units",
]
