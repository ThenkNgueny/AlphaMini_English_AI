"""Conservative semantic identity decision; not wired into RDF publication.

A surface/headword key retrieves candidates. It cannot prove that two
source mentions are the same lexical sense or the same structural entity.
This module changes neither existing stable keys nor ontology/production URIs.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

__version__ = "1.0.0"


class IdentityDecision(str, Enum):
    MATCH = "MATCH"
    NO_MATCH = "NO_MATCH"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class IdentityEvidence:
    kind: str  # lexical_entry or structure
    label: str  # candidate surface, never an identity by itself
    source_block_id: str  # mention/occurrence provenance; never merged
    pos: str | None = None
    sense_id: str | None = None  # reviewed sense identifier, not a headword
    book_id: str | None = None
    parent_id: str | None = None


def decide_identity(left: IdentityEvidence, right: IdentityEvidence) -> IdentityDecision:
    """Return UNKNOWN rather than invent a sense or a structural parent.

    MATCH means a shared *lexical sense* or *source-scoped structure*, not
    identical mentions. The caller must not infer owl:sameAs from this alone.
    """
    if left.kind != right.kind:
        return IdentityDecision.NO_MATCH
    if left.label.strip().casefold() != right.label.strip().casefold():
        return IdentityDecision.NO_MATCH
    if not left.label.strip() or not left.source_block_id or not right.source_block_id:
        return IdentityDecision.UNKNOWN
    if left.kind == "lexical_entry":
        if left.pos and right.pos and left.pos.casefold() != right.pos.casefold():
            return IdentityDecision.NO_MATCH
        if left.sense_id and right.sense_id and left.sense_id != right.sense_id:
            return IdentityDecision.NO_MATCH
        if (left.pos and right.pos and left.pos.casefold() == right.pos.casefold()
                and left.sense_id and right.sense_id and left.sense_id == right.sense_id):
            return IdentityDecision.MATCH
        return IdentityDecision.UNKNOWN
    if left.kind == "structure":
        if left.book_id and right.book_id and left.book_id != right.book_id:
            return IdentityDecision.NO_MATCH
        if left.parent_id and right.parent_id and left.parent_id != right.parent_id:
            return IdentityDecision.NO_MATCH
        if all((left.book_id, right.book_id, left.parent_id, right.parent_id)):
            return IdentityDecision.MATCH
    return IdentityDecision.UNKNOWN
