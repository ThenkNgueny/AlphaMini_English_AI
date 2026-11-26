"""Source/LLM QA: complete Vietnamese Unit answer without OCR poisoning."""
from __future__ import annotations
import json
from pathlib import Path

from src.question_answering.service import ConversationContext
from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_sentence_drafts_v2 import anchored_sentence_drafts
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_language_validation_v1 import accepted_sentence_translation

ROOT=Path(__file__).resolve().parents[1]
SHA="363b9c046091818d1b37cb20d058f6c68d963b0b5332182df8820f72c19f841d"


def _profile():
    return json.loads((ROOT/"data/working/unit_profiles_v1"/SHA/"unit-03.json").read_text("utf8"))


def test_full_unit_answer_has_all_source_backed_vietnamese_glosses_and_examples():
    # Fresh service rebuilds the primary-grade semantic context from live RDF,
    # instead of relying on an old cached text/wordlist.
    svc=create_web_qa(ConversationContext()).service
    svc.analysis_mode="kb_only"
    svc.unit_language_enabled=False
    result=svc.ask("Unit 3 lớp 4 tập 1 học gì?")
    assert result.error is None
    assert len(result.graphs)==1 and result.graphs[0].endswith(SHA)
    answer=result.answer_text
    for text in ("môn Âm nhạc","việc nhà","thứ Bảy","hôm nay",
                 "trường học","bóng đá","thứ trong tuần"):
        assert text in answer
    assert "**lam**" not in answer
    assert "Igo to school" not in answer
    assert "thứ Sáu" not in answer
    assert answer.count("Dịch:") == 3
    assert "Dịch tham khảo" not in answer
    assert "Tôi nghe âm nhạc vào các ngày thứ Bảy." in answer
    assert "Vào các ngày thứ Bảy, tôi chơi bóng đá." in answer
    assert "Tôi làm việc nhà vào các ngày thứ Bảy." in answer
    assert "Nội dung giao tiếp" in answer
    assert "PDF 24–29" in answer


def test_only_preexisting_unit_words_can_receive_same_book_wordlist_glosses():
    profile=_profile()
    selected=unit_vocabulary_candidates(profile,maximum=12)
    found=book_wordlist_meanings(profile,selected)
    assert set(found)=={"music","saturdays","housework","today"}
    assert found["music"]["meaning_vi"]=="môn Âm nhạc"
    assert found["housework"]["meaning_vi"]=="việc nhà"
    assert found["saturdays"]["meaning_vi"]=="thứ Bảy"
    assert found["saturdays"]["is_plural_form"]
    assert found["today"]["wordlist_page"]==82
    assert all(row["wordlist_source_sha256"]==SHA for row in found.values())
    assert all(row["status"]=="model_visual_pdf_wordlist_not_gold" for row in found.values())


def test_malicious_or_wrong_graph_cannot_grab_other_books_wordlist():
    profile=_profile()
    words=unit_vocabulary_candidates(profile,maximum=12)
    assert book_wordlist_meanings({**profile,"source_graph":"urn:alphamini:kb-v3:source:"+"f"*64},words)=={}
    tampered=[{**x,"source":{**(x.get("source") or {}),"page":2000}} for x in words]
    assert book_wordlist_meanings(profile,tampered)=={}
    fake=[{"word":"unknownheadwordxyz","source":{"graph":profile["source_graph"],"page":28,"block":"d123"}}]
    assert book_wordlist_meanings(profile,fake)=={}


def test_machine_sentence_drafts_require_exact_pdf_sha_block_and_unit_pages():
    profile=_profile()
    examples=["I listen to music on Saturdays.",
              "On Saturdays, I play football.",
              "I do housework on Saturdays."]
    got=anchored_sentence_drafts(profile,examples)
    assert len(got)==3
    assert all("thứ Bảy" in v for v in got.values())
    assert anchored_sentence_drafts({**profile,"source_graph":"urn:alphamini:kb-v3:source:"+"0"*64},examples)=={}
    bad={**profile,"pdf_pages":{"start":50,"exclusive_end":55}}
    assert anchored_sentence_drafts(bad,examples)=={}
    missing={**profile,"language_examples":[]}
    assert anchored_sentence_drafts(missing,examples)=={}


def test_weekday_lexicon_rejects_wrong_ollama_translation():
    profile=_profile()
    words=unit_vocabulary_candidates(profile,maximum=12)
    lex=book_wordlist_meanings(profile,words)
    en="I listen to music on Saturdays."
    assert accepted_sentence_translation(en,"Tôi nghe nhạc vào thứ Sáu.",book_lexicon=lex) is None
    assert accepted_sentence_translation(en,"Em nghe nhạc vào các ngày thứ Bảy.",book_lexicon=lex)
    # If we cannot source a weekday from this book, no extra unsupported
    # requirement is imposed on unrelated sentences.
    assert accepted_sentence_translation("I play football.", "Em chơi bóng đá.",book_lexicon=lex)


def test_bilingual_renderer_without_model_toggle_remains_deterministic():
    profile=_profile()
    before,_=render_unit_profile_compact(profile,use_model=False)
    after,_=render_unit_profile_compact(profile,use_model=False)
    assert before==after
    assert "**lam**" not in before
    assert "Igo to school" not in before
    assert "Dịch tham khảo" not in before
    assert before.count("Dịch:") == 3
