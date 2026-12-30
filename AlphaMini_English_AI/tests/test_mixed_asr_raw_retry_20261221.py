from types import SimpleNamespace
from src.robot.mixed_asr_raw_retry import corroborated, heard_head, question_tail


def transcript(tokens, scores=None, offset=0):
    words=[SimpleNamespace(word=word, start=i*.24+offset,
                           end=(i+1)*.24+offset,
                           probability=(scores or {}).get(word,.87))
           for i,word in enumerate(tokens.split())]
    return [SimpleNamespace(words=words)],tokens


def test_corroborates_a_complete_headword_in_same_spoken_question():
    a=heard_head(*transcript("Tự. Mango. Đọc thế nào ạ?"))
    b=heard_head(*transcript("Từ mango. Độc thế nào ạ?",offset=.03))
    assert a and b and a.term==b.term=="mango"
    assert corroborated(a,b)
    assert not corroborated(a,heard_head(*transcript("Từ mango. Đọc thế nào ạ?",offset=.45)))
    assert not corroborated(a,heard_head(*transcript("Từ melon. Đọc thế nào ạ?")))
    assert not corroborated(a,heard_head(*transcript("Từ mango. Có nghĩa là gì?")))


def test_weak_word_is_only_a_trigger_not_corroboration():
    parts=transcript("Cụm từ train station đọc thế nào ạ?",{"train":.03})
    assert heard_head(*parts) is None
    assert heard_head(*parts,probability_floor=0).term=="train station"


def test_does_not_guess_headword_for_vietnamese_or_missing_slot():
    for t in ("Từ cái cốc có nghĩa là gì?", "Độc thế nào ạ?", "How do you say mango?",
              "Chỉ có nghĩa là gì?", "Em đi chơi.", "mango có nghĩa là gì?"):
        assert heard_head(*transcript(t)) is None
    assert question_tail("Độc thế nào ạ?")==("pronunciation",0)
