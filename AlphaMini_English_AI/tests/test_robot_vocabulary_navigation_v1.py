"""Scoped ordinal and neighboring vocabulary items: no similarity fallback."""
import pytest

from src.web.chat_vocab_ordinal_memory import resolve_vocabulary_navigation, vocabulary_navigation


@pytest.mark.parametrize("question,kind,position", [
    ("Từ đầu tiên là gì?", "first", None),
    ("Mục từ cuối cùng?", "last", None),
    ("Từ tiếp theo là gì?", "next", None),
    ("Từ liền trước?", "previous", None),
    ("previous word, please", "previous", None),
    ("Từ thứ 999 là gì?", "position", 999),
    ("Từ số 0 là gì?", "position", 0),
    ("Từ thứ mười hai là gì?", "position", 12),
    ("Từ số 2 và từ số 3 là gì?", "ambiguous", None),
])
def test_vocabulary_navigation_recognizes_distinct_kinds(question, kind, position):
    cmd = vocabulary_navigation(question)
    assert (cmd.kind, cmd.position) == (kind, position)


@pytest.mark.parametrize("question", ["Cho 4 từ vựng", "Unit 11 lớp 4 có tên gì?", "Unit tiếp theo?", "Bài cuối cùng là gì?"])
def test_other_question_patterns_are_not_navigation(question):
    assert vocabulary_navigation(question) is None


def scope_list(words, *, grade=1, unit=2, volume=1, origin=10):
    rows = [
        {"word": word, "graph": "urn:alphamini:kb-v3:source:" + str(grade) * 64,
         "block": f"d01234567890-0000-b{i:03d}", "grade": grade,
         "volume": volume, "page": 74}
        for i, word in enumerate(words, 1)
    ]
    return {"role": "assistant", "id": origin,
            "meta": {"intent": "GET_VOCAB", "evidence": [{"raw": r} for r in rows],
                     "qa_context_v3": {"lexical_batch": rows, "grade": grade,
                                       "volume": volume, "unit": unit}}}


def nav(origin, position, *, grade=1, unit=2, volume=1, id_=13, replay=False):
    return {"role": "assistant", "id": id_, "meta": {
        "intent": "GET_WORD_ENTRY", "evidence": [{"raw":{"grade":grade}}],
        "route": "source_verified_replay" if replay else "source_vocab_ordinal_followup",
        "vocab_ordinal_navigation": {"list_message_id": origin, "position": position},
        "qa_context_v3": {"grade":grade, "volume":volume, "unit":unit},
    }}


@pytest.mark.parametrize("words,scope", [
    (["cake", "car", "cat", "cup"], {"grade":1,"unit":2}),
    (["road", "street", "big", "busy", "live"], {"grade":4,"unit":11,"volume":2}),
])
def test_first_last_and_neighbor_bind_to_latest_list(words, scope):
    listing = scope_list(words, **scope)
    first = resolve_vocabulary_navigation("Từ đầu tiên là gì?",[listing])
    last = resolve_vocabulary_navigation("Từ cuối cùng là gì?",[listing])
    assert first.row["word"] == words[0] and first.unit == scope["unit"]
    assert last.row["word"] == words[-1] and last.list_message_id == 10
    cursor = nav(10, 2, **scope)
    assert resolve_vocabulary_navigation("Từ tiếp theo?", [listing,cursor]).row["word"] == words[2]
    assert resolve_vocabulary_navigation("Từ trước đó?", [listing,cursor]).row["word"] == words[0]


def test_relative_requires_preceding_valid_position_and_same_list():
    listing = scope_list(["a","b","c"])
    switched = nav(8,2)
    for history in ([listing], [listing,switched]):
        assert "chọn một số thứ tự trước" in resolve_vocabulary_navigation("Từ tiếp theo?",history).notice
    unrelated={"role":"assistant","id":14,"meta":{"intent":"GET_WORD_ENTRY","qa_context_v3":{"unit":2}}}
    assert "chọn một số thứ tự trước" in resolve_vocabulary_navigation("Từ tiếp theo?",[listing,nav(10,2),unrelated]).notice


def test_long_run_of_verified_neighbors_and_replay_keep_list_active():
    listing = scope_list(["a","b","c","d","e","f"])
    history=[listing,*[nav(10,i,id_=10+2*i) for i in range(1,5)],nav(10,4,id_=22,replay=True)]
    result=resolve_vocabulary_navigation("next word",history)
    assert result.row["word"]=="e"
    assert result.list_message_id==10


@pytest.mark.parametrize("question", ["Từ số 10?", "Từ thứ 0 là gì?", "Từ tiếp theo?", "Từ trước đó?"])
def test_out_of_bounds_asks_for_valid_rank_without_a_word(question):
    listing=scope_list(["a","b","c"])
    position=1 if "trước" in question else 3
    result=resolve_vocabulary_navigation(question,[listing,nav(10,position)])
    assert result.row is None and "3 mục" in result.notice and "1 đến 3" in result.notice


def test_empty_recent_stale_and_overridden_lists_clarify():
    listing=scope_list(["a","b","c"])
    assert resolve_vocabulary_navigation("Từ thứ 2?",[]).notice
    stale={"role":"assistant","meta":{"intent":"OTHER","qa_context_v3":{"grade":1,"unit":2}}}
    assert resolve_vocabulary_navigation("Từ thứ 2?",[listing,stale,stale,stale]).row is None
    failed={"role":"assistant","meta":{"intent":"GET_VOCAB","error":"no_verified_source"}}
    assert resolve_vocabulary_navigation("Từ thứ 2?",[listing,failed]).row is None
    swapped=scope_list(["dog","duck","door"],grade=3,unit=4,origin=18)
    assert resolve_vocabulary_navigation("Từ thứ 2?", [listing,swapped]).row["word"]=="duck"
    assert resolve_vocabulary_navigation("Từ thứ 2 Unit 2 lớp 1?",[listing,swapped]).row is None


def test_own_bound_clarifications_do_not_make_a_recent_list_stale():
    listing=scope_list(["a","b","c"])
    clarification={"role":"assistant","meta":{"intent":"CLARIFICATION_NEEDED",
                  "route":"vocab_ordinal_clarification","qa_context_v3":{"grade":1,"unit":2}}}
    history=[listing,nav(10,1),clarification,clarification,clarification]
    assert resolve_vocabulary_navigation("Từ thứ 2 là gì?",history).row["word"]=="b"
