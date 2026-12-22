"""The constraints the TBox declares for an object property.

Why this module exists
-----------------------
The ontology declares, for every object property, the classes that may
*carry* it (``rdfs:domain``) and the classes it may *point at*
(``rdfs:range``).  Two layers of the pipeline need those facts:

* the **class router** must not attach a node to a parent that the
  ontology does not allow it to point at.  ``ex:belongsTo`` links a
  node to its *direct* parent in the heading hierarchy and its range is
  ``ex:Unit, ex:Lesson`` — so a Section (a leaf of the hierarchy in
  this model) may not hold an Activity.  The router read the *depth* of
  the classes only, so it happily attached an Activity to a Section
  and the graph published ``ex:Activity ex:belongsTo ex:Section`` — a
  relation the TBox forbids and that no SHACL shape constrains, so the
  SHACL gate stayed green while the graph was wrong;
* the **triple builder** must not publish a link whose target is
  outside the range of the property.

The facts are read from ``ontology/education.ttl`` at runtime, so a
change of the ontology is picked up automatically and **no class name
is hard-coded** anywhere in the pipeline.

Caching
-------
The TBox is parsed once per process; the result of every lookup is
memoised.  An unreadable or malformed expression returns an empty allowlist,
so it cannot silently permit invalid relations.
"""
from __future__ import annotations

__version__ = "1.2.0"

import logging

from rdflib import Graph, URIRef
from rdflib.namespace import RDFS, OWL
from src.ontology.class_expressions import allowed_named_classes

from src.ontology.loader import ONTOLOGY_NS, load_ontology

log = logging.getLogger(__name__)

#: Cache: property name -> the classes it may point at / be carried by.
_DOMAIN_CACHE: dict[str, frozenset[str] | None] = {}
_RANGE_CACHE: dict[str, frozenset[str] | None] = {}


def _local(uri: object) -> str:
    text = str(uri)
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _classes_of(graph: Graph, prop: URIRef, predicate: URIRef) -> frozenset[str] | None:
    # Only the existing 3.0.0 TBox uses the legacy named alternatives.
    # Correct OWL semantics are mandatory for 3.1.0 and other documents.
    versions = {str(v) for v in graph.objects(None, OWL.versionInfo)}
    classes = allowed_named_classes(graph, prop, predicate, legacy_named_alternatives=versions == {"3.0.0"})
    return None if classes is None else frozenset(_local(c) for c in classes)


def property_domains(prop_name: str) -> frozenset[str] | None:
    """The classes that may *carry* ``prop_name`` (``rdfs:domain``).

    ``None`` means the TBox does not constrain the property — the
    caller may then use it anywhere. An empty frozenset means no
    asserted named class can satisfy the expression; fail closed.
    """
    if prop_name in _DOMAIN_CACHE:
        return _DOMAIN_CACHE[prop_name]
    try:
        onto = load_ontology()
        result = _classes_of(
            onto, URIRef(ONTOLOGY_NS + prop_name), RDFS.domain
        )
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("cannot read the domain of %s: %s", prop_name, exc)
        result = frozenset()
    _DOMAIN_CACHE[prop_name] = result
    return result


def property_ranges(prop_name: str) -> frozenset[str] | None:
    """The classes ``prop_name`` may *point at* (``rdfs:range``).

    ``None`` means the TBox does not constrain the range — the caller
    may then point the property at anything.
    """
    if prop_name in _RANGE_CACHE:
        return _RANGE_CACHE[prop_name]
    try:
        onto = load_ontology()
        result = _classes_of(
            onto, URIRef(ONTOLOGY_NS + prop_name), RDFS.range
        )
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("cannot read the range of %s: %s", prop_name, exc)
        result = frozenset()
    _RANGE_CACHE[prop_name] = result
    return result


def may_point_at(prop_name: str, target_class: str) -> bool:
    """True when ``prop_name`` may point at an instance of ``target_class``.

    A property the TBox does not constrain may point at anything; a
    property with a range may only point at one of the declared classes.
    """
    ranges = property_ranges(prop_name)
    if ranges is None:
        return True
    return _local(target_class) in ranges


def may_carry(prop_name: str, subject_class: str) -> bool:
    """True when an instance of ``subject_class`` may carry ``prop_name``."""
    domains = property_domains(prop_name)
    if domains is None:
        return True
    return _local(subject_class) in domains


def allowed_parents(prop_name: str) -> frozenset[str] | None:
    """The classes a hierarchy parent may belong to.

    A node that points at its parent through ``prop_name`` may only
    have a parent inside the range of that property.  ``None`` means
    the TBox does not constrain the property.
    """
    return property_ranges(prop_name)


__all__ = [
    "allowed_parents",
    "may_carry",
    "may_point_at",
    "property_domains",
    "property_ranges",
]
