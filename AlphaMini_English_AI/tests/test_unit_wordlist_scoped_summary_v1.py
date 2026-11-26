"""Unit-level vocabulary, IPA, source sentences and Qwen safety regressions."""
import json
from pathlib import Path

import pytest

from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms
from src.question_answering.unit_understanding_v1 import (
    _unit_example_sentences, render_unit_profile_compact,
)
from src.question_answering.unit_language_validation_v1 import (
    accepted_word_meaning, accepted_sentence_translation, checked_unit_translations,
)
from src.question_answering.unit_ollama_language_v1 import _decode_suggestions

_SHA = "eaaaf74bc013a0c46be4b1705b4a5c10da98447e68b639a32e1934ed12e762d3"
_PROFILE = Path("data/working/unit_profiles_v1") / _SHA / "unit-11.json"


def _profile():
    return json.loads(_PROFILE.read_text(encoding="utf8"))


def test_grade6_unit11_uses_both_wordlist_columns_not_other_units():
    words = unit_wordlist_terms(_profile(), maximum=30)
    terms = {w["word"] for w in words}
    assert {"reduce", "reuse", "recycle", "reusable", "rubbish",
            "go green", "pick up", "environment"}.issubset(terms)
    assert not {"robot", "helicopter", "dishwasher", "cong nghe cao"} & terms
    for item in words:
        assert item["source"]["graph"] == "urn:alphamini:kb-v3:source:" + _SHA
        assert item["wordlist_page"] == 73
    checked = {item["word"]: item for item in words}
    assert checked["recycle"]["meaning_vi"] == "tái chế"
    assert checked["reduce"]["ipa"] == "/rɪˈdjuːs/"
    assert "djuxs" not in checked["reduce"]["ipa"]


def test_grade_and_unit_are_not_interchangeable():
    profile = _profile()
    profile["unit"] = 12
    terms = {x["word"] for x in unit_wordlist_terms(profile, maximum=50)}
    assert "reduce" not in terms and "recycle" not in terms
    profile["source_graph"] = "urn:alphamini:kb-v3:source:" + "a" * 64
    assert unit_wordlist_terms(profile) == []


def test_source_sentences_are_real_and_come_from_same_unit():
    p = _profile()
    sentences = _unit_example_sentences(p, maximum=3, vocabulary=["rubbish", "pick up", "reduce"])
    assert len(sentences) == 3
    assert "Do you pick up rubbish?" in sentences
    assert not any("dowith" in s or "theirold" in s for s in sentences)
    assert all(s in {x["text"] for x in p["language_examples"]} for s in sentences)


def test_source_image_ipa_and_only_one_footer():
    p = _profile()
    answer, rows = render_unit_profile_compact(p)
    assert "**Trọng tâm bài học:**" in answer
    assert "**Mẫu câu trong Unit:**" in answer
    assert "Do you pick up rubbish?" in answer
    assert "**Từ vựng trong Unit:**" in answer
    assert "**reuse**" in answer
    assert "/ˌriːˈjuːz/" in answer
    assert "forshopping" not in answer
    assert "djuxs" not in answer
    assert answer.count("Nguồn: trang PDF") == 1
    assert "SourceBlock:" not in answer
    assert rows and all(r.get("graph") and r.get("block") for r in rows)


def test_ollama_wrong_translation_is_not_published():
    assert accepted_word_meaning("tuoi nuoc", "lốp") is None
    assert accepted_word_meaning("trao doi", "thay đổi") is None
    assert accepted_word_meaning("tai che", "tái chế") == "tái chế"
    assert accepted_sentence_translation("Do you pick up rubbish?", "Bạn có mua rác không?") is None
    assert accepted_sentence_translation("Is it better to use paper bags?", "Túi bọc rác tốt hơn?") is None
    assert accepted_sentence_translation(
        "If you give them too much food, they will die.",
        "Nếu bạn cho chúng đủ thức ăn, chúng sẽ chết.",
    ) is None
    bad = _decode_suggestions(
        {"words": [{"word": "recycle", "ipa": "/ri:sai/", "meaning_vi": "lốp"},
                   {"word": "totally-unrelated", "meaning_vi": "lốp"}],
         "sentences": [{"en": "A generated fake sentence.", "vi": "Một câu do mô hình tạo."}]},
        ["recycle"], ["Do you pick up rubbish?"],
    )
    assert "totally-unrelated" not in bad["words"]
    assert bad["sentences"] == {}


def test_checked_translation_must_match_same_sha_block_and_verbatim_english(tmp_path):
    profile = _profile()
    legit = checked_unit_translations(profile)
    assert legit["Do you pick up rubbish?"] == "Bạn có nhặt rác không?"
    wrong = json.loads(Path("data/reviewed/unit_example_translation_checks_v1.json").read_text(encoding="utf8"))
    wrong["items"][0]["source_sha256"] = "a" * 64
    p = tmp_path / "translations.json"
    p.write_text(json.dumps(wrong), encoding="utf8")
    output = checked_unit_translations(profile, path=p)
    assert wrong["items"][0]["raw_english"] not in output
