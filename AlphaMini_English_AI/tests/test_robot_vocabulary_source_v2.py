"""Robot vocabulary: restore SOURCE-pinned Vietnamese accents and read complete lists."""
import hashlib

import pytest

from src.robot.chat_presentation import display_text, speech_projection
from src.robot.vocabulary_presentation import (
    _source_bound_restored_meaning, vocabulary_items, format_vocabulary_display,
)
from src.question_answering.wordlist_vi_diacritics_restorations_v1 import restoration_index


EXAMPLE_WORDS = ("avoid", "safety", "skill", "eco-friendly", "fume")


def visual_core(words=EXAMPLE_WORDS):
    candidates = []
    for word in words:
        matches = [
            (key, entry) for key, entry in restoration_index().items()
            if key[1] == 7 and key[2] == 1 and key[6] == word
        ]
        assert len(matches) == 1
        (sha, grade, volume, unit, page, block, name), entry = matches[0]
        candidates.append({
            "word": name,
            "grade": str(grade), "volume": str(volume), "page": str(page),
            "graph": "urn:alphamini:kb-v3:source:" + sha,
            "block": block, "source_type": "verified_glossary_row",
            "meaning": entry["observed_meaning_vi"],
            "meaning_status": "source_ocr_unchecked",
            "pronunciation": "/pICAe/",
            "pronunciation_status": "source_ocr_unchecked",
        })
    answer = "5 từ vựng:\n" + "\n".join(
        f"{n}. **{item['word']}** — {item['meaning']} — {item['pronunciation']}"
        for n, item in enumerate(candidates, 1)
    )
    return {
        "answer_text": answer,
        "intent": "GET_VOCAB", "error": None,
        "evidence": [{"raw": item, "predicate": "vocabulary"} for item in candidates],
        "rows": candidates,
    }


def test_ocr_diacritics_from_registered_pdf_ledger_only():
    result = visual_core()
    items = vocabulary_items(result)
    assert [item.word for item in items] == list(EXAMPLE_WORDS)
    assert [item.meaning for item in items] == [
        "tránh", "sự an toàn", "kĩ năng",
        "thân thiện với môi trường", "khói",
    ]
    assert all(item.meaning_evidence == "pdf_visual_not_gold" for item in items)


def test_corrupted_ocr_ipa_is_not_published_as_factual_ipa():
    items = vocabulary_items(visual_core())
    assert items[0].ipa == "/əˈvɔɪd/"
    assert items[1].ipa == "/ˈseɪfti/"
    assert items[2].ipa == "/skɪl/"
    assert items[3].ipa is None  # no unique local CMUDict answer, no guessing
    assert items[4].ipa == "/fjum/"
    assert all(item.ipa != "/pICAe/" for item in items)
    assert all(item.ipa_evidence == "dictionary_reference_not_gold"
               for item in items if item.ipa)


def test_student_format_is_ordered_without_broken_translations_and_sources_last():
    result = visual_core()
    display = display_text(result, "Lấy 5 từ vựng lớp 7")
    assert display.startswith("4/5 từ vựng có đủ nghĩa và IPA:\n\n1. **avoid**")
    assert "— tránh" in display and "— khói" in display
    assert "/əˈvɔɪd/" in display
    assert display.index("2. **safety**") > display.index("1. **avoid**")
    assert display.index("Nguồn:\n") > display.index("4. **fume**")
    assert "eco-friendly" not in display
    assert "Không thể đáp ứng đủ 5 từ" in display
    assert display.endswith("Global Success, lớp 7, tập 1, trang PDF 138, 140, 141.")
    assert "chưa duyệt độc lập" in display
    assert "tranh" not in display.split("— tránh", 1)[1].split("2. **safety**", 1)[0]


def test_robot_speaks_all_five_numbered_words_and_grounded_meanings():
    result = visual_core()
    display, spoken, telemetry = speech_projection(result, "Lấy 5 từ vựng lớp 7")
    assert spoken.startswith("avoid. safety.")
    assert spoken.count(". ") == 3
    assert "eco-friendly" not in spoken  # incomplete IPA: not presented as ready-to-learn
    for word, meaning in zip(EXAMPLE_WORDS, [
        "tránh", "sự an toàn", "kĩ năng", "thân thiện với môi trường", "khói",
    ]):
        if word != "eco-friendly":
            assert word in spoken
        assert meaning not in spoken
    for forbidden in ("OCR", "PDF", "Gold", "Nguồn:", "/pICAe/", "/skɪl/"):
        assert forbidden not in spoken
    assert telemetry["method"] == "vi_grounded_vocabulary_list"
    assert telemetry["spoken_sha256"] == hashlib.sha256(spoken.encode()).hexdigest()
    assert telemetry["display_sha256"] == hashlib.sha256(display.encode()).hexdigest()


@pytest.mark.parametrize("field,bad_value", [
    ("meaning", "tranh (AI draft)"),
    ("page", "999"),
    ("block", "dnot-a-real-block"),
    ("graph", "urn:alphamini:kb-v3:source:" + "a" * 64),
    ("grade", "8"),
])
def test_no_accent_restoration_when_evidence_is_mismatched(field,bad_value):
    original = visual_core()
    row = dict(original["rows"][0])
    row[field] = bad_value
    value, provenance = _source_bound_restored_meaning(row)
    assert value is None
    assert provenance == "missing"


def test_list_replay_uses_history_evidence_not_live_rows():
    live = visual_core()
    stored = {
        "intent": live["intent"], "error": live["error"],
        "answer_text": live["answer_text"], "evidence": live["evidence"],
    }
    assert speech_projection(live, "Lấy 5 từ vựng lớp 7") == speech_projection(
        stored, "Lấy 5 từ vựng lớp 7"
    )


def test_mismatched_order_is_not_used_for_source_restoration_or_speech():
    malicious = visual_core()
    malicious["evidence"] = list(reversed(malicious["evidence"]))
    assert vocabulary_items(malicious) == []
    # Original Core content can still be displayed by established fallback,
    # but the source-disconnected meanings are never promoted as verified list speech.
    assert "vi_grounded_vocabulary_list" != speech_projection(malicious)[2]["method"]


def test_no_evidence_never_creates_vocabulary_speech():
    result = visual_core()
    result["evidence"] = []
    assert vocabulary_items(result) == []
    assert speech_projection(result)[1] == ""  # No verified vocabulary: no TTS.


_SCOPED_WORDS = (
    "break time", "chat", "play", "badminton", "basketball", "chess",
    "football", "table tennis", "volleyball", "word puzzles",
)


def scoped_unit_core(words=_SCOPED_WORDS):
    """Source-scoped Unit answer as stored by the real Core /api/chat."""
    graph = "urn:alphamini:kb-v3:source:" + "0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4"
    block = "d0d20233d637d6d93be110392-p0005-b0076"
    evidence = [{
        "predicate": "vocabulary",
        "raw": {
            "word": word, "graph": graph, "grade": "3", "volume": "1",
            "page": "5", "block": block, "kind": "vocabulary",
            "source_type": "exact_unit_learning_block", "source_blocks": [block],
            "meaning": "UNVERIFIED GRAMMAR", "meaning_status": "source_ocr_unchecked",
        },
    } for word in words]
    evidence.append({"predicate": "RAG · Unit 10", "raw": {
        "source_type": "kb_canonical_source_block", "label": "some additional RAG citation",
    }})
    text = "**Từ vựng Unit 10 — 10 từ có nguồn**\n" + "\n".join(
        f"{i}. **{word}**\n   Nguồn: Lớp 3, tập 1, trang PDF 5."
        for i, word in enumerate(words, 1)
    )
    return {"answer_text": text, "intent": "GET_VOCAB", "error": None,
            "evidence": evidence}


def test_source_scoped_unit10_reads_all_words_including_multiword_terms():
    result = scoped_unit_core()
    items = vocabulary_items(result)
    assert [x.word for x in items] == list(_SCOPED_WORDS)
    assert all(x.meaning for x in items)
    assert all(x.ipa for x in items)
    assert all(x.meaning_evidence == "editorial_reference_not_gold"
               for x in items)
    display, spoken, telemetry = speech_projection(result, "lấy từ vựng unit 10 lớp 3")
    assert display.startswith("Từ vựng Unit 10 — 10 từ")
    assert "1. **break time**" in display and "10. **word puzzles**" in display
    assert spoken.startswith("break time. chat.")
    assert spoken.count(". ") == 9
    assert "giờ ra chơi" not in spoken and "giờ ra chơi" in display
    assert spoken.endswith("volleyball. word puzzles.")
    assert "/tʃæt/" in display and "trò chuyện" in display
    assert "GRAMMAR" not in spoken and "trang PDF" not in spoken
    assert telemetry["speech_available"] is True
    assert telemetry["method"] == "vi_grounded_vocabulary_list"
    assert telemetry["spoken_sha256"] == hashlib.sha256(spoken.encode()).hexdigest()


def test_saved_scoped_unit10_replay_uses_its_own_source_evidence():
    from src.robot.chat_presentation import history_projection
    result = scoped_unit_core()
    history = {"session_id": "lesson", "messages": [
        {"id": 100, "role": "user", "content": "lấy từ vựng unit 10 lớp 3"},
        {"id": 101, "role": "assistant", "content": result["answer_text"],
         "meta": {"intent": result["intent"], "evidence": result["evidence"]}},
    ]}
    projected = history_projection(history)
    assert projected["messages"][1]["speech_available"] is True
    assert "1. **break time**" in projected["messages"][1]["content"]
    assert speech_projection(result) == speech_projection({
        "answer_text": result["answer_text"], "intent": result["intent"],
        "evidence": result["evidence"],
    })


@pytest.mark.parametrize("tamper", ["reorder", "missing", "other_kind", "wrong_block",
                                     "wrong_graph", "wrong_word", "extra_vocabulary"])
def test_scoped_vocabulary_bad_evidence_stays_silent(tamper):
    import copy
    result = copy.deepcopy(scoped_unit_core())
    proofs = result["evidence"]
    if tamper == "reorder":
        proofs[:2] = proofs[1::-1]
    elif tamper == "missing":
        proofs.pop(3)
    elif tamper == "other_kind":
        proofs[3]["raw"]["kind"] = "grammar"
    elif tamper == "wrong_block":
        proofs[3]["raw"]["block"] = "dnot-verified"
    elif tamper == "wrong_graph":
        proofs[3]["raw"]["graph"] = "urn:alphamini:kb-v3:source:" + "a"*64
    elif tamper == "wrong_word":
        proofs[3]["raw"]["word"] = "Present Simple"
    else:
        proofs.insert(0, copy.deepcopy(proofs[3]))
    assert vocabulary_items(result) == []
    assert speech_projection(result)[1] == ""

