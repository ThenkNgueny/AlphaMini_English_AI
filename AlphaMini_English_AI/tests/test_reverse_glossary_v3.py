"""Generic bidirectional lexical mapping: QA routing, source proof and safety.

Tests use multiple headwords/IPA values to prevent per-word hardcoding.
The QA dataset remains read-only; integration against live Fuseki is separate.
"""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.question_answering.intent_classifier import IntentDecision, classify_intent
from src.question_answering.lexical_intent_v3 import (
    parse_reverse_lexical_question, parse_lexical_question,
)
from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.service import QAResult, ConversationContext
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.source_glossary_v3 import GlossaryRow, normalize_headword
from src.question_answering.source_reverse_glossary_v3 import (
    answer_reverse_glossary, normalize_ipa, normalize_vi_meaning,
)
from src.question_answering.entity_linker import link_entities


@pytest.mark.parametrize("question,intent,term,value", [
    ("/red/ là phiên âm của từ nào?", "FIND_WORD_BY_IPA", "/red/", None),
    ("Phiên âm /red/ thuộc từ gì?", "FIND_WORD_BY_IPA", "/red/", None),
    ("Từ nào có phát âm /red/?", "FIND_WORD_BY_IPA", "/red/", None),
    ("Which word has IPA /red/?", "FIND_WORD_BY_IPA", "/red/", None),
    ("/sku:l/ là phiên âm của từ nào?", "FIND_WORD_BY_IPA", "/sku:l/", None),
    ("Which English word is pronounced /bʊk/?", "FIND_WORD_BY_IPA", "/bʊk/", None),
    ("/red/", "FIND_WORD_BY_IPA", "/red/", None),
    ("Từ red phiên âm /red/ đúng không?", "VERIFY_WORD_IPA", "red", "/red/"),
    ("red có phiên âm /red/ không?", "VERIFY_WORD_IPA", "red", "/red/"),
    ("Trường học tiếng Anh là gì?", "FIND_WORD_BY_MEANING", "Trường học", None),
    ("Từ nào nghĩa là trường học?", "FIND_WORD_BY_MEANING", "trường học", None),
    ("Từ nào có nghĩa là màu đỏ?", "FIND_WORD_BY_MEANING", "màu đỏ", None),
    ('"trường học" tiếng Anh là gì?', "FIND_WORD_BY_MEANING", "trường học", None),
])
def test_reverse_lexical_intents_before_generic_forward(question,intent,term,value):
    parsed=parse_reverse_lexical_question(question)
    assert parsed is not None,question
    assert (parsed.intent,parsed.term,parsed.value)==(intent,term,value)
    decision=classify_intent(question)
    assert decision.intent==intent
    analysis=analyze_question(question,previous_lexical_term="apple")
    assert analysis.intent.intent==intent and analysis.route=="source_reverse_glossary"
    assert analysis.lexical==parsed and analysis.issue is None
    assert not analysis.contextual


@pytest.mark.parametrize("question,intent", [
    ("Từ red có nghĩa là gì?","GET_WORD_MEANING"),
    ("Từ red phát âm như thế nào?","GET_WORD_PRONUNCIATION"),
    ("Từ school nghĩa là gì?","GET_WORD_MEANING"),
    ('Lấy 5 câu có từ "school"',"GET_WORD_USAGE"),
    ("Lấy 5 từ vựng lớp 5 tập 1","GET_VOCAB"),
])
def test_forward_word_and_list_questions_not_hijacked(question,intent):
    assert parse_reverse_lexical_question(question) is None
    assert classify_intent(question).intent==intent


def test_ipa_normalization_does_not_merge_different_phonemes():
    assert normalize_ipa("/sku:l/")==normalize_ipa("/skuːl/")
    assert normalize_ipa(" /red/ ")=="red"
    assert normalize_ipa("/rɛd/")!=normalize_ipa("/red/")
    assert normalize_ipa("/bʊk/")!=normalize_ipa("/buk/")


def test_vi_meaning_exact_before_ocr_nearby():
    assert normalize_vi_meaning("  Trường   học ")=="trường học"
    assert normalize_vi_meaning("màu đó")!=normalize_vi_meaning("màu đỏ")
    assert normalize_vi_meaning("màu đó",strip_accents=True)==normalize_vi_meaning("màu đỏ",strip_accents=True)


def _row(word,ipa,meaning,*,grade=3,volume=1,page=79,sha=None):
    sha=sha or ("a"*64)
    prefix=f"d{sha[:20]}-p{page:04d}"
    return GlossaryRow(
        word=word,ipa_ocr=ipa,meaning_ocr=meaning,
        unit_text=None,page=page,grade=grade,volume=volume,
        source_sha256=sha,pdf=f"gs-{grade}-{volume}.pdf",
        parts=(
            ("headword",prefix+"-b0001",word),
            ("pronunciation",prefix+"-b0002",ipa),
            ("meaning",prefix+"-b0003",meaning),
        ),
    )


def _mock_reverse(monkeypatch,rows):
    import src.question_answering.source_reverse_glossary_v3 as rev
    monkeypatch.setattr(rev,"_scoped_rows",lambda service,entities:(
        [r for r in rows if (not entities.grades or r.grade in entities.grades)
         and (not entities.volumes or r.volume in entities.volumes)
         and (not entities.pages or r.page in entities.pages)],
        sorted({r.graph_uri for r in rows}),
    ))
    calls=[]
    def validate(service,candidates):
        calls.append(list(candidates))
        return list(candidates),"SELECT ?g ?blockId WHERE { ... }",{"results":{"bindings":[]}}
    monkeypatch.setattr(rev,"_validated_rows",validate)
    monkeypatch.setattr(rev,"_visually_checked_overrides",lambda row:(
        ("trường học" if row.word=="school" else None),None,
        (row.word=="school")))
    return calls


def _answer(question,monkeypatch,rows):
    from src.question_answering.lexical_intent_v3 import parse_reverse_lexical_question
    query=parse_reverse_lexical_question(question)
    assert query
    calls=_mock_reverse(monkeypatch,rows)
    result=answer_reverse_glossary(
        SimpleNamespace(context=ConversationContext()),question,
        lexical=query,entities=link_entities(question),
        intent=IntentDecision(query.intent,.94),
    )
    return result,calls


def test_reverse_ipa_return_all_source_rows_not_just_one(monkeypatch):
    a=_row("red","/red/","màu đò",grade=1,volume=1,page=75,sha="a"*64)
    b=_row("red","/red/","màu đó",grade=3,volume=1,page=79,sha="b"*64)
    noise=_row("bed","/bed/","giường",grade=3,volume=1,page=79,sha="b"*64)
    result,calls=_answer("/red/ là phiên âm của từ nào?",monkeypatch,[a,b,noise])
    assert result.error is None and result.intent.intent=="FIND_WORD_BY_IPA"
    assert len(calls)==1 and len(calls[0])==2
    assert "lớp 1, tập 1, trang PDF 75" in result.answer_text
    assert "lớp 3, tập 1, trang PDF 79" in result.answer_text
    assert all(item["headword"]=="red" for item in result.rows)
    assert {x["block"] for x in result.rows}=={
        bid for r in (a,b) for _,bid,_ in r.parts
    }
    assert len(result.graphs)==2


def test_reverse_ipa_ambiguous_distinct_words_not_silently_merged(monkeypatch):
    rows=[
        _row("read","/red/","đọc",sha="a"*64),
        _row("red","/red/","màu đỏ",sha="b"*64),
    ]
    result,_=_answer("Which word has IPA /red/?",monkeypatch,rows)
    assert result.error is None
    assert "Nhiều mục từ khớp" in result.answer_text
    assert {x["headword"] for x in result.rows}=={"read","red"}


def test_reverse_meaning_verified_overlay_beats_ocr_and_narrow_scope(monkeypatch):
    school=_row("school","/sku:l/","trưng hc",grade=3,page=79)
    red=_row("red","/red/","màu đò",grade=1,page=75,sha="b"*64)
    result,calls=_answer("Trường học tiếng Anh là gì?",monkeypatch,[school,red])
    assert result.error is None
    assert "school" in result.answer_text and "trường học" in result.answer_text
    assert len(calls[0])==1 and calls[0][0]==school


def test_reverse_meaning_accent_fallback_not_approved(monkeypatch):
    row=_row("red","/red/","màu đò")
    result,_=_answer("Từ nào nghĩa là màu đỏ?",monkeypatch,[row])
    assert result.error=="reverse_meaning_ocr_needs_review"
    assert "Chỉ khớp gần đúng" in result.answer_text
    assert result.rows[0]["match_quality"]=="ocr_nearby"


def test_verification_reports_nonmatch_without_fabricating_source(monkeypatch):
    row=_row("school","/sku:l/","trưng hc")
    result,_=_answer("Từ school phiên âm /red/ đúng không?",monkeypatch,[row])
    assert result.error=="ipa_mapping_not_confirmed"
    assert "Không xác nhận được" in result.answer_text
    assert "/sku:l/" in result.answer_text
    assert result.rows and result.graphs


def test_reverse_result_source_failure_raises_instead_of_false_proof(monkeypatch):
    import src.question_answering.source_reverse_glossary_v3 as rev
    row=_row("red","/red/","màu đò")
    _mock_reverse(monkeypatch,[row])
    monkeypatch.setattr(rev,"_validated_rows",lambda svc,rows:([], "",{}))
    q=parse_reverse_lexical_question("/red/ là phiên âm của từ nào?")
    with pytest.raises(RuntimeError,match="SourceBlock mismatch"):
        answer_reverse_glossary(SimpleNamespace(context=ConversationContext()),
                               "/red/ là phiên âm của từ nào?",
                               lexical=q,entities=link_entities(""),
                               intent=IntentDecision(q.intent,.94))


@pytest.mark.parametrize("lexical_question,headwords,expected",[
    ("/red/ là phiên âm của từ nào?",["red","red"],"red"),
    ("/red/ là phiên âm của từ nào?",["red","read"],None),
    ("Trường học tiếng Anh là gì?",["school"],"school"),
])
def test_reverse_context_only_unique_word_with_verified_source(
    monkeypatch,lexical_question,headwords,expected,
):
    context=ConversationContext(lexical_term="apple")
    service=SourceBackedV3QA(fuseki_client=object(),context=context)
    def fake_result(question,analysis):
        return QAResult(
            question=question,intent=analysis.intent,
            entities=analysis.entities,planned=None,sparql_query="SELECT {}",
            rows=[{"headword":word,"grade":"3","volume":"1"} for word in headwords],
            graphs=["urn:alphamini:kb-v3:source:"+("a"*64)],
            answer_text="SourceBlock proven",error=None,context=context,
        )
    monkeypatch.setattr(service,"_ask_understanding",fake_result)
    service.ask(lexical_question)
    assert context.lexical_term==expected



def test_real_grade5_volume2_wordlist_ipa_cells_are_joined_without_hardcoded_lexemes():
    """Regression against the real PDF-76 OCR cells, not an invented dictionary."""
    import json
    from pathlib import Path

    from src.question_answering.source_glossary_v3 import (
        glossary_rows_for_term, _visually_checked_overrides,
    )
    from src.question_answering.source_reverse_glossary_v3 import _match_score

    dataset_path=Path("data/datasets/ds-1d6dbee9a76bcd48/dataset.json")
    assert dataset_path.is_file()
    dataset=json.loads(dataset_path.read_text(encoding="utf8"))
    rows=glossary_rows_for_term(dataset,None,grade=5,volume=2)
    wordlist={normalize_headword(row.word):row for row in rows if row.page==76}
    assert len(wordlist)>=30,"Real Grade5 Volume2 page76 should contain Wordlist rows"
    expected={
        "rinse":("/rins/","b0004","b0005","b0006"),
        "river":("/'rivə/","b0010","b0011","b0012"),
        "rose":("/rəuz/","b0014","b0015","b0016"),
    }
    for word,(ipa,*ids) in expected.items():
        row=wordlist[word]
        assert row.ipa_ocr==ipa
        assert [block[-5:] for _,block,_ in row.parts]==ids
        query=parse_reverse_lexical_question(f"{ipa} là phiên âm của từ nào?")
        assert query is not None
        assert _match_score(row,query)==2
    row=wordlist["rinse"]
    meaning, pronunciation, image_checked=_visually_checked_overrides(row)
    assert image_checked is True and meaning=="súc (miệng)"
    assert pronunciation is None  # never replace phonemes from a guess
    # OCR "rins" may differ from IPA /rɪns/; do not silently equate.
    assert normalize_ipa("/rins/")!=normalize_ipa("/rɪns/")


def test_reverse_lookup_refreshes_stale_graph_index_once_before_not_found(monkeypatch):
    import src.question_answering.source_reverse_glossary_v3 as reverse

    row=_row("wisteria","/wɪˈstɪəriə/","hoa tử đằng")
    graph=row.graph_uri
    seen=[]
    def stale_then_fresh(service,entities):
        seen.append(True)
        return ([],[]) if len(seen)==1 else ([row],[graph])
    monkeypatch.setattr(reverse,"_scoped_rows",stale_then_fresh)
    monkeypatch.setattr(reverse,"_validated_rows",lambda service,rs:(
        list(rs),"SELECT ?g ?blockId WHERE {}",
        {"results":{"bindings":[]}},
    ))
    monkeypatch.setattr(reverse,"_visually_checked_overrides",lambda r:(None,None,False))
    invalidate=[]
    service=SimpleNamespace(
        context=ConversationContext(), invalidate_index=lambda:invalidate.append(True),
    )
    question="/wɪˈstɪəriə/ là phiên âm của từ nào?"
    query=parse_reverse_lexical_question(question)
    assert query is not None
    result=answer_reverse_glossary(
        service,question,lexical=query,entities=link_entities(question),
        intent=IntentDecision("FIND_WORD_BY_IPA",.95),
    )
    assert result.error is None and result.rows
    assert "wisteria" in result.answer_text
    assert len(seen)==2 and invalidate==[True]


def test_reverse_no_source_still_returns_no_evidence_after_single_refresh(monkeypatch):
    import src.question_answering.source_reverse_glossary_v3 as reverse
    row=_row("river","/ˈrɪvə/","dòng sông")
    graph=row.graph_uri
    scans=[]
    def present_but_different_ipa(service,entities):
        scans.append(True)
        return [row],[graph]
    monkeypatch.setattr(reverse,"_scoped_rows",present_but_different_ipa)
    monkeypatch.setattr(reverse,"_visually_checked_overrides",lambda r:(None,None,False))
    invalidate=[]
    service=SimpleNamespace(context=ConversationContext(),
                            invalidate_index=lambda:invalidate.append(True))
    question="/definitely-absent/ là phiên âm của từ nào?"
    parsed=parse_reverse_lexical_question(question)
    assert parsed is not None
    result=answer_reverse_glossary(
        service,question,lexical=parsed,entities=link_entities(question),
        intent=IntentDecision("FIND_WORD_BY_IPA",.95),
    )
    assert len(scans)==2 and invalidate==[True]
    assert result.error=="reverse_glossary_no_evidence"
    assert not result.rows
    assert "river" not in result.answer_text



@pytest.mark.parametrize("source_ipa,query_ipa,expected", [
    ("/'mætə/", "/'mæt.ər/", True),
    ("/'mætə/", "/ˈmæt.ər/", True),
    ("/'mætə/", "/ˈmæt.ə/", True),
    ("/'kætə/", "/ˈkæt.ər/", True),
    ("/'fɑːðə/", "/ˈfɑːð.ər/", True),
    ("/rins/", "/rɪns/", False),
    ("/red/", "/rɛd/", False),
    ("/'mætə/", "/æt.ə/", False),  # no dropped initial consonant
    ("/'mætə/", "/ˈpæt.ər/", False),  # no phoneme substitution
    ("/'mætə/", "/ˈmæt.ɪr/", False),
])
def test_reverse_ipa_notation_candidate_is_phoneme_conservative(
    source_ipa, query_ipa, expected,
):
    from src.question_answering.source_reverse_glossary_v3 import (
        _ipa_variant_candidate,
    )
    assert _ipa_variant_candidate(source_ipa,query_ipa) is expected


def test_real_matter_wordlist_ocr_ipa_and_source_checked_gloss():
    import json
    from pathlib import Path
    from src.question_answering.source_glossary_v3 import (
        glossary_rows_for_term, _visually_checked_overrides,
    )
    from src.question_answering.source_reverse_glossary_v3 import _match_score

    dataset=json.loads(
        Path("data/datasets/ds-1d6dbee9a76bcd48/dataset.json").read_text(
            encoding="utf8",
        )
    )
    rows=glossary_rows_for_term(dataset,None,grade=5,volume=2)
    matches=[r for r in rows if r.page==76 and normalize_headword(r.word)=="matter"]
    assert len(matches)==1
    row=matches[0]
    assert row.ipa_ocr=="/'mætə/"
    assert row.meaning_ocr=="vn đè"
    assert [x[-5:] for _,x,_ in row.parts]==["b0092","b0093","b0094"]
    corrected,pronunciation,checked=_visually_checked_overrides(row)
    assert checked and corrected=="vấn đề" and pronunciation is None
    for ipa in ("/'mæt.ər/","/ˈmæt.ər/"):
        parsed=parse_reverse_lexical_question(
            f"{ipa} là phát âm của từ vựng nào?"
        )
        assert parsed is not None
        assert _match_score(row,parsed)==1
    exact=parse_reverse_lexical_question(
        "/'mætə/ là phát âm của từ vựng nào?"
    )
    assert _match_score(row,exact)==2
    partial=parse_reverse_lexical_question(
        "/æt.ə/ là phát âm của từ vựng nào?"
    )
    assert _match_score(row,partial)==0


def test_near_ipa_result_reports_real_ocr_and_needs_review(monkeypatch):
    matter=_row("matter (n)","/'mætə/","vn đè",grade=5,volume=2,page=76)
    result,calls=_answer(
        "/ˈmæt.ər/ là phát âm của từ vựng nào?",monkeypatch,[matter],
    )
    assert len(calls)==1 and len(calls[0])==1
    assert result.error=="reverse_ipa_variant_needs_review"
    assert result.intent.intent=="FIND_WORD_BY_IPA"
    assert "Ứng viên gần khớp" in result.answer_text
    assert "/'mætə/" in result.answer_text
    assert "không phải kết quả khớp chính xác" in result.answer_text
    assert len(result.rows)==3
    assert all(row["match_quality"]=="ipa_variant_unverified" for row in result.rows)


def test_reverse_ipa_exact_source_row_outscores_variant(monkeypatch):
    exact=_row("actual","/'mæt.ər/","đối chiếu",sha="a"*64)
    nearby=_row("nearby","/'mætə/","ứng viên",sha="b"*64)
    result,calls=_answer(
        "/'mæt.ər/ là phát âm của từ nào?",monkeypatch,[nearby,exact],
    )
    assert result.error is None
    assert len(calls)==1 and calls[0]==[exact]
    assert all(x["headword"]=="actual" for x in result.rows)


def test_verify_word_with_near_ipa_is_not_approved(monkeypatch):
    row=_row("matter","/'mætə/","vấn đề",grade=5,volume=2)
    result,_=_answer(
        "Từ matter phiên âm /ˈmæt.ər/ đúng không?",monkeypatch,[row],
    )
    assert result.intent.intent=="VERIFY_WORD_IPA"
    assert result.error=="reverse_ipa_variant_needs_review"
    assert "Chưa xác nhận chính xác" in result.answer_text
    assert result.rows and all(
        x["match_quality"]=="ipa_variant_unverified" for x in result.rows
    )


def test_ipavariant_does_not_seed_followup_context(monkeypatch):
    context=ConversationContext(lexical_term="previous")
    service=SourceBackedV3QA(fuseki_client=object(),context=context)
    def mock_answer(question,analysis):
        return QAResult(
            question=question,intent=analysis.intent,entities=analysis.entities,
            planned=None,sparql_query="SELECT {}",graphs=["urn:alphamini:kb-v3:source:"+("a"*64)],
            rows=[{"headword":"matter","grade":"5","volume":"2",
                   "match_quality":"ipa_variant_unverified"}],
            answer_text="Ứng viên matter",error="reverse_ipa_variant_needs_review",
            context=context,
        )
    monkeypatch.setattr(service,"_ask_understanding",mock_answer)
    service.ask("/ˈmæt.ər/ là phiên âm của từ nào?")
    assert context.lexical_term is None


def test_empty_refresh_never_erases_existing_source_graph_scope(monkeypatch):
    import src.question_answering.source_reverse_glossary_v3 as rev
    row=_row("other","/rins/","súc",sha="a"*64)
    scans=[]
    def transient_index(service,entities):
        scans.append(True)
        return ([row],[row.graph_uri]) if len(scans)==1 else ([],[])
    monkeypatch.setattr(rev,"_scoped_rows",transient_index)
    monkeypatch.setattr(rev,"_visually_checked_overrides",
                        lambda row:(None,None,False))
    invalidated=[]
    service=SimpleNamespace(context=ConversationContext(),
                            invalidate_index=lambda:invalidated.append(True))
    q="/æt.ə/ là phiên âm của từ nào?"
    parsed=parse_reverse_lexical_question(q)
    result=answer_reverse_glossary(
        service,q,lexical=parsed,entities=link_entities(q),
        intent=IntentDecision("FIND_WORD_BY_IPA",.94),
    )
    assert len(scans)==2 and len(invalidated)==1
    assert result.error=="reverse_glossary_no_evidence"
    assert result.rows==[]
    assert result.graphs==[row.graph_uri]

@pytest.mark.parametrize("scanned,asked,expected", [
    ("/'medisn/", "/ˈmedisən/", True),
    ("/'medisn/", "/'medisən/", True),
    ("/'kɪtn/", "/'kɪtən/", True),
    ("/'rɪdm/", "/'rɪdəm/", True),
    ("/'medisn/", "/'medɪsɪn/", False),
    ("/rins/", "/rɪns/", False),
    ("/'medisn/", "/'metisən/", False),
    ("/'medisn/", "/'edisən/", False),
    ("/'medisn/", "/'medizən/", False),
    ("/'medisn/", "/'medisin/", False),
])
def test_generic_weak_schwa_ocr_candidate_is_not_phoneme_equivalence(scanned,asked,expected):
    from src.question_answering.source_reverse_glossary_v3 import _ipa_variant_candidate
    assert _ipa_variant_candidate(scanned,asked) is expected


def test_medicine_physical_pdf_wordlist_and_sha_bound_gloss_correction():
    import json
    from pathlib import Path
    from src.question_answering.source_glossary_v3 import (
        glossary_rows_for_term,_visually_checked_overrides,
    )
    from src.question_answering.source_reverse_glossary_v3 import _match_score
    dataset=json.loads(
        Path("data/datasets/ds-1d6dbee9a76bcd48/dataset.json").read_text(encoding="utf8")
    )
    rows=glossary_rows_for_term(dataset,None,grade=5,volume=2)
    matches=[r for r in rows if r.page==76 and normalize_headword(r.word)=="medicine"]
    assert len(matches)==1
    row=matches[0]
    assert row.ipa_ocr=="/'medisn/"
    assert [block[-5:] for _,block,_ in row.parts]==["b0108","b0109","b0110"]
    meaning,ipa,image_checked=_visually_checked_overrides(row)
    assert image_checked and meaning=="thuốc" and ipa is None
    near=parse_reverse_lexical_question("/ˈmedisən/ là phiên âm của từ nào?")
    exact=parse_reverse_lexical_question("/'medisn/ là phiên âm của từ nào?")
    assert _match_score(row,near)==1
    assert _match_score(row,exact)==2


def test_medicine_near_ipa_keeps_original_and_does_not_approve(monkeypatch):
    row=_row("medicine","/'medisn/","thuőc",grade=5,volume=2,page=76)
    result,calls=_answer("/ˈmedisən/ là phát âm của từ nào?",monkeypatch,[row])
    assert len(calls)==1 and calls[0]==[row]
    assert result.error=="reverse_ipa_variant_needs_review"
    assert len(result.rows)==3
    assert all(item["match_quality"]=="ipa_variant_unverified" for item in result.rows)
    assert "/'medisn/" in result.answer_text
    assert "không phải kết quả khớp chính xác" in result.answer_text

