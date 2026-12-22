"""Build rdflib triples từ ClassNode và EntitySuggestion.

Layer trung gian giữa detection (Tasks 2-4) và storage (Tasks 7-8).
Module này không tự insert vào Fuseki — chỉ sinh ra rdflib.Graph.

Phase 13 — PAGE PROVENANCE: ``build_triples`` chấp nhận tham số
``provenance`` (mapping ``page_uri / block_uri / pdf_label``) để gắn
``ex:sourceBlock`` + ``ex:sourcePage`` cho mỗi VocabularyItem/Unit/...
Caller điển hình là :func:`src.kb.pipeline.run_pipeline`.
"""

from __future__ import annotations

__version__ = "1.9.0"

import logging
from typing import Mapping, Sequence

from rdflib import Graph, Literal, RDF, RDFS, URIRef
from rdflib.namespace import SKOS

from src.ontology.loader import ONTOLOGY_NS
from src.structure.class_router import ClassNode
from src.mapping.entity_extractor import EntitySuggestion
from src.mapping.relation_extractor import extract_relations

log = logging.getLogger(__name__)


def _class_of(graph: Graph, subject: URIRef) -> str:
    """The ontology class of a node already in the graph (local name).

    An empty string means the graph does not type the node — the caller
    then has no evidence that a property may be used on it.
    """
    for cls in graph.objects(subject, RDF.type):
        return str(cls).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return ""


def _pred(name: str) -> URIRef:
    return URIRef(ONTOLOGY_NS + name)


#: Cache of ``property -> allowed domain classes`` read from the TBox.
_DOMAIN_CACHE: dict[str, frozenset[str] | None] = {}


def _property_domains(prop_name: str) -> frozenset[str] | None:
    """Return the ``rdfs:domain`` classes of a property.

    ``None`` means "the TBox does not constrain this property" — the
    caller may then use it anywhere.  An empty frozenset means the TBox
    declares the property *without* a domain, which is treated as "not
    constrained" as well.
    """
    if prop_name in _DOMAIN_CACHE:
        return _DOMAIN_CACHE[prop_name]
    try:
        from src.ontology.constraints import property_domains

        result = property_domains(prop_name)
    except Exception:  # pragma: no cover - defensive
        result = None
    _DOMAIN_CACHE[prop_name] = result
    return result


def _property_ranges(prop_name: str) -> frozenset[str] | None:
    """Return the ``rdfs:range`` classes of a property.

    ``None`` means the TBox does not constrain the range.
    """
    try:
        from src.ontology.constraints import property_ranges

        return property_ranges(prop_name)
    except Exception:  # pragma: no cover - defensive
        return None


def _may_use_property(class_uri: str, prop_name: str) -> bool:
    """Return True when ``class_uri`` may use ``prop_name``.

    The check reads ``rdfs:domain`` from the TBox, so the ontology — not
    the mapping code — decides which class may carry which property.
    A property whose domain does not list the class is not emitted for
    that class: the graph would otherwise state a relation the ontology
    does not allow (e.g. ``Unit belongsTo Lesson``).
    """
    domains = _property_domains(prop_name)
    if domains is None:
        return True
    local = str(class_uri).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return local in domains


#: The classes a node may point at through a property, read from the
#: TBox.  The check is skipped when the target's class is unknown: the
#: caller then has no evidence of a violation.
def _may_point_at(
    target_uri: str,
    prop_name: str,
    nodes_by_uri: Mapping[str, object] | None = None,
) -> bool:
    """Return True when ``prop_name`` may point at the target of the link.

    The TBox declares the **range** of the property: ``ex:belongsTo``
    may only point at an ``ex:Unit`` or an ``ex:Lesson``.  A link to a
    target outside that range states a relation the ontology does not
    allow, and — when no shape constrains it — the SHACL gate cannot
    catch it, so the graph would carry a wrong hierarchy.
    """
    ranges = _property_ranges(prop_name)
    if ranges is None:
        return True
    if not ranges:
        return False
    if not nodes_by_uri:
        return True
    node = nodes_by_uri.get(target_uri)
    if node is None:
        return True
    target_class = str(getattr(node, "class_uri", "") or "")
    if not target_class:
        return True
    local = target_class.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return local in ranges


def _class_node_triples(
    node: ClassNode,
    *,
    unit_ancestor: dict[str, str] | None = None,
    ordering: dict[str, int] | None = None,
    catalogue_order: dict[tuple[str, int], int] | None = None,
    book_identity=None,
    placement: dict[str, str] | None = None,
    nodes_by_uri: Mapping[str, object] | None = None,
) -> Graph:
    g = Graph()
    inst = URIRef(node.instance_uri)
    cls = URIRef(node.class_uri)
    g.add((inst, RDF.type, cls))
    h = node.heading
    label = h.canonical_label_en or h.canonical_label_vi or h.canonical_key

    # ``ex:slug`` + ``ex:labelEn`` are required by the SHACL shapes
    # (SlugShape / LabelEnShape).  The previous ``ex:hasLabel`` /
    # ``ex:stableKey`` predicates do not exist in the ontology at all, so
    # every instance violated the shapes.
    g.add((inst, _pred("slug"), Literal(_slug_literal(node.stable_key))))
    g.add((inst, _pred("labelEn"), Literal(label)))
    # ``rdfs:label`` is what the query layer filters on.
    g.add((inst, RDFS.label, Literal(label)))
    if h.canonical_label_vi:
        g.add((inst, _pred("labelVi"), Literal(h.canonical_label_vi)))
    # Missing Unit Vietnamese labels are handled AFTER all occurrences
    # have been merged, so an early numeric heading cannot collide with
    # a later translated Unit heading on the same stable resource URI.

    # ``ex:partOfUnit`` is required (minCount 1) on Lesson / Activity and
    # must point at an ``ex:Unit``.  The nearest Unit ancestor is
    # resolved from the hierarchy, so a Lesson that sits under a Unit
    # satisfies the shape.
    #
    # The *placement* map (resolved by the class router from the SHACL
    # shapes) is authoritative when it is available: it knows which
    # ancestor satisfies which required link, so a ``ex:belongsTo`` never
    # points at a class the shape forbids.
    placement = placement or {}
    unit_uri = placement.get("partOfUnit") or (unit_ancestor or {}).get(node.instance_uri)
    if unit_uri:
        g.add((inst, _pred("partOfUnit"), URIRef(unit_uri)))

    # --- Unit / Lesson specific properties ----------------------------
    classification = h.classification
    if classification == "unit":
        num = _unit_number(h)
        if num is not None:
            g.add((inst, _pred("unitNumber"), Literal(num)))
        order = _unit_order_in_book(
            num,
            ordering=ordering,
            catalogue_order=catalogue_order,
            book_identity=book_identity,
            instance_uri=node.instance_uri,
        )
        if order is not None:
            g.add((inst, _pred("orderInBook"), Literal(order)))
        if book_identity is not None:
            grade_uri = getattr(book_identity, "grade_uri", None)
            if grade_uri:
                g.add((inst, _pred("partOfGrade"), URIRef(grade_uri)))
            book_uri = getattr(book_identity, "book_uri", None)
            if book_uri:
                g.add((inst, _pred("partOfBook"), URIRef(book_uri)))
    elif classification == "lesson":
        order = (ordering or {}).get(node.instance_uri)
        if order is not None:
            g.add((inst, _pred("orderInUnit"), Literal(order)))
        if book_identity is not None:
            grade_uri = getattr(book_identity, "grade_uri", None)
            if grade_uri:
                g.add((inst, _pred("partOfGrade"), URIRef(grade_uri)))

    # ``ex:belongsTo`` is required (minCount 1) on Section / Track and
    # must point at an ``ex:Lesson``.  The placement map resolves the
    # nearest Lesson ancestor; the raw ``parent_uri`` is only the
    # fallback, because a Section can also hang under another Section
    # (which the shape forbids).
    #
    # The TBox declares the *domain* of ``ex:belongsTo`` (Lesson,
    # Activity, Section, Track).  A class outside that domain must not
    # emit the property at all: a ``Unit belongsTo Lesson`` says the
    # unit is contained in one of its own lessons, which inverts the
    # hierarchy (the unit contains the lessons).
    #
    # The TBox declares the *range* as well (``ex:Unit, ex:Lesson``).
    # A parent outside that range must not be published either: an
    # ``ex:Activity ex:belongsTo ex:Section`` states that the Activity
    # belongs to a Section, and no shape constrains that relation, so
    # the SHACL gate stayed green while the graph was wrong.
    belongs_to = placement.get("belongsTo")
    if belongs_to and _may_use_property(node.class_uri, "belongsTo"):
        g.add((inst, _pred("belongsTo"), URIRef(belongs_to)))
    elif (
        node.parent_uri
        and _may_use_property(node.class_uri, "belongsTo")
        and _may_point_at(node.parent_uri, "belongsTo", nodes_by_uri)
    ):
        g.add((inst, _pred("belongsTo"), URIRef(node.parent_uri)))
    return g


def _unit_number(heading) -> int | None:
    """Extract the unit number from a Unit heading.

    The heading label is ``"Unit 10"``; the number is parsed from it so
    no unit number is hard-coded anywhere.

    The accepted range is the one the SHACL shape declares
    (``sh:minInclusive 1`` and ``sh:maxInclusive``), read from the
    shape file at runtime.  A hard-coded upper bound of 20 was used
    before: a book with more units produced a ``None`` unit number, the
    shape then failed on the missing ``ex:unitNumber`` and the whole
    Dataset could not be published.  The bound belongs to the shape,
    not to this parser.
    """
    import re as _re

    label = heading.canonical_label_en or heading.raw_text or ""
    match = _re.search(r"(\d{1,3})", label)
    if not match:
        return None
    value = int(match.group(1))
    minimum, maximum = _unit_number_range()
    if minimum <= value <= maximum:
        return value
    return None


def _unit_number_range() -> tuple[int, int]:
    """Read the ``ex:unitNumber`` range from the SHACL shape.

    Falls back to ``(1, 999)`` when the shapes cannot be loaded, which
    keeps the parser permissive rather than silently dropping a unit.
    """
    try:
        from rdflib import URIRef
        from rdflib.namespace import RDF

        from src.ontology.loader import load_shapes

        SH = "http://www.w3.org/ns/shacl#"
        shapes = load_shapes()
        for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
            for prop in shapes.objects(shape, URIRef(SH + "property")):
                path = shapes.value(prop, URIRef(SH + "path"))
                if path is None or not str(path).endswith("unitNumber"):
                    continue
                low = shapes.value(prop, URIRef(SH + "minInclusive"))
                high = shapes.value(prop, URIRef(SH + "maxInclusive"))
                return (
                    int(low) if low is not None else 1,
                    int(high) if high is not None else 999,
                )
    except Exception:  # pragma: no cover - defensive
        pass
    return (1, 999)


def _ordering_map(nodes: Sequence[ClassNode]) -> dict[str, int]:
    """Map ``instance_uri -> 1-based position among its siblings.

    ``ex:orderInUnit`` (on Lesson) and ``ex:orderInBook`` (on Unit) are
    required by the shapes.  The position is derived from the reading
    order of the nodes, so it is correct for any book.

    Siblings are grouped by ``(parent, ontology class)``: the position
    of a Lesson among its Unit's lessons and the position of a Unit
    among the book's units are two different sequences, so they must not
    share a group.  Mixing them made ``ex:orderInBook`` count the
    Lessons that happen to have no Unit in the ingested page range.

    A heading may appear on several pages (the same "Lesson 2" opens
    every unit).  All those occurrences share one instance, so the
    representative occurrence — the one with the deepest container —
    decides the position; it is the occurrence whose container was
    actually resolved.
    """
    out: dict[str, int] = {}
    by_group: dict[tuple[str | None, str], list[int]] = {}
    for position, node in enumerate(nodes):
        by_group.setdefault((node.parent_uri, node.class_uri), []).append(position)

    index_of_position: dict[int, int] = {}
    for siblings in by_group.values():
        ordered = sorted(
            siblings,
            key=lambda pos: (nodes[pos].page_number, nodes[pos].reading_order),
        )
        for index, pos in enumerate(ordered, start=1):
            index_of_position[pos] = index

    # Representative occurrence per instance: the deepest container.
    representative: dict[str, int] = {}
    for position, node in enumerate(nodes):
        current = representative.get(node.instance_uri)
        if current is None or node.depth > nodes[current].depth:
            representative[node.instance_uri] = position

    for uri, position in representative.items():
        index = index_of_position.get(position)
        if index is not None:
            out[uri] = index
    return out


def _unit_order_in_book(
    unit_number: int | None,
    *,
    ordering: dict[str, int] | None,
    catalogue_order: dict[tuple[str, int], int] | None,
    book_identity,
    instance_uri: str,
) -> int | None:
    """Return the position of a Unit **inside its Book**.

    ``ex:orderInBook`` states where a Unit sits in the Book (the
    ontology: *"Thứ tự Unit trong Book (1-based)"*), so the number is a
    property of the *book*, not of the ingested page range.

    The catalogue of the series is the authority: it holds one
    ``ex:Unit`` per Unit of every volume, with ``ex:partOfBook`` +
    ``ex:unitNumber`` + ``ex:orderInBook``.  A Dataset that covers only
    part of a book cannot know the position of a Unit among the Units it
    never saw, so the local sibling position is only a fallback.

    Resolution order:

    1. the catalogue, joined on ``(ex:partOfBook, ex:unitNumber)`` —
       the catalogue and the Dataset describe the same Unit with
       different IRIs, so the IRI cannot be the key;
    2. the local sibling position, when the catalogue has no entry (the
       catalogue is offline, the book is not catalogued yet).

    When neither is available the property is not emitted at all: the
    SHACL shape requires it, so the graph is rejected by the gate
    instead of publishing a number that is known to be wrong.
    """
    if catalogue_order:
        book_uri = getattr(book_identity, "book_uri", None)
        if book_uri and unit_number is not None:
            found = catalogue_order.get((str(book_uri), int(unit_number)))
            if found is not None:
                return int(found)
    if ordering:
        local = ordering.get(instance_uri)
        if local is not None:
            return int(local)
    return None


def _unit_ancestor_map(nodes: Sequence[ClassNode]) -> dict[str, str]:
    """Map ``instance_uri -> nearest ancestor that is an ``ex:Unit``.

    ``ex:partOfUnit`` is required on Lesson / Activity and the shape
    declares ``sh:class ex:Unit``, so the link has to point at a Unit
    instance — the direct parent is usually a Lesson, not a Unit.

    A Unit is **not** mapped to itself: ``ex:UnitShape`` does not require
    ``ex:partOfUnit`` at all, and a ``Unit partOfUnit Unit`` self-loop
    states that a unit is part of itself.  The Unit's place in the book
    is expressed by ``ex:partOfBook`` / ``ex:partOfGrade`` instead.
    """
    by_uri = {n.instance_uri: n for n in nodes}
    out: dict[str, str] = {}
    for node in nodes:
        if node.class_uri == ONTOLOGY_NS + "Unit":
            # A Unit has no Unit ancestor — it *is* one.
            continue
        current = node.parent_uri
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            ancestor = by_uri.get(current)
            if ancestor is None:
                break
            if ancestor.class_uri == ONTOLOGY_NS + "Unit":
                out[node.instance_uri] = ancestor.instance_uri
                break
            current = ancestor.parent_uri
    return out


def _slug_literal(stable_key: str) -> str:
    """Slug literal that satisfies ``SourceBlockShape``/``SlugShape``.

    ``ex:slug`` on a block must match ``^[a-f0-9]{6,12}$``; on other
    classes it only has to be a string.  A stable key such as
    ``GS-LESSON-1`` is not hex, so it is hashed into the hex range to
    satisfy the strictest shape that applies.
    """
    import hashlib
    import re as _re

    if _re.fullmatch(r"[a-f0-9]{6,12}", stable_key or ""):
        return stable_key
    return hashlib.sha256((stable_key or "x").encode("utf-8")).hexdigest()[:12]


def _entity_triples(ent: EntitySuggestion) -> Graph:
    g = Graph()
    inst = URIRef(ent.instance_uri)
    cls = URIRef(ent.class_uri)
    g.add((inst, RDF.type, cls))

    # ``ex:slug`` + ``ex:labelEn`` are required by the shapes.
    g.add((inst, _pred("slug"), Literal(_slug_literal(ent.stable_key))))
    g.add((inst, _pred("labelEn"), Literal(ent.label)))
    # ``rdfs:label`` is what the query layer filters on (``rdfs:label``),
    # so it is emitted next to ``ex:labelEn``.
    g.add((inst, RDFS.label, Literal(ent.label)))

    # ``ex:partOfUnit`` is required (minCount 1) on the classes whose
    # shape demands it — ``ex:ExerciseShape`` and
    # ``ex:PronunciationNoteShape`` — and must point at an ``ex:Unit``.
    #
    # An entity is **not** a heading node: it never passes through the
    # class router, so it has no ``placement`` map.  The linking step
    # resolves the Unit from the hierarchy the source shows and stores
    # it on the entity; an entity whose Unit cannot be resolved is
    # dropped there, so a published entity always has a real Unit.
    unit_uri = getattr(ent, "part_of_unit_uri", None)
    if unit_uri and _may_use_property(ent.class_uri, "partOfUnit"):
        g.add((inst, _pred("partOfUnit"), URIRef(unit_uri)))

    # ``ex:translationVi`` (minCount 1) on VocabularyItem — the alternate
    # label is the Vietnamese translation for vocabulary entries.
    if ent.kind == "vocabulary" and ent.label_alt:
        g.add((inst, _pred("translationVi"), Literal(ent.label_alt)))
    elif ent.label_alt and _may_use_property(ent.class_uri, "hasAlternateLabel"):
        # The alternate label is only published for the classes whose
        # domain allows it (``ex:SentencePattern``, ``ex:GrammarPoint``,
        # ``ex:Activity``).  For every other class the alternate text
        # carries a different meaning (e.g. the pronunciation *type* of a
        # ``ex:PronunciationNote``), and it is emitted by the block that
        # owns that meaning instead.
        g.add((inst, _pred("hasAlternateLabel"), Literal(ent.label_alt)))

    # ``ex:phonetic`` — the IPA transcription the book prints next to
    # the headword of a vocabulary table ("apple | /'æp1/ | quả táo").
    #
    # It is an **attribute of the entry**, not a second entry: the
    # transcription column of the table is not published as a vocabulary
    # item of its own.
    phonetic = getattr(ent, "phonetic", None)
    if phonetic and _may_use_property(ent.class_uri, "phonetic"):
        g.add((inst, _pred("phonetic"), Literal(phonetic)))

    # ``ex:pattern`` (minCount 1) on SentencePattern.
    #
    # The property states *the pattern the book teaches*, so it carries
    # the text of the pattern.  Both a sentence pattern and an example
    # sentence are published as ``ex:SentencePattern``: the pattern is
    # the sentence the pupil has to reproduce.
    if ent.kind in ("sentence_pattern", "example_sentence"):
        g.add((inst, _pred("pattern"), Literal(ent.label)))
    # ``ex:grammarRule`` (minCount 1) on GrammarPoint.  The rule the
    # book states is the line itself ("There are two locks.").
    if ent.kind == "grammar_point":
        g.add((inst, _pred("grammarRule"), Literal(ent.label)))

    # ``ex:PronunciationNoteShape`` demands ``skos:prefLabel`` (minCount 1)
    # and ``ex:pronunciationType`` (minCount 1, restricted to the values
    # of the shape's ``sh:in`` list).  The feature the note is about is
    # carried in ``label_alt`` — the extractor derived it from the text,
    # so nothing is invented here.
    if ent.kind == "pronunciation_note":
        g.add((inst, SKOS.prefLabel, Literal(ent.label)))
        if ent.label_alt:
            g.add((inst, _pred("pronunciationType"), Literal(ent.label_alt)))

    # PhonicsLetter has its own shape: ``ex:labelEn`` must be a SINGLE
    # upper-case letter (``^[A-Z]$``), ``skos:prefLabel`` is required and
    # ``ex:letterOrder`` gives the position of the letter in the alphabet.
    if ent.kind == "phonics_letter":
        letter = _single_letter(ent.label)
        g.set((inst, _pred("labelEn"), Literal(ent.label)))
        g.remove((inst, _pred("labelEn"), Literal(ent.label)))
        g.add((inst, _pred("labelEn"), Literal(letter)))
        g.set((inst, RDFS.label, Literal(ent.label)))
        g.remove((inst, RDFS.label, Literal(ent.label)))
        g.add((inst, RDFS.label, Literal(letter)))
        g.add((inst, SKOS.prefLabel, Literal(letter)))
        g.add((inst, _pred("letterOrder"), Literal(_letter_order(letter))))
        if ent.label_alt:
            g.add((inst, _pred("phonetic"), Literal(ent.label_alt)))

    if ent.related_node_uri:
        g.add((inst, _pred("relatedTo"), URIRef(ent.related_node_uri)))
    return g


def _single_letter(label: str) -> str:
    """First upper-case letter of a label ("Ii" -> "I")."""
    for ch in label or "":
        if ch.isalpha():
            return ch.upper()
    return "A"


def _letter_order(letter: str) -> int:
    """Position of the letter in the alphabet (A -> 1)."""
    if not letter or not letter[0].isalpha():
        return 1
    return ord(letter[0].upper()) - ord("A") + 1


def _attach_provenance(
    g: Graph,
    *,
    instance_uri: str,
    page_uri: str | None,
    block_uri: str | None,
) -> None:
    """Gắn ``ex:sourcePage`` + ``ex:sourceBlock`` vào graph cho 1 entity.

    Graph mutate in place. URI None → skip (giữ gọn).
    """
    inst = URIRef(instance_uri)
    if block_uri:
        g.add((inst, _pred("sourceBlock"), URIRef(block_uri)))
    if page_uri:
        g.add((inst, _pred("sourcePage"), URIRef(page_uri)))


def _build_page_lookup(provenance) -> dict[int, URIRef]:
    out: dict[int, URIRef] = {}
    raw = getattr(provenance, "page_uri_by_number", None) or {}
    for k, v in raw.items():
        try:
            out[int(k)] = URIRef(str(v))
        except (TypeError, ValueError):
            continue
    return out


def build_book_scaffold(book_identity) -> Graph:
    """Build the Grade / Book / CurriculumSeries scaffold of one book.

    The SHACL shapes declare ``sh:class ex:Grade`` on ``ex:partOfGrade``
    and ``sh:class ex:Book`` on ``ex:partOfBook``.  A shape constraint
    requires the referenced node to be *typed inside the validated
    graph*, so a link to a Grade that only exists in another named graph
    is reported as a violation.

    The scaffold re-declares those instances with the same URIs and the
    same labels as the catalogue graph, which keeps the two graphs
    consistent while making each graph self-contained.
    """
    g = Graph()
    if book_identity is None:
        return g
    # Without a known grade there is no Grade/Book instance to declare,
    # and a scaffold without them would be an orphan in the graph.
    if not getattr(book_identity, "is_known", False):
        return g

    grade_uri = getattr(book_identity, "grade_uri", None)
    book_uri = getattr(book_identity, "book_uri", None)
    series_uri = getattr(book_identity, "series_uri", None)
    grade_number = getattr(book_identity, "grade_number", None)
    tap_number = getattr(book_identity, "tap_number", None) or 1

    if series_uri:
        series = URIRef(series_uri)
        g.add((series, RDF.type, URIRef(ONTOLOGY_NS + "CurriculumSeries")))
        g.add((series, _pred("slug"), Literal("global-success")))
        g.add((series, _pred("labelEn"), Literal("Global Success")))
        g.add((series, _pred("labelVi"), Literal("Global Success")))

    if grade_uri and grade_number is not None:
        grade = URIRef(grade_uri)
        g.add((grade, RDF.type, URIRef(ONTOLOGY_NS + "Grade")))
        g.add((grade, _pred("slug"), Literal(f"gs-g{grade_number}")))
        g.add((grade, _pred("labelEn"), Literal(f"Grade {grade_number}")))
        g.add((grade, _pred("labelVi"), Literal(f"Lớp {grade_number}")))
        g.add((grade, _pred("gradeNumber"), Literal(grade_number)))
        if series_uri:
            g.add((grade, _pred("partOfCurriculum"), URIRef(series_uri)))

    if book_uri and grade_number is not None:
        book = URIRef(book_uri)
        g.add((book, RDF.type, URIRef(ONTOLOGY_NS + "Book")))
        g.add((book, _pred("slug"), Literal(f"gs-g{grade_number}-b{tap_number}")))
        g.add((book, _pred("labelEn"), Literal(f"Grade {grade_number} Book {tap_number}")))
        g.add((book, _pred("labelVi"), Literal(f"Lớp {grade_number} Tập {tap_number}")))
        g.add((book, _pred("gradeNumber"), Literal(grade_number)))
        g.add((book, _pred("bookNumber"), Literal(tap_number)))
        if series_uri:
            g.add((book, _pred("partOfCurriculum"), URIRef(series_uri)))
        if grade_uri:
            g.add((book, _pred("partOfGrade"), URIRef(grade_uri)))

    return g


def build_triples(
    nodes: Sequence[ClassNode],
    entities: Sequence[EntitySuggestion],
    *,
    provenance=None,
    book_identity=None,
    placement: dict[str, dict[str, str]] | None = None,
    catalogue_order: dict[tuple[str, int], int] | None = None,
    inverse_links: Graph | None = None,
) -> Graph:
    """Sinh rdflib.Graph chứa tất cả triples của nodes + entities + provenance.

    Args:
        nodes: heading nodes (Grade/Book/Unit/Lesson/...).
        entities: vocabulary/sentence/grammar suggestions.
        provenance: optional ``PageProvenance`` (Phase 13) có
            ``page_uri_by_number`` + ``block_uri_by_id``. Khi truyền, mỗi
            entity có ``page_number`` >= 1 sẽ được link tới SourcePage.
        book_identity: optional :class:`src.kb.book_identity.BookIdentity`
            — supplies the grade / tap links and the ordering numbers the
            SHACL shapes require on ``ex:Unit`` and ``ex:Lesson``.
        placement: optional ``{instance_uri: {path: target_uri}}`` — the
            hierarchy links resolved by the class router from the SHACL
            shapes.  When given it is authoritative for ``ex:partOfUnit``
            and ``ex:belongsTo``, so those links always point at the
            class the shape demands.
        inverse_links: optional graph of parent → child links produced
            by :func:`src.mapping.link_builder.build_inverse_links`.
            They are added verbatim; the builder has already checked
            that both ends of every link exist.

    Note:
        Backward-compatible — callers Phase 11.x/12 không truyền
        ``provenance`` thì behavior y nguyên.
    """
    g = Graph()
    unit_ancestor = _unit_ancestor_map(nodes)
    ordering = _ordering_map(nodes)
    placement = placement or {}
    nodes_by_uri = {n.instance_uri: n for n in nodes}
    g += build_book_scaffold(book_identity)
    for n in nodes:
        g += _class_node_triples(
            n,
            unit_ancestor=unit_ancestor,
            ordering=ordering,
            catalogue_order=catalogue_order,
            book_identity=book_identity,
            placement=placement.get(n.instance_uri) or {},
            nodes_by_uri=nodes_by_uri,
        )
    for e in entities:
        g += _entity_triples(e)

    # --- M05.2: relations extracted from the source --------------------
    # The relations are found by :mod:`src.mapping.relation_extractor` and
    # published on the **subject** entity.  Only a relation with evidence
    # in the source is emitted — an entity without an example simply has
    # no ``ex:exampleSentence``.
    for rel in extract_relations(entities):
        subject = URIRef(rel.subject_instance_uri)
        if _may_use_property(_class_of(g, subject), rel.relation):
            g.add((subject, _pred(rel.relation), Literal(rel.object_label)))

    if provenance is None:
        return g

    page_lookup = _build_page_lookup(provenance)
    block_lookup: dict[str, URIRef] = {}
    raw_block = getattr(provenance, "block_uri_by_id", None) or {}
    for k, v in raw_block.items():
        block_lookup[str(k)] = URIRef(str(v))

    # Attach provenance cho entities (vocab/sentence/...).
    for e in entities:
        try:
            p = int(getattr(e, "page_number", 0) or 0)
        except (TypeError, ValueError):
            p = 0
        page_uri_obj = page_lookup.get(p) if p >= 1 else None
        # ``ex:sourceBlock`` links the entity to the exact source line, so
        # an answer can be traced back to the block and the PDF page.
        block_uri_obj = None
        entity_block_id = str(getattr(e, "block_id", "") or "")
        if entity_block_id:
            block_uri_obj = block_lookup.get(entity_block_id)
        _attach_provenance(
            g,
            instance_uri=e.instance_uri,
            page_uri=str(page_uri_obj) if page_uri_obj else None,
            block_uri=str(block_uri_obj) if block_uri_obj else None,
        )
        # --- M03.3: the pages the entity appears on, besides the first --
        #
        # The same word is printed in several units ("ball" on page 12
        # *and* page 22).  The entity keeps one identity; the other pages
        # are published through ``ex:appearsOnPage`` — a property the
        # ontology already declares for exactly this question ("where
        # does this word appear?").
        extra_pages = [
            int(extra)
            for extra in (getattr(e, "page_numbers", None) or ())
            if int(extra) >= 1 and int(extra) != p
        ]
        for extra in extra_pages:
            extra_uri = page_lookup.get(extra)
            if extra_uri is None:
                continue
            # The TBox decides which class may carry the property: the
            # domain of ``ex:appearsOnPage`` does not list every entity
            # class, and a link the ontology forbids is a violation.
            if not _may_use_property(_class_of(g, URIRef(e.instance_uri)), "appearsOnPage"):
                continue
            g.add((URIRef(e.instance_uri), _pred("appearsOnPage"), extra_uri))

    # Attach provenance cho ClassNodes (Grade/Book/Unit/...).
    for n in nodes:
        try:
            p = int(getattr(n, "page_number", 0) or 0)
        except (TypeError, ValueError):
            p = 0
        page_uri_obj = page_lookup.get(p) if p >= 1 else None
        _attach_provenance(
            g,
            instance_uri=n.instance_uri,
            page_uri=str(page_uri_obj) if page_uri_obj else None,
            block_uri=None,
        )

    # --- Inverse (parent -> child) links ---------------------------------
    # The graph above carries the *child -> parent* direction
    # (``ex:partOfUnit``, ``ex:belongsTo``, ``ex:relatedTo``).  The
    # parent -> child direction (``ex:hasLesson``, ``ex:hasVocabulary``,
    # ``ex:appearsOnPage`` …) is what a consumer asks for and what the
    # SHACL shapes describe, so it is derived from the links that are
    # already there.  Nothing is invented: a link is emitted only when
    # both ends exist in the graph.
    if inverse_links:
        g += inverse_links

    return g


__all__ = ["build_triples"]
