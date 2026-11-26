"""Validate reviewed Word Sense claims against real Dataset source evidence.

Read-only adapter for incremental semantic linking. This never auto-labels a
sense, writes RDF to Fuseki, edits Dataset JSON, or invents source provenance.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from src.kb.dataset_loader import load_dataset
from src.mapping.incremental_senses import (
    SenseOccurrence, IncrementalSenseResult, compare_to_existing,
    build_reviewed_sense_graph,
)

__version__ = "1.0.0"


class InvalidSenseEvidence(ValueError):
    """A reviewed annotation cannot be grounded in the declared source."""


def validate_reviewed_dataset(
    dataset_dir: str | Path,
    claims: Iterable[SenseOccurrence],
    *,
    block_uri_by_id: Mapping[str, object],
) -> list[SenseOccurrence]:
    """Resolve strictly source-backed annotations, preserving input order.

    The mapping is produced by the actual RDF provenance builder, NOT a URI
    guessed from an entity headword or caller-supplied arbitrary reference.
    The caller is responsible for manually reviewing POS/sense_id; matching
    the source string alone cannot prove either property.
    """
    data, blocks, report = load_dataset(dataset_dir)
    dataset_id = Path(dataset_dir).name
    if data.get("dataset_id") != dataset_id:
        raise InvalidSenseEvidence("dataset ID mismatch")
    index = {str(b["block_id"]): b for b in blocks}
    validated: list[SenseOccurrence] = []
    for claim in claims:
        if claim.dataset_id != dataset_id:
            raise InvalidSenseEvidence("annotation refers to another dataset")
        block = index.get(claim.block_id)
        if block is None:
            raise InvalidSenseEvidence(f"unavailable source block: {claim.block_id}")
        label = claim.label.strip()
        if not label or not claim.pos or not claim.sense_id:
            raise InvalidSenseEvidence("explicit reviewed label, POS and sense required")
        texts = [str(block.get(k) or "") for k in (
            "normalized_text", "cleaned_text", "raw_text", "text"
        )]
        if not any(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.I)
                   for text in texts):
            raise InvalidSenseEvidence(f"reviewed label absent in {claim.block_id}")
        expected = block_uri_by_id.get(claim.block_id)
        if not expected or str(claim.source_block_uri or "") != str(expected):
            raise InvalidSenseEvidence(f"missing or mismatched SourceBlock URI: {claim.block_id}")
        validated.append(claim)
    return validated


@dataclass(frozen=True)
class ReviewedProposal:
    decisions: IncrementalSenseResult
    graph: object


def propose_reviewed_dataset_links(
    *,
    existing_dataset_dir: str | Path,
    new_dataset_dir: str | Path,
    existing_claims: Iterable[SenseOccurrence],
    new_claims: Iterable[SenseOccurrence],
    existing_block_uris: Mapping[str, object],
    new_block_uris: Mapping[str, object],
) -> ReviewedProposal:
    """Build an offline SKOS proposal for two source-verified datasets.

    Never publishes the proposal; callers still require SHACL, staging and
    explicit authorization to promote anything.
    """
    old = validate_reviewed_dataset(
        existing_dataset_dir, existing_claims, block_uri_by_id=existing_block_uris
    )
    new = validate_reviewed_dataset(
        new_dataset_dir, new_claims, block_uri_by_id=new_block_uris
    )
    result = compare_to_existing(old, new)
    return ReviewedProposal(result, build_reviewed_sense_graph(result))
