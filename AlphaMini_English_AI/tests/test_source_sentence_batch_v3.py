"""Sentence batch routing + source provenance, no hardcoded headword answers."""
from __future__ import annotations

from types import SimpleNamespace
import pytest

from src.question_answering.source_sentence_batch_v3 import (
    parse_sentence_request, answer_sentence_request,
)
from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.entity_linker import link_entities

GRAPH="urn:alphamini:kb-v3:source:"+"a"*64
WORDS=("afternoon","cartoon","teapot","six","many","farm","birthday","bed","ten","rainbow")


def context(words=WORDS):
    return ConversationContext(
        lexical_count=len(words),
        lexical_batch=[{"word":w,"graph":GRAPH,
                        "block":f"daaaaaaaa-p0045-b{i:04d}",
                        "grade":"5","volume":"1","page":"45",
                        "source_type":"verified_glossary_row"}
                       for i,w in enumerate(words,1)])


@pytest.mark.parametrize("question,mode",[
    ("Đặt 10 câu tiếng anh","corpus"),
    ("10 từ vựng và lấy 10 câu có các từ đó","combined"),
    ("Lấy 10 từ vựng kèm 10 câu có các từ đó","combined"),
    ("lấy 10 câu có 10 từ vựng này đâu","previous"),
    ("Lấy 5 câu chứa các từ đó","previous"),
    ("Give 5 English sentences with these words","previous"),
])
def test_semantic_sentence_output_precedes_word_sampling(question,mode):
    ctx=context() if mode=="previous" else ConversationContext()
    req=parse_sentence_request(question,ctx)
    assert req is not None and req.mode==mode


def test_sentence_request_never_steals_single_word_or_unit_qa():
    ctx=context()
    assert parse_sentence_request("Lấy 10 từ vựng",ctx) is None
    assert parse_sentence_request("Lấy 5 câu sử dụng từ school",ctx) is None
    assert parse_sentence_request("10 câu hỏi Unit 5",ctx) is None


def test_no_batch_does_not_sample_random_vocabulary():
    req=parse_sentence_request("lấy 10 câu có các từ đó",ConversationContext())
    assert req.mode=="missing"


class FakeService:
    def __init__(self,ctx,missing=()):
        self.context=ctx
        self.fuseki=self
        self.queries=[]
        self.missing=set(missing)
    def _graph_index(self):
        return SimpleNamespace(
            dataset_graphs=[GRAPH],
            dataset_books={GRAPH:[SimpleNamespace(grade=5,volume=1)]})
    def query(self,sparql):
        self.queries.append(sparql)
        word=next((w for w in WORDS if f'"{w}"' in sparql),None)
        if word is None:
            results=[{"g":GRAPH,"blockId":f"daaaaaaaa-p0045-b{i:04d}",
                      "pageNum":"45","label":f"I like {w}."}
                     for i,w in enumerate(WORDS,1)]
        elif word in self.missing:
            results=[]
        else:
            results=[{"g":GRAPH,"blockId":"daaaaaaaa-p0045-b0099",
                      "pageNum":"45","label":f"I like {word}."}]
        return {"results":{"bindings":results}}
    @staticmethod
    def _bindings_to_rows(rows):
        return rows


def test_one_source_block_with_two_sentences_is_not_one_example():
    from src.question_answering.source_sentence_batch_v3 import _sentence_row
    import re
    found={"g":GRAPH,"blockId":"daaaaaaaa-p0045-b0099","pageNum":"45",
           "label":"I like milk. I like cake."}
    seen=set()
    assert _sentence_row(found,SimpleNamespace(grade=5,volume=1),"milk",
                         re.compile(r"(?<![A-Za-z])milk(?![A-Za-z])",re.I),
                         seen,{}) is None
    assert seen==set()


def test_exact_previous_words_are_preserved_and_source_verified(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3._source_example_translations",
        lambda: {})
    ctx=context()
    service=FakeService(ctx)
    request=parse_sentence_request("Lấy 10 câu có 10 từ vựng này đâu",ctx)
    result=answer_sentence_request(service,"Lấy 10 câu có 10 từ vựng này đâu",request)
    assert result.error is None
    assert result.intent.intent=="GET_ENGLISH_SENTENCES"
    assert [r["word"] for r in result.rows]==list(WORDS)
    assert all(r["sentence_origin"]=="source_pdf" for r in result.rows)
    assert all(r["graph"]==GRAPH for r in result.rows)
    assert [r["word"] for r in ctx.lexical_batch]==list(WORDS)
    assert len(service.queries)==10
    assert all("SELECT" in q.upper() and "INSERT" not in q.upper() for q in service.queries)


def test_missing_source_sentence_does_not_fabricate_or_rotate_batch(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3._source_example_translations",
        lambda: {})
    ctx=context(("afternoon","rainbow"))
    service=FakeService(ctx,missing=("rainbow",))
    req=parse_sentence_request("Lấy 2 câu chứa các từ đó",ctx)
    result=answer_sentence_request(service,"Lấy 2 câu chứa các từ đó",req)
    assert result.error=="source_sentences_partial"
    assert len(result.rows)==1
    assert "rainbow" in result.answer_text
    assert [r["word"] for r in ctx.lexical_batch]==["afternoon","rainbow"]


def test_independent_corpus_sentences_are_sourced_not_model_generated(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3._source_example_translations",
        lambda: {})
    service=FakeService(ConversationContext())
    req=parse_sentence_request("Đặt 10 câu tiếng Anh",service.context)
    result=answer_sentence_request(service,"Đặt 10 câu tiếng Anh",req)
    assert result.error is None and len(result.rows)==10
    assert all(r["sentence_origin"]=="source_pdf" for r in result.rows)
    assert "không phải câu mới" in result.answer_text
    assert service.context.lexical_batch==[]


def test_combined_can_replace_unsourced_new_words_but_never_old_referents(monkeypatch):
    from src.question_answering import source_sentence_batch_v3 as module
    ctx = ConversationContext()
    service = FakeService(ctx)
    initial = list(context().lexical_batch)
    replacement = list(context((
        "apple", "book", "chair", "door", "elephant", "flower", "garden",
        "house", "island", "jacket",
    )).lexical_batch)
    calls = []

    def sample(svc, question, req):
        calls.append(req.mode)
        chosen = initial if req.mode == "sample" else replacement
        ctx.lexical_batch = list(chosen)
        ctx.lexical_seen = list({*ctx.lexical_seen, *(row["word"] for row in chosen)})
        ctx.lexical_count = 10
        return QAResult(question=question, intent=IntentDecision("GET_VOCAB",.95),
            entities=link_entities(question), planned=None, sparql_query=None,
            rows=list(chosen), answer_text="10 từ vựng nguồn:", context=ctx)

    def sourced(svc, words, count):
        result = []
        for idx, row in enumerate(words):
            # Initial 5 words have source sentences; all the extra words do.
            if words[0]["word"] == initial[0]["word"] and idx >= 5:
                continue
            result.append({
                "word": row["word"], "display_label": f"I like {row['word']}.",
                "grade":"5", "volume":"1", "page":"45", "graph":GRAPH,
                "block":f"daaaaaaaa-p0045-b{idx+100:04d}",
                "kind":"usage_example", "label":f"I like {row['word']}.",
                "translation_vi":"", "sentence_origin":"source_pdf",
            })
        return result, [], "SELECT ?g WHERE {}"

    monkeypatch.setattr(module,"answer_vocabulary_sequence",sample)
    monkeypatch.setattr(module,"_lookup_source_sentences",sourced)
    q="10 từ vựng và lấy 10 câu có các từ đó"
    result=answer_sentence_request(service,q,parse_sentence_request(q,ctx))
    assert result.error is None
    assert result.intent.intent=="GET_VOCAB_AND_SENTENCES"
    assert len(result.rows)==20
    selected=[row["word"] for row in result.rows[:10]]
    assert selected == [row["word"] for row in result.rows[10:]]
    assert selected == [row["word"] for row in ctx.lexical_batch]
    assert calls == ["sample","next"]


def test_combined_has_words_and_sentences_in_the_same_answer(monkeypatch):
    from src.question_answering import source_sentence_batch_v3 as module
    monkeypatch.setattr(module, "_source_example_translations",lambda: {})
    ctx=ConversationContext()
    service=FakeService(ctx)
    def sourced_words(svc, question, request):
        assert request.mode=="sample"
        batch=context().lexical_batch
        ctx.lexical_batch=batch
        ctx.lexical_count=10
        return QAResult(
            question=question,
            intent=IntentDecision("GET_VOCAB",.95),
            entities=link_entities(question),planned=None,sparql_query=None,
            rows=batch,answer_text="10 từ vựng có nguồn:",context=ctx)
    monkeypatch.setattr(module,"answer_vocabulary_sequence",sourced_words)
    req=parse_sentence_request("10 từ vựng và lấy 10 câu có các từ đó",ctx)
    result=answer_sentence_request(service,"10 từ vựng và lấy 10 câu có các từ đó",req)
    assert result.error is None
    assert result.intent.intent=="GET_VOCAB_AND_SENTENCES"
    assert len(result.rows)==20
    assert "10 từ vựng" in result.answer_text
    assert "10/10 câu tiếng Anh" in result.answer_text
    assert len(ctx.lexical_batch)==10
