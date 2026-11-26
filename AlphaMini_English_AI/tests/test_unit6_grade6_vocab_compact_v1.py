"""Regression for the photographed missing Grade 6 / volume 1 / Unit 6 IPA."""
import json
from pathlib import Path

from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms

_SHA = "bb317b4d66d05bb1a25fd291daa617ee60434a5b67100267e1e3919b7cfdaa92"
_EXPECTED = {
    "behave": ("đối xử, cư xử", "/bɪˈheɪv/"),
    "firework": ("pháo hoa", "/ˈfaɪəwɜːk/"),
    "strike": ("đánh, điểm", "/straɪk/"),
    "throw": ("ném, vứt", "/θrəʊ/"),
}


def _profile():
    p = Path("data/working/unit_profiles_v1") / _SHA / "unit-06.json"
    return json.loads(p.read_text(encoding="utf8"))


def test_grade6_unit6_has_exact_wordlist_facets():
    terms = {r["word"]: r for r in unit_wordlist_terms(_profile(), maximum=20)}
    for word, (meaning, ipa) in _EXPECTED.items():
        assert word in terms
        assert terms[word]["meaning_vi"] == meaning
        assert terms[word]["ipa"] == ipa
        assert terms[word]["source_status"] == "pdf_image_checked"
        assert terms[word]["source"]["graph"].endswith(_SHA)
        assert terms[word]["wordlist_page"] == 72


def test_compact_answer_contains_meanings_ipa_without_blank_paragraphs():
    response, evidence = render_unit_profile_compact(_profile())
    for word, (meaning, ipa) in _EXPECTED.items():
        assert f"**{word}** — {meaning} — {ipa}" in response
    assert "\n\n" not in response
    assert "**Từ vựng trong Unit:**\n- **behave**" in response
    assert "Wordlist trang 72" in response
    assert evidence
