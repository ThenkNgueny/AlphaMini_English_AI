"""Conservative incremental Word Sense linking for reviewed source evidence.

Candidate headwords never imply identity. A reviewer/source annotation must
supply BOTH POS and a stable reviewed sense ID. The resulting SKOS concept
links are a *separate proposed graph*, never silently published into KB.
No Dataset, Canonical, Ontology or Fuseki side effects.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SKOS, PROV

from src.mapping.semantic_identity import (
    IdentityEvidence, IdentityDecision, decide_identity,
)

__version__ = "1.1.0"


@dataclass(frozen=True)
class SenseOccurrence:
    dataset_id: str
    block_id: str
    label: str
    pos: str | None = None
    sense_id: str | None = None
    source_block_uri: str | None = None

    def identity(self) -> IdentityEvidence:
        return IdentityEvidence(
            kind="lexical_entry",
            label=self.label,
            source_block_id=self.block_id,
            pos=self.pos,
            sense_id=self.sense_id,
        )

    def key(self) -> tuple[str, str]:
        return self.dataset_id, self.block_id


@dataclass(frozen=True)
class SenseLink:
    new: SenseOccurrence
    existing: SenseOccurrence


@dataclass
class IncrementalSenseResult:
    matches: list[SenseLink]
    unresolved: list[SenseOccurrence]
    rejected: list[SenseOccurrence]
    candidates_checked: int
    duplicates_skipped: int


def compare_to_existing(
    existing: Iterable[SenseOccurrence],
    incoming: Iterable[SenseOccurrence],
) -> IncrementalSenseResult:
    """Compare incoming occurrences to existing reviewed knowledge.

    A new occurrence is MATCH only if POS and reviewed sense_id agree.
    Mismatched explicit sense/POS is NO_MATCH; missing evidence is UNKNOWN.
    Multiple existing matching blocks are retained as distinct provenance.
    """
    index: dict[str, list[SenseOccurrence]] = {}
    known: dict[tuple[str, str], SenseOccurrence] = {}
    for item in existing:
        previous = known.get(item.key())
        if previous is not None:
            if previous != item:
                raise ValueError(f"conflicting existing sense annotation: {item.key()}")
            continue
        index.setdefault(item.label.strip().casefold(), []).append(item)
        known[item.key()] = item
    matches: list[SenseLink] = []
    unresolved: list[SenseOccurrence] = []
    rejected: list[SenseOccurrence] = []
    visited: dict[tuple[str, str], SenseOccurrence] = {}
    checked = duplicate_count = 0
    for item in incoming:
        previous = known.get(item.key()) or visited.get(item.key())
        if previous is not None:
            if previous != item:
                raise ValueError(f"changed reviewed source annotation needs migration: {item.key()}")
            duplicate_count += 1
            continue
        visited[item.key()] = item
        candidates = index.get(item.label.strip().casefold(), [])
        decisions = []
        for candidate in candidates:
            checked += 1
            verdict = decide_identity(item.identity(), candidate.identity())
            decisions.append((verdict, candidate))
        positives = [candidate for verdict, candidate in decisions if verdict == IdentityDecision.MATCH]
        if positives:
            matches.extend(SenseLink(item, candidate) for candidate in positives)
        elif any(verdict == IdentityDecision.UNKNOWN for verdict, _ in decisions) or not candidates:
            unresolved.append(item)
        else:
            rejected.append(item)
    return IncrementalSenseResult(matches, unresolved, rejected, checked, duplicate_count)


def _concept_uri(item: SenseOccurrence) -> URIRef:
    evidence = f"{item.dataset_id}|{item.block_id}"
    token = hashlib.sha256(evidence.encode("utf-8")).hexdigest()[:24]
    return URIRef(f"urn:alphamini:reviewed-sense-occurrence:{token}")


def build_reviewed_sense_graph(result: IncrementalSenseResult) -> Graph:
    """RDF test/proposal graph of reviewed cross-source SKOS matches.

    Do not use owl:sameAs. Do not reuse vocabulary/headword URIs as identity.
    Only matches with explicit reviewed POS and sense IDs can be published
    into the *proposed* graph (caller controls any staging operation).
    """
    graph = Graph()
    for link in result.matches:
        assert all((link.new.pos, link.existing.pos,
                    link.new.sense_id, link.existing.sense_id))
        left, right = _concept_uri(link.new), _concept_uri(link.existing)
        for uri, item in ((left, link.new), (right, link.existing)):
            graph.add((uri, RDF.type, SKOS.Concept))
            graph.add((uri, SKOS.prefLabel, Literal(item.label)))
            if item.source_block_uri:
                graph.add((uri, PROV.wasDerivedFrom, URIRef(item.source_block_uri)))
        graph.add((left, SKOS.exactMatch, right))
    return graph
