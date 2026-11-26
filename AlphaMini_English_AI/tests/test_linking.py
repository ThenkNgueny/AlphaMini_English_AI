"""Unittest cho src.mapping.linking."""

from __future__ import annotations

import unittest

from src.structure.heading_detector import HeadingEvent
from src.structure.class_router import ClassNode
from src.mapping.entity_extractor import EntitySuggestion
from src.mapping.linking import link, _page_index
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS


def _h(sk="GS-SEC-FAKE", page=1, ro=1, cls="section"):
    return HeadingEvent(
        page_number=page,
        block_id="b",
        reading_order=ro,
        classification=cls,
        canonical_key="k",
        canonical_label_en=sk,
        canonical_label_vi=None,
        stable_key=sk,
        raw_text=sk,
        cleaned_text=sk,
        confidence=0.95,
        ocr_corrected=False,
    )


def _node(sk="GS-SEC-FAKE", parent=None, page=1, ro=1, class_name="Section"):
    return ClassNode(
        heading=_h(sk, page, ro),
        class_uri=f"{ONTOLOGY_NS}{class_name}",
        instance_uri=f"{RESOURCE_NS}{sk}",
        parent_uri=parent,
        depth=0,
    )


def _ent(sk="GS-VOCAB-school", page=3, ro=2, related=None):
    return EntitySuggestion(
        kind="vocabulary",
        class_uri=f"{ONTOLOGY_NS}VocabularyItem",
        label="school",
        label_alt="trường học",
        stable_key=sk,
        instance_uri=f"{RESOURCE_NS}{sk}",
        source_text="school. trường học",
        page_number=page,
        reading_order=ro,
        related_node_uri=related,
        confidence=0.95,
    )


class LinkingSmokeTest(unittest.TestCase):
    def test_empty(self):
        n, e = link([], [])
        self.assertEqual(n, [])
        self.assertEqual(e, [])

    def test_entities_dedup_by_stable_key(self):
        e1 = _ent(sk="GS-VOCAB-school")
        e2 = _ent(sk="GS-VOCAB-school", page=10, ro=20)
        n, e = link([], [e1, e2])
        # Same stable_key → 1 kept
        self.assertEqual(len(e), 1)

    def test_entity_attaches_to_nearest_preceding_node(self):
        sec = _node(sk="GS-SEC-ICONS", page=3, ro=1)
        ent = _ent(related=None, page=3, ro=2)
        n, e = link([sec], [ent])
        self.assertEqual(e[0].related_node_uri, sec.instance_uri)

    def test_parent_uri_dangling_is_none(self):
        sec = _node(sk="GS-SEC-ICONS")
        unit = _node(
            sk="GS-UNIT-1",
            parent=f"{RESOURCE_NS}GS-SEC-NONEXISTENT",
            class_name="Unit",
        )
        n, e = link([sec, unit], [])
        # parent_uri of dangling Unit should become None
        unit_after = [x for x in n if x.stable_key == "GS-UNIT-1"][0]
        self.assertIsNone(unit_after.parent_uri)

    def test_determinism_same_input_same_output(self):
        sec = _node(sk="GS-SEC-ICONS")
        e1 = _ent(sk="GS-VOCAB-cat")
        e2 = _ent(sk="GS-VOCAB-dog", page=5, ro=10, related=sec.instance_uri)
        n1, e1out = link([sec], [e1, e2])
        n2, e2out = link([sec], [e1, e2])
        self.assertEqual(
            [(x.stable_key, x.parent_uri) for x in n1],
            [(x.stable_key, x.parent_uri) for x in n2],
        )
        self.assertEqual(
            [(x.stable_key, x.related_node_uri) for x in e1out],
            [(x.stable_key, x.related_node_uri) for x in e2out],
        )


if __name__ == "__main__":
    unittest.main()
