"""Regression for compositional NLP: 12 grades x words/grade x examples/word.

Rules test independently: quantitative scopes, additive fields, no hijacking
Unit catalogue, no invented source text, exact RDF readback, incomplete evidence.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.question_answering.multigrade_vocab_bundle_v1 import (
    MultiGradeVocabRequest,
    parse_multigrade_vocab_request,
    _ranked_examples,
    _exact_source_validation,
    _eligible_headword, _word_answer,
)
from src.question_answering.source_glossary_v3 import GlossaryRow


SHORT = "12 lớp mỗi lớp lấy 3 từ vựng, có nghĩa t, phát âm và 2 câu có từ đó"
LONG = (
    "Hãy lấy từ vựng trong bộ sách Tiếng Anh Global Success từ lớp 1 đến lớp 12. "
    "Với **mỗi lớp, chọn 3 từ vựng khác nhau** có trong sách. "
    "Đối với mỗi từ, cung cấp: "
    "1. Từ tiếng Anh và nghĩa tiếng Việt. "
    "2. Phiên âm IPA của từ đó. "
    "3. Hai câu ví dụ tiếng Anh có chứa chính từ đó, kèm bản dịch tiếng Việt của từng câu. "
    "4. Nguồn dữ liệu: Lớp, tập sách (nếu có), Unit, số trang PDF và SourceBlock. "
    "Yêu cầu: Tổng cộng 36 từ vựng và 72 câu ví dụ, chia theo thứ tự lớp 1 đến lớp 12. "
    "Nếu thiếu nghĩa/IPA/câu, ghi rõ chưa được xác thực."
)


@pytest.mark.parametrize("text", [SHORT,LONG])
def test_grade_word_and_sentence_quantities_are_independent(text):
    request=parse_multigrade_vocab_request(text)
    assert request is not None
    assert request.grades == tuple(range(1,13))
    assert request.words_per_grade == 3
    assert request.examples_per_word == 2
    assert request.expected_words == 36
    assert request.expected_sentences == 72
    assert request.include_meaning
    assert request.include_ipa
    assert request.quota_valid


def test_long_prompt_wants_source_and_translations_short_request_does_not():
    long=parse_multigrade_vocab_request(LONG)
    short=parse_multigrade_vocab_request(SHORT)
    assert long.include_source and long.include_vi_example_translation
    assert not short.include_vi_example_translation


@pytest.mark.parametrize("q",[
    "5 lớp, mỗi lớp lấy 4 từ vựng, mỗi từ cho 2 câu ví dụ.",
    "Từ lớp 2 đến lớp 4, mỗi lớp chọn 3 từ vựng, mỗi từ lấy 2 câu.",
    "Lớp 8 đến lớp 10, mỗi lớp lấy 2 từ vựng và 3 câu có từ đó.",
])
def test_generic_multi_requirement_numbers_without_equal_constraint(q):
    request=parse_multigrade_vocab_request(q)
    assert request is not None
    assert request.expected_sentences == (
        len(request.grades)*request.words_per_grade*request.examples_per_word
    )


@pytest.mark.parametrize("q",[
    "Liệt kê các Unit của lớp 12.",
    "Tổng cộng có bao nhiêu Unit trong cả 12 lớp?",
    "Lấy 5 từ vựng lớp 3.",
    "Unit 10 của lớp 12 dạy về nội dung gì?",
    "Trong toàn bộ 12 lớp, có bao nhiêu Unit?",
    "12 lớp có tất cả 170 Unit.",
])
def test_multigrade_route_does_not_steal_unit_catalogue_or_single_grade_qa(q):
    assert parse_multigrade_vocab_request(q) is None


def test_quota_limit_is_explicit_not_a_word_sentence_conflict():
    request=parse_multigrade_vocab_request(
        "12 lớp, mỗi lớp lấy 8 từ vựng và 5 câu có từ đó"
    )
    assert request is not None
    assert request.words_per_grade == 8
    assert request.examples_per_word == 5
    assert request.quota_valid is False
    assert request.expected_words == 96
    assert request.expected_sentences == 480


@pytest.mark.parametrize("q", [
    "Lớp 7 lấy 3 từ vựng kèm nghĩa và IPA, 2 câu cho mỗi từ.",
    "Cho 3 từ vựng lớp 7 với nghĩa, phát âm và 2 câu có từ đó.",
])
def test_same_compositional_plan_can_handle_single_grade(q):
    plan=parse_multigrade_vocab_request(q)
    assert plan is not None
    assert plan.grades == (7,)
    assert plan.words_per_grade == 3
    assert plan.examples_per_word == 2
    assert plan.expected_sentences == 6


def test_grade_scope_not_interpreted_as_word_count():
    req=parse_multigrade_vocab_request("12 lớp mỗi lớp 3 từ vựng, 2 câu cho mỗi từ")
    assert req is not None
    assert req.grades[0]==1 and req.grades[-1]==12
    assert (req.words_per_grade,req.examples_per_word)==(3,2)


def test_source_sentence_selection_exact_term_source_grade_and_verbatim_spans():
    sha="a"*64
    graph="urn:alphamini:kb-v3:source:"+sha
    book=(graph,1,1,sha,(),(
        (7,"d"+sha[:24]+"-p0007-b0001","I have a car.","1"),
        (8,"d"+sha[:24]+"-p0008-b0001","I have a car. My car is red.","1"),
        (9,"d"+sha[:24]+"-p0009-b0001","The cartoon is funny.","2"),
    ))
    result=_ranked_examples("car",[book],5)
    assert len(result)>=2
    assert all(x["grade"]=="1" and x["graph"]==graph for x in result)
    assert all("car" in x["display_label"].lower() for x in result)
    assert all(x["display_label"] in x["label"] for x in result)
    assert all("cartoon" not in x["display_label"].lower() for x in result)
    assert all(x["sentence_origin"]=="source_pdf" for x in result)


def test_no_incorrect_homograph_sense_join_from_dictionary_ipa():
    def row(word):
        return GlossaryRow(
            word=word,ipa_ocr="/a/",meaning_ocr="some meaning",
            unit_text=None,page=5,grade=1,volume=1,
            source_sha256="a"*64,parts=(),pdf="test.pdf")
    assert not _eligible_headword(row("can"))  # noun can / modal can
    assert not _eligible_headword(row("IT"))   # subject IT / pronoun it
    assert _eligible_headword(row("cat"))
    assert _eligible_headword(row("school"))


def test_wordlist_unit_label_requires_a_real_sha_anchored_unit_profile():
    row=GlossaryRow(
        word="school",ipa_ocr="/sku:l/",meaning_ocr="trường học",
        unit_text="U3",page=70,grade=3,volume=1,
        source_sha256="f"*64,
        parts=(("headword","d"+"f"*24+"-p0070-b0001","school"),),
        pdf="synthetic.pdf",
    )
    result=_word_answer(row)
    assert result["unit"]==""
    assert result["unit_basis"]=="unverified"
    assert result["related_units"]==[]


def test_rdf_exact_readback_requires_all_source_cells_and_page_match():
    sha="a"*64
    graph="urn:alphamini:kb-v3:source:"+sha
    block="d"+sha[:24]+"-p0007-b0001"
    row={"graph":graph,"block":block,"page":"7","label":"I have a car."}
    calls=[]
    def query(sparql):
        calls.append(sparql)
        return {"results":{"bindings":[{
            "g":{"value":graph},"bId":{"value":block},
            "pn":{"value":"7"},"txt":{"value":"I have a car."},
        }]}}
    service=SimpleNamespace(
        fuseki=SimpleNamespace(query=query),
        _bindings_to_rows=lambda bindings:[{
            k:v["value"] for k,v in b.items()} for b in bindings])
    good=_exact_source_validation(service,[row])
    assert len(good["matched"])==1 and len(calls)==1
    assert "VALUES (?g ?bId)" in calls[0]
    tampered={**row,"label":"I have a cat."}
    bad=_exact_source_validation(service,[tampered])
    assert not bad["matched"]


@pytest.mark.parametrize("question", [
    "Mỗi lớp lấy 3 từ vựng có nghĩa, phát âm và mỗi từ lấy 2 câu có chứa từ được lấy",
    "Each grade give 3 vocabulary words with meaning and pronunciation, and 2 example sentences for each word",
    "Mỗi grade lấy 3 vocabulary words có nghĩa và IPA, mỗi word lấy 2 sentences containing the word",
])
def test_unqualified_each_grade_has_independent_quotas(question):
    request = parse_multigrade_vocab_request(question)
    assert request is not None
    assert request.grades == tuple(range(1,13))
    assert request.words_per_grade == 3
    assert request.examples_per_word == 2
    assert request.include_meaning and request.include_ipa
    assert request.expected_sentences == 72
