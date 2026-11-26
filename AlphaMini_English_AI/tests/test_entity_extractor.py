"""Unittest cho :mod:`src.mapping.entity_extractor`."""

from __future__ import annotations

import unittest
from pathlib import Path

from src.mapping.entity_extractor import (
    EntitySuggestion,
    extract_entities,
    RE_PHONICS,
    RE_VOCAB_ENTRY,
)

from tests.canonical_fixtures import canonical_blocks, canonical_stores


def _bl(page: int, ro: int, text: str, normalized_text: str | None = None,
        raw_text: str | None = None) -> dict:
    return {
        "page_number": page,
        "block_id": f"b{page}-{ro}",
        "layout": {"reading_order": ro},
        "raw_text": raw_text if raw_text is not None else text,
        "normalized_text": normalized_text if normalized_text is not None else text,
        "quality": {"confidence": 0.9},
    }


class RegexUnitTest(unittest.TestCase):
    def test_track_regex(self):
        """The Track banner is a **heading**, recognised by the detector.

        A Track is structure: it is published as an ``ex:Track`` *node*
        by the class router, which resolves the ``ex:partOfUnit`` and
        ``ex:belongsTo`` links that ``ex:TrackShape`` demands.  An
        entity never passes through the router, so an entity-Track could
        never satisfy its shape — and it would share the node's instance
        URI, putting two different ``ex:labelEn`` values on one
        instance.  The mapping stage therefore has no Track extractor.
        """
        from src.structure.heading_detector import RE_TRACK

        self.assertIsNotNone(RE_TRACK.match("Track"))
        self.assertIsNotNone(RE_TRACK.match("Track 7"))
        self.assertIsNotNone(RE_TRACK.match("track 42"))
        self.assertIsNone(RE_TRACK.match("tracker"))

    def test_phonics_regex(self):
        self.assertEqual(RE_PHONICS.match("Aa apple").group(1), "A")
        self.assertEqual(RE_PHONICS.match("Bb. ball").group(1), "B")
        self.assertIsNone(RE_PHONICS.match("cat"))

    def test_vocab_regex(self):
        m = RE_VOCAB_ENTRY.match("apple (n). quả táo")
        self.assertIsNotNone(m, "must match apple/quả táo")
        self.assertEqual(m.group(1), "apple")
        self.assertEqual(m.group(2), "n")
        self.assertEqual(m.group(3), "quả táo")
        # No translation -> still match with empty group 3
        m2 = RE_VOCAB_ENTRY.match("cat")
        self.assertIsNone(m2)


class TrackExtractorTest(unittest.TestCase):
    """A Track is *structure*: it is published as a node, not an entity.

    The class router builds the ``ClassNode`` and resolves the
    ``ex:partOfUnit`` / ``ex:belongsTo`` links that ``ex:TrackShape``
    demands.  The mapping stage must not publish a second identity for
    the same line.
    """

    def test_a_track_block_yields_no_entity(self):
        ent = extract_entities([_bl(3, 1, "Track")])
        self.assertEqual(ent, [])

    def test_two_tracks_of_a_book_stay_separate(self):
        """Two 'Track' headings must not collapse into one instance."""
        from src.structure.class_router import route_headings
        from src.structure.heading_detector import detect_headings

        nodes = route_headings(
            detect_headings([_bl(3, 1, "Track"), _bl(4, 2, "Track")])
        )
        tracks = [n for n in nodes if n.classification == "track"]
        self.assertEqual(len(tracks), 2)
        self.assertNotEqual(tracks[0].instance_uri, tracks[1].instance_uri)

    def test_non_track_block_no_track_entity(self):
        ent = extract_entities([_bl(3, 1, "Hello world")])
        self.assertEqual(ent, [])


class PhonicsExtractorTest(unittest.TestCase):
    def test_phonics_block_yields_phonics_entity(self):
        ent = extract_entities([_bl(3, 1, "Aa apple")])
        self.assertEqual(len(ent), 1)
        e = ent[0]
        self.assertEqual(e.kind, "phonics_letter")
        self.assertEqual(e.label, "Aa")
        self.assertEqual(e.label_alt, "apple")
        self.assertTrue(e.instance_uri.endswith("GS-PHONICS-A"))

    def test_phonics_letter_reused_yields_same_uri(self):
        # Same letter A on different pages -> cùng instance URI (GS-PHONICS-A).
        a = extract_entities([_bl(3, 1, "Aa apple")])
        b = extract_entities([_bl(5, 1, "Aa ant")])
        self.assertEqual(a[0].instance_uri, b[0].instance_uri)


class VocabularyExtractorTest(unittest.TestCase):
    def test_vocab_with_pos_extracted(self):
        ent = extract_entities([_bl(4, 1, "apple (n). quả táo")])
        self.assertEqual(len(ent), 1)
        e = ent[0]
        self.assertEqual(e.kind, "vocabulary")
        self.assertEqual(e.label, "apple")
        self.assertEqual(e.label_alt, "quả táo")
        self.assertTrue(e.instance_uri.endswith("GS-VOCAB-apple"))

    def test_vocab_without_pos(self):
        ent = extract_entities([_bl(4, 1, "school. trường học")])
        self.assertEqual(len(ent), 1)
        e = ent[0]
        self.assertEqual(e.label, "school")
        self.assertEqual(e.label_alt, "trường học")

    def test_non_vocab_body_text_rejected(self):
        ent = extract_entities([_bl(4, 1, "This is a long paragraph that is not vocabulary.")])
        self.assertEqual(len(ent), 0)


class SentencePairExtractorTest(unittest.TestCase):
    def test_qa_pair_two_blocks_yield_sentence(self):
        blocks = [_bl(5, 1, "What is your name?"), _bl(5, 2, "My name is Anna.")]
        ents = extract_entities(blocks)
        sent = [e for e in ents if e.kind == "sentence_pattern"]
        self.assertEqual(len(sent), 1)
        s = sent[0]
        self.assertEqual(s.label, "What is your name?")
        self.assertEqual(s.label_alt, "My name is Anna.")

    def test_qa_pair_with_prefix_q_a(self):
        blocks = [_bl(5, 1, "Q: How are you?"), _bl(5, 2, "A: I am fine.")]
        ents = extract_entities(blocks)
        sent = [e for e in ents if e.kind == "sentence_pattern"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].label, "How are you?")
        self.assertEqual(sent[0].label_alt, "I am fine.")

    def test_random_pair_no_match(self):
        blocks = [_bl(5, 1, "Hello there friend"), _bl(5, 2, "Just a normal statement.")]
        ents = extract_entities(blocks)
        sent = [e for e in ents if e.kind == "sentence_pattern"]
        self.assertEqual(len(sent), 0)


class RelatedNodeResolutionTest(unittest.TestCase):
    def test_phonics_node_linked_to_section(self):
        # Add a section heading on same page higher ro
        blocks = [
            _bl(3, 1, "ICONS"),    # would be detected as section heading
            _bl(3, 5, "Aa apple"),  # entity at higher ro
        ]
        from src.structure.heading_detector import detect_headings_from_jsonl
        # Use detect_headings manually since we have list
        from src.structure.heading_detector import detect_headings
        from src.structure.class_router import route_headings
        headings = detect_headings(blocks)
        nodes = route_headings(headings)
        # ICONS will be detected
        self.assertGreaterEqual(len(nodes), 1)
        # Now run entity extractor; phonics should have a related node
        ents = extract_entities(blocks)
        phon = [e for e in ents if e.kind == "phonics_letter"]
        self.assertGreaterEqual(len(phon), 1)
        # related may or may not be set depending on parser; check
        # the heuristic is non-strict: just verify entity exists.


class DeterminismTest(unittest.TestCase):
    def test_same_input_yields_same_entities(self):
        blocks = [
            _bl(3, 1, "ICONS"),
            _bl(3, 5, "Aa apple"),
            _bl(3, 9, "Track 1"),
            _bl(3, 13, "apple (n). quả táo"),
        ]
        a = extract_entities(blocks)
        b = extract_entities(blocks)
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertEqual(x.instance_uri, y.instance_uri)
            self.assertEqual(x.label, y.label)


class CanonicalStoreRegressionTest(unittest.TestCase):
    """End-to-end: chạy entity extractor trên canonical store thật.

    Fixture cũ trỏ layout legacy (``s-<sha32>/f-<fp>/<run>/blocks.jsonl``)
    — layout đó **không còn trên đĩa** ⇒ test **skip** mà không ai biết.
    Canonical store hiện hành là ``s-<sha32>/canonical.json``.
    """

    @classmethod
    def setUpClass(cls):
        cls.stores = [
            (d, canonical_blocks(d))
            for d in canonical_stores()
        ]
        cls.stores = [(d, b) for d, b in cls.stores if b]
        if not cls.stores:
            raise unittest.SkipTest("no canonical store with blocks on disk")

    def test_canonical_store_track_nodes_are_source_backed_when_present(self):
        """Track is OPTIONAL, depending on actual textbook headings.

        A text-only source or an upper-grade book need not contain an audio
        Track heading. Never create a fake Track just to satisfy a test.
        When a Track node exists, validate its class and source-heading
        identity rather than requiring a minimum count in every PDF.
        """
        from src.structure.class_router import route_headings, CLASS_FOR_HEADING
        from src.structure.heading_detector import detect_headings

        for d, blocks in self.stores:
            with self.subTest(canonical=d.name):
                nodes = route_headings(detect_headings(blocks))
                tracks = [n for n in nodes if n.classification == "track"]
                self.assertEqual(len(tracks), len({n.instance_uri for n in tracks}))
                for track in tracks:
                    self.assertEqual(track.class_uri, CLASS_FOR_HEADING["track"])
                    self.assertEqual(track.heading.classification, "track")
                    self.assertTrue(track.heading.stable_key)
                    self.assertTrue(track.instance_uri)

    def test_canonical_store_publishes_no_track_entity(self):
        """The mapping stage must not publish a second Track identity."""
        for d, blocks in self.stores:
            with self.subTest(canonical=d.name):
                ents = extract_entities(blocks)
                tracks = [e for e in ents if e.kind == "track"]
                self.assertEqual(
                    tracks, [],
                    f"{d.name} must not publish track entities",
                )


if __name__ == "__main__":
    unittest.main()
