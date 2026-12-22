"""Named-class projection of OWL domain/range expressions for mapping.

This is a conservative asserted-type allowlist, NOT an OWL reasoner.
Explicit unions are OR; intersections and repeated domain/range axioms
are AND. Only named classes and finite union/intersection expressions
are supported by this mapping contract. No blank-node IDs leak to callers.
"""
from __future__ import annotations
from rdflib import BNode, Graph, URIRef, RDF, RDFS, OWL


def _list(graph: Graph, head):
    seen = set()
    while head != RDF.nil:
        if head in seen or not isinstance(head, (BNode, URIRef)):
            raise ValueError("cyclic or malformed OWL RDF list")
        seen.add(head)
        first = list(graph.objects(head, RDF.first))
        rest = list(graph.objects(head, RDF.rest))
        if len(first) != 1 or len(rest) != 1:
            raise ValueError("malformed OWL RDF list")
        yield first[0]
        head = rest[0]


def expression(graph: Graph, node, seen=frozenset()):
    if isinstance(node, URIRef):
        return ("named", node)
    if not isinstance(node, BNode) or node in seen:
        raise ValueError("invalid or cyclic OWL class expression")
    operators = [(op, v) for op in (OWL.unionOf, OWL.intersectionOf)
                 for v in graph.objects(node, op)]
    if len(operators) != 1:
        raise ValueError("unsupported or ambiguous OWL class expression")
    op, head = operators[0]
    children = tuple(expression(graph, x, seen | {node}) for x in _list(graph, head))
    if not children:
        raise ValueError("empty OWL class expression")
    return ("or" if op == OWL.unionOf else "and", children)


def named_leaves(expr):
    op, value = expr
    if op == "named":
        return {value}
    return set().union(*(named_leaves(child) for child in value))


def _superclasses(graph, node):
    result, pending = {node, OWL.Thing}, [node]
    while pending:
        current = pending.pop()
        for parent in graph.objects(current, RDFS.subClassOf):
            if isinstance(parent, URIRef) and parent not in result:
                result.add(parent)
                pending.append(parent)
    return result


def matches(expr, asserted_supers):
    op, value = expr
    if op == "named":
        return value in asserted_supers
    if op == "or":
        return any(matches(x, asserted_supers) for x in value)
    return all(matches(x, asserted_supers) for x in value)


def allowed_named_classes(graph, prop, predicate, *, legacy_named_alternatives=False):
    roots = list(graph.objects(prop, predicate))
    if not roots:
        return None
    expressions = tuple(expression(graph, x) for x in roots)
    # Compatibility switch for the existing published TBox ONLY. Its
    # historic multiple named declarations were used as OR by mapping.
    # Do not use for new OWL documents or reasoner semantics.
    op = ("or" if legacy_named_alternatives and len(roots) > 1
          and all(isinstance(x, URIRef) for x in roots) else "and")
    combined = (op, expressions)
    universe = {x for x in graph.subjects(RDF.type, OWL.Class) if isinstance(x, URIRef)}
    universe |= named_leaves(combined)
    universe.discard(OWL.Nothing)
    # Preserve the existing unrestricted Thing contract explicitly.
    return frozenset(x for x in universe if matches(combined, _superclasses(graph, x)))
