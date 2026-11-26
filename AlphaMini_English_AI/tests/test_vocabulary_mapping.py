"""Vocabulary mapping + publish — regression for the dataset→vocabulary gap.

The bug
-------
The Dataset of the real Grade-3 textbook carries **24** blocks with
``content_type='vocabulary'`` (pages 67-75), but the published graph
contained **0** ``VocabularyItem``.

Root cause: :func:`src.mapping.entity_extractor._extract_vocabulary`
only accepted a *bilingual* entry (``headword`` + Vietnamese
translation separated by punctuation or brackets).  Every one of those
24 blocks is **monolingual English** — the textbook prints the
Vietnamese gloss only in the *Wordlist* at the back of the book
(pages 78-80), which is outside the ingested page range.  The extractor
therefore returned ``None`` for all 24 records and the skip reason was
``no_extractor_match:vocabulary``.

Second cause: the SHACL shape ``ex:VocabularyItemShape`` required
``ex:translationVi`` (minCount 1).  A vocabulary item extracted from a
unit page has no translation *in the source*, so satisfying the shape
would have meant inventing a meaning.

What these tests pin down
-------------------------
1. A monolingual vocabulary block becomes a ``VocabularyItem`` whose
   URI follows the schema's stable-key rule.
2. The item carries its provenance (page + block).
3. No translation is invented (``ex:translationVi`` is absent).
4. Structural labels (``2.a``, ``OK!``, ``Minh: May I``) are NOT
   turned into vocabulary items.
5. A record that is *not* typed ``vocabulary`` is not turned into one.
6. Bilingual entries keep working, including the inline-gloss form.
7. The same headword on two pages maps to ONE instance (no duplicates).
8. The RDF graph passes SHACL and the vocabulary lands in the right
   named graph — verified against a real Fuseki when one is reachable.
"""
from __future__ import annotations

import json
import os
import unittest
import urllib.request
from pathlib import Path

from rdflib import Graph, Literal, RDF, URIRef

from src.kb.dataset_loader import load_dataset
from src.kb.pipeline import run_pipeline
from src.mapping.entity_extractor import (
    extract_entities,
    extract_entities_with_stats,
)
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS
from src.ontology.shacl_validator import validate_graph

EX = ONTOLOGY_NS
ROOT = Path(__file__).resolve().parents[1]
REAL_DATASET = ROOT / "data" / "datasets" / "ds-0d20233d637d6d93"

FUSEKI_ENDPOINT = os.environ.get(
    "FUSEKI_BASE_URL", "http://localhost:3030"
).rstrip("/")
FUSEKI_DATASET = os.environ.get("FUSEKI_DATASET", "AlphaminiEnglishAi")


def _vocab_block(
    block_id: str,
    page: int,
    text: str,
    order: int,
    *,
    content_type: str = "vocabulary",
    subtype: str = "table_cell",
) -> dict:
    """A Dataset record typed as ``vocabulary``."""
    return {
        "block_id": block_id,
        "block_type": "TextBlock",
        "content_type": content_type,
        "content_subtype": subtype,
        "region": "vocabulary",
        "normalized_text": text,
        "raw_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "a" * 64,
        "layout": {
            "bbox": [10.0, 10.0 + order * 40, 400.0, 10.0 + order * 40],
            "coordinate_space": "cleaned_image_pixel",
            "reading_order": order,
        },
        "quality": {
            "confidence": 0.75,
            "needs_review": False,
            "review_reasons": [],
        },
        "provenance": {"source_sha256": "a" * 64, "page_number": page},
    }


class MonolingualVocabularyMappingTest(unittest.TestCase):
    """A vocabulary block without a Vietnamese gloss must still map."""

    def test_a_plain_english_headword_becomes_a_vocabulary_item(self):
        ents, stats = extract_entities_with_stats(
            [_vocab_block("b1", 67, "black", 6)]
        )
        self.assertEqual(stats["by_kind"].get("vocabulary"), 1)
        self.assertEqual(len(ents), 1)
        ent = ents[0]
        self.assertEqual(ent.kind, "vocabulary")
        self.assertEqual(ent.class_uri, EX + "VocabularyItem")
        self.assertEqual(ent.label, "black")
        self.assertIsNone(
            ent.label_alt,
            "a monolingual entry must not get an invented translation",
        )
        self.assertEqual(
            ent.instance_uri,
            RESOURCE_NS + "GS-VOCAB-black",
            "the URI must follow the stable-key rule of the schema",
        )

    def test_a_phrase_headword_becomes_a_vocabulary_item(self):
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 68, "play chess", 24, subtype="phrase_cell")]
        )
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].label, "play chess")
        self.assertEqual(
            ents[0].instance_uri, RESOURCE_NS + "GS-VOCAB-play-chess"
        )

    def test_the_item_keeps_its_provenance(self):
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 67, "brown", 8)]
        )
        ent = ents[0]
        self.assertEqual(ent.page_number, 67)
        self.assertEqual(ent.block_id, "b1")

    def test_a_list_marker_is_stripped_from_the_headword(self):
        """``1. I have`` is an item label plus a fragment — not a word."""
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 75, "1. I have", 14, subtype="phrase_cell")]
        )
        # The fragment starts like a sentence, so it is rejected.
        self.assertEqual(ents, [])

    def test_structural_labels_are_not_vocabulary(self):
        """Option labels, utterances, dialogue turns and section names carry no word."""
        rejected = [
            "2.a",          # listening-item option label
            "3.a",
            "OK!",          # an utterance
            ".They are",    # an OCR-split sentence
            "2. Minh: May I",  # a speaker-prefixed dialogue turn
            "UNIT 10",      # a section label
            "LESSON 1",
            "Track 97",
            "Review 2",
        ]
        for text in rejected:
            with self.subTest(text=text):
                ents, stats = extract_entities_with_stats(
                    [
                        _vocab_block(
                            "b1", 74, text, 6, subtype="phrase_cell"
                        )
                    ]
                )
                self.assertEqual(ents, [], f"{text!r} must not map")
                # Every rejected record must be **explained**: the block
                # is either structure the heading detector consumed, or
                # a record no extractor could read.  A block that is
                # neither would be a silent loss.
                reasons = stats["skip_reasons"]
                self.assertEqual(
                    sum(reasons.values()),
                    1,
                    f"{text!r} must have exactly one skip reason, got {reasons}",
                )
                self.assertTrue(
                    reasons.get("consumed_by_heading")
                    or reasons.get("no_extractor_match:vocabulary"),
                    f"{text!r} was skipped without a structural reason: {reasons}",
                )

    def test_a_record_not_typed_vocabulary_is_not_mapped(self):
        """The monolingual form must not swallow untyped records."""
        for content_type in ("other", "example_sentence", "heading"):
            with self.subTest(content_type=content_type):
                ents, _ = extract_entities_with_stats(
                    [
                        _vocab_block(
                            "b1",
                            68,
                            "68 Unit 10 - Break time activities",
                            32,
                            content_type=content_type,
                        )
                    ]
                )
                self.assertEqual(ents, [])

    def test_a_bilingual_entry_still_maps_with_its_translation(self):
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 67, "school bag (cặp sách)", 6)]
        )
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].label, "school bag")
        self.assertEqual(ents[0].label_alt, "cặp sách")

    def test_a_pos_marker_is_not_mistaken_for_a_translation(self):
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 67, "apple (n)", 6)]
        )
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].label, "apple")
        self.assertIsNone(ents[0].label_alt)

    def test_the_same_headword_on_two_pages_is_one_instance(self):
        """The linking step must collapse the duplicate."""
        from src.mapping.linking import link

        ents, _ = extract_entities_with_stats(
            [
                _vocab_block("b1", 70, "play football", 26),
                _vocab_block("b2", 71, "play football", 22),
            ]
        )
        self.assertEqual(len(ents), 2, "both occurrences are extracted")
        _nodes, linked = link([], ents)
        self.assertEqual(len(linked), 1, "one instance per headword")
        self.assertEqual(
            linked[0].instance_uri, RESOURCE_NS + "GS-VOCAB-play-football"
        )


class EnumerationTailIsNotATranslationTest(unittest.TestCase):
    """An enumeration tail must never become ``ex:translationVi``.

    The bug
    -------
    ``RE_VOCAB_ENTRY`` splits a cell at the first punctuation mark, so the
    chant cell ``"Eight, nine or ten."`` became headword ``"Eight"`` and
    tail ``"nine or ten"``.  The tail passed the old translation test
    ("at least two words") and was published as ``ex:translationVi`` —
    a property that means *Vietnamese meaning*.  Four items of the real
    Grade-1 Dataset carried an English string under that property.

    The fix drops the tail (it continues the enumeration, it is not a
    gloss) and keeps the source-backed headword.
    """

    def test_an_english_enumeration_tail_is_not_a_translation(self):
        for text in (
            "Eight, nine or ten.",
            "One, two, three, four.",
            "Five, six, seven, eight.",
            "Seven, eight, nine, ten.",
        ):
            with self.subTest(text=text):
                ents, _ = extract_entities_with_stats(
                    [_vocab_block("b1", 70, text, 6, subtype="table_cell")]
                )
                self.assertEqual(
                    len(ents), 1, f"{text!r} must still yield its headword"
                )
                self.assertIsNone(
                    ents[0].label_alt,
                    "an English enumeration tail is not a Vietnamese "
                    "translation",
                )

    def test_the_graph_carries_no_english_translation(self):
        from src.mapping.triple_builder import build_triples

        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 70, "Eight, nine or ten.", 6)]
        )
        g = build_triples([], ents)
        self.assertEqual(
            list(g.triples((None, URIRef(EX + "translationVi"), None))),
            [],
            "no English tail may be published as ex:translationVi",
        )

    def test_a_real_vietnamese_gloss_is_still_kept(self):
        """The fix must not drop a genuine translation."""
        for text, gloss in (
            ("apple (n). quả táo", "quả táo"),
            ("school bag (cặp sách)", "cặp sách"),
            ("school. trường học", "trường học"),
        ):
            with self.subTest(text=text):
                ents, _ = extract_entities_with_stats(
                    [_vocab_block("b1", 67, text, 6)]
                )
                self.assertEqual(len(ents), 1)
                self.assertEqual(ents[0].label_alt, gloss)

    def test_a_vietnamese_gloss_with_a_comma_is_still_kept(self):
        """A Vietnamese gloss may contain a comma — diacritics decide."""
        ents, _ = extract_entities_with_stats(
            [_vocab_block("b1", 67, "apple. mua và bán", 6)]
        )
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].label, "apple")
        self.assertEqual(ents[0].label_alt, "mua và bán")

    def test_an_untyped_enumeration_cell_is_not_a_vocabulary_item(self):
        """A chant/dialogue cell is not a vocabulary cell."""
        ents, stats = extract_entities_with_stats(
            [
                _vocab_block(
                    "b1", 70, "Eight, nine or ten.", 6, content_type="needs_review"
                )
            ]
        )
        self.assertEqual(ents, [])
        self.assertEqual(
            stats["skip_reasons"].get("no_qa_pair:needs_review"),
            1,
        )


class VocabularyRdfTest(unittest.TestCase):
    """The RDF of a monolingual vocabulary item."""

    def _graph(self, *blocks: dict) -> Graph:
        from src.mapping.triple_builder import build_triples

        ents, _ = extract_entities_with_stats(list(blocks))
        return build_triples([], ents)

    def test_the_item_is_typed_and_labelled(self):
        g = self._graph(_vocab_block("b1", 67, "black", 6))
        inst = URIRef(RESOURCE_NS + "GS-VOCAB-black")
        self.assertIn((inst, RDF.type, URIRef(EX + "VocabularyItem")), g)
        self.assertIn((inst, URIRef(EX + "labelEn"), Literal("black")), g)
        self.assertTrue(
            list(g.triples((inst, URIRef(EX + "slug"), None))),
            "ex:slug is required by the shapes",
        )

    def test_no_translation_is_invented(self):
        g = self._graph(_vocab_block("b1", 67, "black", 6))
        inst = URIRef(RESOURCE_NS + "GS-VOCAB-black")
        self.assertEqual(
            list(g.triples((inst, URIRef(EX + "translationVi"), None))),
            [],
            "the source carries no Vietnamese gloss — none may be invented",
        )

    def test_the_graph_conforms_to_the_shacl_shapes(self):
        g = self._graph(_vocab_block("b1", 67, "black", 6))
        report = validate_graph(g)
        self.assertTrue(
            report.conforms,
            "a monolingual vocabulary item must satisfy the shapes:\n"
            f"{report.violations_text[:2000]}",
        )
        self.assertEqual(report.n_violations, 0)


@unittest.skipUnless(
    REAL_DATASET.is_dir(),
    "real Dataset không có trong workspace",
)
class RealDatasetVocabularyTest(unittest.TestCase):
    """The real Dataset must produce vocabulary items."""

    def test_the_real_dataset_has_vocabulary_blocks(self):
        _data, blocks, _report = load_dataset(REAL_DATASET)
        typed = [
            b for b in blocks if b.get("content_type") == "vocabulary"
        ]
        self.assertGreater(
            len(typed), 0, "the real Dataset must carry vocabulary blocks"
        )

    def test_every_typed_vocabulary_block_maps_or_is_explained(self):
        """No vocabulary record may vanish without a recorded reason."""
        _data, blocks, _report = load_dataset(REAL_DATASET)
        _ents, stats = extract_entities_with_stats(blocks)
        unmatched = stats["skip_reasons"].get(
            "no_extractor_match:vocabulary", 0
        )
        matched = stats["by_kind"].get("vocabulary", 0)
        typed = sum(
            1 for b in blocks if b.get("content_type") == "vocabulary"
        )
        self.assertEqual(
            matched + unmatched,
            typed,
            "every vocabulary record must be either mapped or skipped "
            "with a reason",
        )
        self.assertGreater(
            matched,
            0,
            "the real Dataset must yield vocabulary items — this is the "
            "regression that produced 0 VocabularyItem in the graph",
        )

    def test_the_real_dataset_graph_carries_vocabulary_items(self):
        data, blocks, _report = load_dataset(REAL_DATASET)
        res = run_pipeline(
            blocks,
            dry_run=True,
            run_shacl=False,
            pdf_filename=data.get("source_filename"),
        )
        graph = res["graph"]
        count = len(
            list(
                graph.triples(
                    (None, RDF.type, URIRef(EX + "VocabularyItem"))
                )
            )
        )
        self.assertGreater(
            count,
            0,
            "the published graph must contain VocabularyItem instances",
        )

    def test_the_vocabulary_items_keep_their_page_provenance(self):
        data, blocks, _report = load_dataset(REAL_DATASET)
        res = run_pipeline(
            blocks,
            dry_run=True,
            run_shacl=False,
            pdf_filename=data.get("source_filename"),
        )
        graph = res["graph"]
        vocab = [
            s
            for s in graph.subjects(RDF.type, URIRef(EX + "VocabularyItem"))
        ]
        self.assertGreater(len(vocab), 0)
        for inst in vocab:
            pages = list(
                graph.triples((inst, URIRef(EX + "sourcePage"), None))
            )
            self.assertTrue(
                pages,
                f"{inst} must stay traceable to its source page",
            )


# ---------------------------------------------------------------------------
# Live Fuseki: the vocabulary must be readable back from the named graph
# ---------------------------------------------------------------------------

TEST_GRAPH_PREFIX = "urn:alphamini:kb:ds-vocabtest:"


def _fuseki_up() -> bool:
    """True when the live Fuseki answers a query on the target dataset.

    The SPARQL endpoint of a dataset is ``/<dataset>/query`` — the
    ``$/`` prefix belongs to the *admin* endpoints (``/$/datasets``), so
    ``/$/<dataset>/query`` is a 404 and the live test would never run.
    """
    try:
        with urllib.request.urlopen(
            f"{FUSEKI_ENDPOINT}/{FUSEKI_DATASET}/query"
            "?query=ASK%20%7B%7D",
            timeout=5,
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


FUSEKI_UP = _fuseki_up()


@unittest.skipUnless(FUSEKI_UP, "Fuseki server is not reachable")
class LiveVocabularyPublishTest(unittest.TestCase):
    """Publish a Dataset with vocabulary and read it back with SPARQL."""

    def setUp(self):
        from src.kb.fuseki_client import FusekiClient

        self.client = FusekiClient(
            endpoint=FUSEKI_ENDPOINT, dataset=FUSEKI_DATASET
        )

    def tearDown(self):
        for graph in self.client.list_graphs():
            if graph.startswith(TEST_GRAPH_PREFIX):
                try:
                    self.client.drop_named_graph(graph)
                except Exception:
                    pass

    def test_the_vocabulary_is_published_and_readable_back(self):
        import tempfile

        from src.kb.sync_service import sync_dataset_to_kb

        pages = [
            [
                _vocab_block("b1", 1, "UNIT 10", 1, content_type="heading"),
                _vocab_block("b2", 1, "LESSON 1", 2, content_type="heading"),
                _vocab_block("b3", 1, "black", 3),
                _vocab_block("b4", 1, "blue", 4),
            ],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset_dir = root / "datasets" / "ds-vocabtest"
            dataset_dir.mkdir(parents=True)
            (dataset_dir / "dataset.json").write_text(
                json.dumps(
                    {
                        "dataset_id": "ds-vocabtest",
                        "source_sha256": "a" * 64,
                        "source_filename": "Tieng-anh-3-Global-Success-Tap-1.pdf",
                        "version": "2.0",
                        "total_pages": 1,
                        "pages": [
                            {
                                "page_number": 1,
                                "block_count": len(pages[0]),
                                "blocks": pages[0],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            from src.ingestion.dataset_state import (
                DatasetState,
                DatasetStatus,
                save_state,
            )

            save_state(
                DatasetState(
                    dataset_id="ds-vocabtest",
                    source_sha256="a" * 64,
                    source_filename="Tieng-anh-3-Global-Success-Tap-1.pdf",
                    total_pages=1,
                    processed_pages={1},
                    failed_pages=set(),
                    status=DatasetStatus.COMPLETE,
                ),
                root / "datasets",
            )

            result = sync_dataset_to_kb(
                dataset_dir, fuseki=self.client, run_shacl=True
            )
            self.assertTrue(result.ok, "the publish must succeed")
            self.assertTrue(
                result.graph_uri.startswith(TEST_GRAPH_PREFIX),
                f"the test must not write outside its own graph prefix: "
                f"{result.graph_uri}",
            )
            self.assertTrue(result.shacl_conforms)

            # --- SPARQL read-back ---------------------------------------
            query = (
                "SELECT ?s ?label WHERE { "
                f"GRAPH <{result.graph_uri}> {{ "
                "?s a <https://alphamini.edu.vn/ontology#VocabularyItem> ; "
                "     <https://alphamini.edu.vn/ontology#labelEn> ?label . "
                "} }"
            )
            res = self.client.query(query)
            rows = res.get("results", {}).get("bindings", []) or []
            labels = sorted(
                r["label"]["value"] for r in rows if "label" in r
            )
            self.assertEqual(
                labels,
                ["black", "blue"],
                "both vocabulary items must be readable back from the "
                "named graph",
            )

            # --- idempotency --------------------------------------------
            again = sync_dataset_to_kb(
                dataset_dir, fuseki=self.client, run_shacl=True
            )
            self.assertTrue(again.ok)
            self.assertEqual(
                again.triple_count,
                result.triple_count,
                "re-publishing must not change the number of triples",
            )
            self.assertEqual(
                self.client.count_triples(result.graph_uri),
                result.triple_count,
                "the graph must not hold duplicates",
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
