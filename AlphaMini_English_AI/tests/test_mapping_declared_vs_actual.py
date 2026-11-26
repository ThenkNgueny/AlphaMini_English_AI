"""Regression tests — the mapping must match the ontology it declares.

Root cause (Master Task, Group 2 — Mapping & OWL)
--------------------------------------------------
``src/mapping/entity_extractor.py`` publishes a table
(:data:`CONTENT_TYPE_TO_ONTOLOGY`) that maps every Dataset ``content_type``
to the ontology class it becomes.  The table and the *extractors* drifted
apart:

* ``pronunciation`` was declared to become ``ex:PronunciationNote`` — a
  class the ontology declares with its own shape
  (``ex:PronunciationNoteShape``: ``skos:prefLabel`` +
  ``ex:pronunciationType`` + ``ex:partOfUnit``) — but the extractor
  actually built an ``ex:GrammarPoint``.  So a pronunciation note was
  published as a grammar rule: wrong semantics, and the
  ``ex:PronunciationNote`` class was never instantiated at all.

* ``phrase`` is a taxonomy content type with **no** entry in the table,
  so a phrase record would be reported as an *unsupported* type — a
  silent mapping gap.

These tests make the table and the extractors agree, and make the table
cover every content type the taxonomy can produce.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.ingestion.content_taxonomy import CONTENT_TYPES
from src.mapping.entity_extractor import (
    CONTENT_TYPE_TO_ONTOLOGY,
    extract_entities_with_stats,
)


# -----------------------------------------------------------------------
# 1. The declared table must agree with what the extractors build
# -----------------------------------------------------------------------


class TestDeclaredMappingMatchesTheExtractors:
    def test_a_pronunciation_record_becomes_a_pronunciation_note(self) -> None:
        """A pronunciation record must NOT be published as a grammar rule.

        The ontology declares ``ex:PronunciationNote`` with its own shape
        (``skos:prefLabel``, ``ex:pronunciationType``); publishing the
        record as ``ex:GrammarPoint`` states the wrong thing about the
        book and leaves ``ex:PronunciationNote`` empty.
        """
        blocks = [
            {
                "block_id": "b1",
                "page_number": 7,
                "normalized_text": "Pay attention to the intonation.",
                "assembled_text": "Pay attention to the intonation.",
                "content_type": "pronunciation",
                "layout": {"reading_order": 0},
            }
        ]
        entities, stats = extract_entities_with_stats(blocks)

        classes = {e.class_uri.rsplit("#", 1)[-1] for e in entities}
        assert classes == {"PronunciationNote"}, (
            f"a pronunciation record must map to PronunciationNote, got {classes}"
        )
        assert stats["by_kind"].get("pronunciation_note", 0) == 1

    def test_a_grammar_record_stays_a_grammar_point(self) -> None:
        """The neighbouring type must keep its own class."""
        blocks = [
            {
                "block_id": "b1",
                "page_number": 7,
                "normalized_text": "There are two locks in the picture.",
                "assembled_text": "There are two locks in the picture.",
                "content_type": "grammar",
                "layout": {"reading_order": 0},
            }
        ]
        entities, _stats = extract_entities_with_stats(blocks)
        classes = {e.class_uri.rsplit("#", 1)[-1] for e in entities}
        assert classes == {"GrammarPoint"}


# -----------------------------------------------------------------------
# 2. Every taxonomy content type must have a declared mapping
# -----------------------------------------------------------------------


class TestEveryContentTypeHasAMapping:
    def test_no_taxonomy_type_is_missing_from_the_table(self) -> None:
        """A type the taxonomy can produce must not be an *unknown* type.

        ``phrase`` was a taxonomy type with no entry in the table, so a
        phrase record would be reported as ``unsupported_content_type`` —
        the data would vanish from the graph and the gap would look like
        a bug in the book rather than a gap in the mapping.
        """
        missing = sorted(CONTENT_TYPES - set(CONTENT_TYPE_TO_ONTOLOGY))
        # ``heading`` is structure (a ClassNode), not an entity.
        # ``other`` is page furniture, ``needs_review`` is ambiguous.
        allowed_gaps = {"heading", "other", "needs_review"}
        assert not (set(missing) - allowed_gaps), (
            f"content types without a declared mapping: {missing}"
        )

    def test_every_declared_target_is_a_real_ontology_class(self) -> None:
        from src.ontology.loader import load_ontology
        from rdflib import RDF
        from rdflib.namespace import OWL

        onto = load_ontology()
        owl_classes = {
            str(o).rsplit("#", 1)[-1]
            for o in onto.subjects(RDF.type, OWL.Class)
        }
        unknown = sorted(
            {
                cls
                for cls in CONTENT_TYPE_TO_ONTOLOGY.values()
                if cls not in owl_classes
            }
        )
        assert not unknown, f"mapping targets a non-existent OWL class: {unknown}"
