"""Regression: general source sentence coverage, not per-word hardcoded answers.

Search result fragments are not automatically complete example sentences. Query
all eligible SourceBlock kinds, keep exact provenance and reject non-sentences.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.entity_linker import link_entities
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import ConversationContext
from src.question_answering.source_sentence_fallback_v3 import verified_sentence_spans
from src.question_answering.source_sentence_quality_v3 import sentence_quality_score
from src.question_answering.source_usage_examples_v3 import answer_word_usage
import re

G1 = "urn:alphamini:kb-v3:source:" + "a" * 64
G2 = "urn:alphamini:kb-v3:source:" + "b" * 64


@pytest.mark.parametrize("sentence", [
    "My uncle's a pilot.",
    "Jane's a painter.",
    "My aunt's in the kitchen.",
    "The girl's a singer.",
])
def test_generic_noun_subject_copula_sentence(sentence):
    assert sentence_quality_score(sentence) is not None


@pytest.mark.parametrize("phrase", [
    "My uncle's hat.",
    "The girl's uniform.",
    "Pilot, pilot, pilot.",
    "I'd like to be a pilot because",
    "A pilot and a doctor.",
])
def test_non_sentence_or_possessive_fragment_not_accepted(phrase):
    assert sentence_quality_score(phrase) is None


def test_two_full_sentences_split_with_original_source_block_retained():
    s = "Yes, I would. I'd like to be a pilot."
    exact = re.compile(r"(?<![A-Za-z])pilot(?![A-Za-z])", re.I)
    assert verified_sentence_spans(s, exact) == ["I'd like to be a pilot."]


def test_scoped_word_usage_finds_sentences_beyond_example_type_and_dedups():
    candidates = [
        (G1, "daaaaaaaa-p0012-b0001", 12, "My uncle's a pilot.", "other"),
        (G1, "daaaaaaaa-p0013-b0001", 13, "I want to be a pilot.", "sentence_pattern"),
        (G1, "daaaaaaaa-p0014-b0001", 14, "Yes, I would. I'd like to be a pilot.", "dialogue"),
        (G1, "daaaaaaaa-p0015-b0001", 15, "I'd like to be a pilot.", "example_sentence"),
        (G1, "daaaaaaaa-p0016-b0001", 16, "Pilot, pilot, pilot.", "example_sentence"),
        (G1, "daaaaaaaa-p0017-b0001", 17, "I'd like to be a pilot because", "other"),
        (G1, "daaaaaaaa-p0018-b0001", 18, "My uncle's pilot.", "other"),
        (G1, "daaaaaaaa-p0019-b0001", 19, "My uncle knows several pilots.", "dialogue"),
        (G2, "dbbbbbbbb-p0012-b0001", 12, "He wants to become a pilot.", "other"),
    ]

    class SourceClient:
        def __init__(self):
            self.sql = []
        def query(self, sparql):
            self.sql.append(sparql)
            # Deliberately ignore SPARQL: QA must still reject foreign graph
            # and wrong-scope results on its own.
            return {"results": {"bindings": [
                {"g":g, "blockId":b, "pageNum":str(p), "label":line, "kind":kind}
                for g,b,p,line,kind in candidates
            ]}}

    client = SourceClient()
    service = SimpleNamespace(
        context=ConversationContext(), fuseki=client,
        _graph_index=lambda: SimpleNamespace(
            dataset_graphs=[G1,G2],
            dataset_books={G1:[SimpleNamespace(grade=5,volume=1)],
                           G2:[SimpleNamespace(grade=5,volume=2)]}),
        _apply_context=lambda entities: entities,
        _bindings_to_rows=lambda bindings: bindings,
    )
    request = "Find 10 sentences using pilot in grade 5 volume 1"
    entities = link_entities(request)
    assert entities.grades == [5] and entities.volumes == [1]
    result = answer_word_usage(
        service, request, term="pilot",
        entities=entities, intent=IntentDecision("GET_WORD_USAGE", .95)
    )
    assert result.error is None
    assert len(result.rows) == 3
    assert [r["display_label"] for r in result.rows] == [
        "My uncle's a pilot.",
        "I want to be a pilot.",
        "I'd like to be a pilot.",
    ]
    assert all(r["grade"] == "5" and r["volume"] == "1" for r in result.rows)
    assert all(r["graph"] == G1 and r["block"] for r in result.rows)
    assert result.rows[2]["label"] == "Yes, I would. I'd like to be a pilot."
    assert result.rows[2]["source_fragment_of_block"] is True
    assert 'Chỉ tìm được 3/10' in result.answer_text
    assert len(client.sql) == 1
    assert '"sentence_pattern"' in client.sql[0] and '"other"' in client.sql[0]
    assert 'FILTER(CONTAINS' in client.sql[0]
