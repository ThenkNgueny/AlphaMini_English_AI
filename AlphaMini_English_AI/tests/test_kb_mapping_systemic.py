"""Regression tests for the system-wide KB mapping / OWL fixes.

Root causes covered
-------------------
1. **Content types the ontology can express were dropped.**  The
   ontology declares ``ex:Instruction``, ``ex:Exercise``,
   ``ex:GrammarPoint``, ``ex:Dialogue`` and ``ex:SentencePattern``,
   but the entity extractor only ever produced
   ``ex:VocabularyItem``, ``ex:SentencePattern`` and
   ``ex:PhonicsLetter``.  Every instruction, exercise, grammar line and
   dialogue turn of a book was therefore **lost** (2040 of 2312 blocks
   on the Grade-1 volume).

2. **No report for a content type the mapping cannot express.**  A new
   kind of content must be *reported*, never silently dropped.

3. **An unsupported type must not be guessed.**  A block whose type is
   unknown keeps its text and is reported — it is not turned into a
   vocabulary entry because the regex happens to match.
"""
from __future__ import annotations

import unittest

from src.mapping.entity_extractor import extract_entities_with_stats


def _bl(page: int, ro: int, text: str, content_type: str, **extra) -> dict:
    block = {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {"reading_order": ro},
        "normalized_text": text,
        "raw_text": text,
        "content_type": content_type,
        "quality": {"confidence": 0.95},
    }
    block.update(extra)
    return block


class ContentTypeMappingTest(unittest.TestCase):
    """Every content type the ontology can express must reach the graph."""

    def test_instruction_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "Listen and number.", "instruction")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "instruction")
        self.assertTrue(entities[0].class_uri.endswith("Instruction"))

    def test_grammar_point_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "There are two locks.", "grammar")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "grammar_point")
        self.assertTrue(entities[0].class_uri.endswith("GrammarPoint"))

    def test_dialogue_turn_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "A: What's your hobby?", "dialogue")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "dialogue")
        self.assertTrue(entities[0].class_uri.endswith("Dialogue"))

    def test_example_sentence_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "I like painting.", "example_sentence")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "example_sentence")
        self.assertTrue(
            entities[0].class_uri.endswith(("SentencePattern", "ExampleSentence"))
        )

    def test_exercise_item_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "1. Listen and tick.", "exercise")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "exercise")
        self.assertTrue(entities[0].class_uri.endswith("Exercise"))

    def test_chant_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "Let's chant.", "chant")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertTrue(entities[0].class_uri.endswith(("Dialogue", "Chant")))

    def test_sentence_pattern_is_mapped(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "How many clocks?", "sentence_pattern")]
        )
        self.assertEqual(len(entities), 1, stats)
        self.assertEqual(entities[0].kind, "sentence_pattern")


class UnsupportedTypeReportingTest(unittest.TestCase):
    """A type the mapping cannot express must be reported, not dropped."""

    def test_unknown_type_is_reported(self):
        entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "Some brand new content type", "brand_new_type")]
        )
        self.assertEqual(len(entities), 0)
        self.assertIn(
            "unsupported_content_type:brand_new_type",
            stats["skip_reasons"],
        )

    def test_skip_reasons_are_machine_readable(self):
        _entities, stats = extract_entities_with_stats(
            [_bl(1, 1, "x", "brand_new_type")]
        )
        for reason in stats["skip_reasons"]:
            self.assertIsInstance(reason, str)
            self.assertTrue(reason)

    def test_every_block_is_accounted_for(self):
        """input == output + skipped, so no content can vanish silently."""
        blocks = [
            _bl(1, 1, "Listen and number.", "instruction"),
            _bl(1, 2, "black", "vocabulary"),
            _bl(1, 3, "x", "brand_new_type"),
        ]
        entities, stats = extract_entities_with_stats(blocks)
        self.assertEqual(
            stats["input"],
            stats["output"] + stats["skipped"],
            stats,
        )


if __name__ == "__main__":
    unittest.main()
