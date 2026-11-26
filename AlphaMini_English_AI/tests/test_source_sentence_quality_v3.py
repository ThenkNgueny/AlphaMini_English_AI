"""High-precision source sentence acceptance and ranking.

A sourceContentType='example_sentence' tag is not enough evidence that the
entire SourceBlock is a grammatical example for the requested word.
"""
from __future__ import annotations

from types import SimpleNamespace
import re

import pytest

from src.question_answering.source_sentence_quality_v3 import (
    is_complete_english_sentence, sentence_quality_score,
)
from src.question_answering.source_usage_examples_v3 import _source_sentence
from src.question_answering.source_sentence_batch_v3 import (
    _lookup_source_sentences,
)
from src.question_answering.service import ConversationContext

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


@pytest.mark.parametrize("text", [
    "Cloudy, cloudy, cloudy.",
    "Er, er, sister.",
    "A book, a book.",
    "Campsite, campsite, campsite.",
    "Meat, meat, meat.",
    "Doctor, doctor, doctor.",
    "He's Australian / Chinese.",
    "It's here / there.",
    "Would you likesome meat?",
    "Would you likeany bread?",
    "My sister and my sister.",
    "A lion and a tiger.",
    "Happy birthday to you.",
    "The alphabet song.",
    "Page 74.",
    "The blue and yellow.",
    "Count, count, count.",
    "She is a doctor. He is a farmer.",
    "Pass me the jam,",
    "My sister has",
    "M is for mouse.",
    "A is for apple.",
])
def test_reject_vocabulary_drill_worksheet_fragment_or_ocr_error(text):
    assert sentence_quality_score(text) is None, text
    assert not is_complete_english_sentence(text)


@pytest.mark.parametrize("text", [
    "It's cloudy in autumn.",
    "It's cool and cloudy.",
    "I don't like cloudy days.",
    "She's my sister.",
    "My sister has a round face and big eyes.",
    "I was at the campsite.",
    "Would you like some meat?",
    "Can you draw a van?",
    "I like jam.",
    "She's a doctor.",
    "My father is a doctor.",
    "It's twelve o'clock.",
    "The campsite is on the left.",
    "I played the guitar at the campsite.",
    "Open your book.",
    "What is your name?",
    "Where are you from?",
    "The children went to school yesterday.",
    "We saw a beautiful rainbow.",
    "There is a goat in the garden.",
])
def test_accept_complete_textbook_sentences(text):
    assert sentence_quality_score(text) is not None, text
    assert is_complete_english_sentence(text)


def test_source_sentence_executor_filters_bad_content_types_not_just_periods():
    match = re.compile(r"(?<![A-Za-z])cloudy(?![A-Za-z])", re.I)
    assert _source_sentence("Cloudy, cloudy, cloudy.", match) is None
    assert _source_sentence("It's cloudy in autumn.", match) == "It's cloudy in autumn."
    assert _source_sentence("It's cool and cloudy.", match) == "It's cool and cloudy."


def test_stacked_dialogue_markers_are_removed_only_from_display():
    pattern = re.compile(r"(?<![A-Za-z])campsite(?![A-Za-z])", re.I)
    raw = "2. A: What's she doing at the campsite?"
    assert _source_sentence(raw, pattern) == "What's she doing at the campsite?"
    assert raw == "2. A: What's she doing at the campsite?"


def test_no_silent_ocr_repair_while_preserving_valid_original():
    match = re.compile(r"(?<![A-Za-z])meat(?![A-Za-z])", re.I)
    assert _source_sentence("Would you likesome meat?", match) is None
    assert _source_sentence("Would you like some meat?", match) == "Would you like some meat?"


class SampleService:
    def __init__(self, samples):
        self.context = ConversationContext()
        self.fuseki = self
        self.samples = samples
        self.queries = []

    def _graph_index(self):
        book = SimpleNamespace(grade=4, volume=2)
        return SimpleNamespace(dataset_graphs=[GRAPH], dataset_books={GRAPH: [book]})

    def query(self, sparql):
        self.queries.append(sparql)
        word = next((w for w in self.samples if f'"{w}"' in sparql), None)
        lines = self.samples.get(word, [])
        return {
            "results": {
                "bindings": [{
                    "g": GRAPH,
                    "pageNum": str(45 + i),
                    "blockId": f"daaaaaaaa-p0045-b{i+1:04d}",
                    "label": line,
                } for i, line in enumerate(lines)]
            }
        }

    @staticmethod
    def _bindings_to_rows(rows):
        return rows


def _word(word):
    return {
        "word": word, "graph": GRAPH,
        "block": "daaaaaaaa-p0007-b0001",
    }


def test_ranks_more_informative_full_sentence_instead_of_first_sourceblock(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3._source_example_translations",
        lambda: {},
    )
    service = SampleService({
        "cloudy": [
            "Cloudy, cloudy, cloudy.",
            "It's cool and cloudy.",
            "I don't like cloudy days.",
            "It's cloudy in autumn.",
        ],
        "meat": [
            "Would you likesome meat?",
            "Meat, meat, meat.",
            "Would you like some meat?",
        ],
    })
    rows, missing, query = _lookup_source_sentences(
        service, [_word("cloudy"), _word("meat")], 2,
    )
    assert missing == []
    assert len(rows) == 2
    assert rows[0]["word"] == "cloudy"
    assert rows[0]["display_label"] == "I don't like cloudy days."
    assert rows[1]["display_label"] == "Would you like some meat?"
    assert all(row["sentence_origin"] == "source_pdf" for row in rows)
    assert all(row["graph"] == GRAPH for row in rows)
    assert query.startswith("PREFIX ex:")
    assert len(service.queries) == 2


def test_target_word_in_unnrelated_proper_name_is_not_a_lexical_example():
    from src.question_answering.source_sentence_quality_v3 import sentence_term_usage_score
    assert sentence_term_usage_score(
        "They went to Dong Xuan Market last December.", "dong") is None
    assert sentence_term_usage_score(
        "I live at 16 Cartoon Street.", "cartoon") is None
    assert sentence_term_usage_score(
        "It's sixty thousand dong.", "dong") is not None
    assert sentence_term_usage_score(
        "It's seventy thousand dong.", "dong") is not None
    assert sentence_term_usage_score(
        "She is Chinese.", "chinese") is not None
    assert sentence_term_usage_score(
        "It's cloudy in autumn.", "cloudy") is not None


def test_ambiguous_slash_only_word_is_explicitly_missing(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3._source_example_translations",
        lambda: {},
    )
    service = SampleService({
        "chinese": ["He's Australian / Chinese."],
        "sister": ["Er, er, sister.", "She's my sister."],
    })
    rows, missing, _ = _lookup_source_sentences(
        service, [_word("chinese"), _word("sister")], 2,
    )
    assert missing == ["chinese"]
    assert len(rows) == 1
    assert rows[0]["display_label"] == "She's my sister."
