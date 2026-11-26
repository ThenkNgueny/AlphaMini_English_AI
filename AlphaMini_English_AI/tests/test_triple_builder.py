"""Unittest cho src.mapping.triple_builder."""

from __future__ import annotations

import unittest

from rdflib import RDF, URIRef

from src.mapping.triple_builder import build_triples
from src.structure.heading_detector import HeadingEvent
from src.structure.class_router import ClassNode
from src.mapping.entity_extractor import EntitySuggestion
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS


def _node(stable_key="GS-SEC-FAKE", class_name="Section",
          canonical_label="Fake", parent_uri=None,
          page_number=1, reading_order=1):
    h = HeadingEvent(
        page_number=page_number,
        block_id="b1",
        reading_order=reading_order,
        classification="section",
        canonical_key="sec-fake",
        canonical_label_en=canonical_label,
        canonical_label_vi=None,
        stable_key=stable_key,
        raw_text="Fake",
        cleaned_text="Fake",
        confidence=0.95,
        ocr_corrected=False,
    )
    return ClassNode(
        heading=h,
        class_uri=f"{ONTOLOGY_NS}{class_name}",
        instance_uri=f"{RESOURCE_NS}{stable_key}",
        parent_uri=parent_uri,
        depth=0,
    )


def _entity(**kw):
    kw.setdefault("kind", "vocabulary")
    kw.setdefault("class_uri", f"{ONTOLOGY_NS}VocabularyItem")
    kw.setdefault("label", "school")
    kw.setdefault("label_alt", "trường học")
    kw.setdefault("stable_key", "GS-VOCAB-school")
    kw.setdefault("instance_uri", f"{RESOURCE_NS}GS-VOCAB-school")
    kw.setdefault("source_text", "school. trường học")
    kw.setdefault("page_number", 5)
    kw.setdefault("reading_order", 7)
    kw.setdefault("related_node_uri", None)
    kw.setdefault("confidence", 0.95)
    return EntitySuggestion(**kw)


class TripleBuilderSmokeTest(unittest.TestCase):
    def test_empty_input_yields_empty_graph(self):
        g = build_triples([], [])
        self.assertEqual(len(g), 0)

    def test_class_node_yields_at_least_rdf_type_triple(self):
        n = _node()
        g = build_triples([n], [])
        self.assertIn(
            (URIRef(n.instance_uri), RDF.type, URIRef(f"{ONTOLOGY_NS}Section")),
            g,
        )
        # The SHACL shapes require ex:slug + ex:labelEn on every instance.
        self.assertTrue(
            list(g.triples((URIRef(n.instance_uri),
                            URIRef(f"{ONTOLOGY_NS}slug"), None))),
            "class node must carry ex:slug",
        )
        self.assertTrue(
            list(g.triples((URIRef(n.instance_uri),
                            URIRef(f"{ONTOLOGY_NS}labelEn"), None))),
            "class node must carry ex:labelEn",
        )

    def test_parent_uri_emitted(self):
        parent_uri = f"{RESOURCE_NS}GS-SEC-PARENT"
        n = _node(parent_uri=parent_uri)
        g = build_triples([n], [])
        self.assertIn(
            (URIRef(n.instance_uri), URIRef(f"{ONTOLOGY_NS}belongsTo"),
             URIRef(parent_uri)),
            g,
        )

    def test_entity_yields_at_least_rdf_type_triple(self):
        e = _entity()
        g = build_triples([], [e])
        self.assertIn(
            (URIRef(e.instance_uri), RDF.type, URIRef(f"{ONTOLOGY_NS}VocabularyItem")),
            g,
        )
        # ex:translationVi is required on VocabularyItem by the shapes.
        self.assertTrue(
            list(g.triples((URIRef(e.instance_uri),
                            URIRef(f"{ONTOLOGY_NS}translationVi"), None))),
            "vocabulary entity must carry ex:translationVi",
        )

    def test_determinism_same_input_same_triples(self):
        n = _node()
        e = _entity()
        g1 = build_triples([n], [e])
        g2 = build_triples([n], [e])
        self.assertEqual(set(g1), set(g2))
        self.assertEqual(len(g1), len(g2))


class PageProvenanceTripleBuilderTests(unittest.TestCase):
    """Phase 13 PAGE PROVENANCE: build_triples gắn ex:sourcePage cho entity/node."""

    def _prov(self, pages, blocks=None):
        from src.kb.page_provenance import PageProvenance
        from rdflib import Graph
        if blocks is None:
            blocks = {}
        return PageProvenance(
            graph=Graph(),
            page_uri_by_number={int(k): v for k, v in pages.items()},
            block_uri_by_id=dict(blocks),
            pdf_label="OtherGS",
            document_sha16="deadbeefcafebabe",
        )

    def test_entity_gets_source_page_link(self):
        e = _entity(page_number=7)
        prov = self._prov({7: f"{RESOURCE_NS}page7"})
        g = build_triples([], [e], provenance=prov)
        triples = list(g.triples((URIRef(e.instance_uri),
                                  URIRef(f"{ONTOLOGY_NS}sourcePage"),
                                  None)))
        self.assertEqual(len(triples), 1, "vocab phai co 1 sourcePage link")
        self.assertEqual(str(triples[0][2]), f"{RESOURCE_NS}page7")

    def test_node_gets_source_page_link(self):
        n = _node(page_number=3)
        prov = self._prov({3: f"{RESOURCE_NS}page3"})
        g = build_triples([n], [], provenance=prov)
        triples = list(g.triples((URIRef(n.instance_uri),
                                  URIRef(f"{ONTOLOGY_NS}sourcePage"),
                                  None)))
        self.assertEqual(len(triples), 1, "node phai co 1 sourcePage link")

    def test_no_provenance_means_no_sourcepage(self):
        e = _entity(page_number=7)
        g = build_triples([], [e])
        triples = list(g.triples((URIRef(e.instance_uri),
                                  URIRef(f"{ONTOLOGY_NS}sourcePage"),
                                  None)))
        self.assertEqual(len(triples), 0)

    def test_unknown_page_skips_sourcepage(self):
        e = _entity(page_number=999)
        prov = self._prov({7: f"{RESOURCE_NS}page7"})
        g = build_triples([], [e], provenance=prov)
        triples = list(g.triples((URIRef(e.instance_uri),
                                  URIRef(f"{ONTOLOGY_NS}sourcePage"),
                                  None)))
        self.assertEqual(len(triples), 0, "page 999 khong co lookup")

    def test_zero_page_skips_sourcepage(self):
        e = _entity(page_number=0)
        prov = self._prov({1: f"{RESOURCE_NS}page1"})
        g = build_triples([], [e], provenance=prov)
        triples = list(g.triples((URIRef(e.instance_uri),
                                  URIRef(f"{ONTOLOGY_NS}sourcePage"),
                                  None)))
        self.assertEqual(len(triples), 0)


if __name__ == "__main__":
    unittest.main()
