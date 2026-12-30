from src.question_answering.learner_composed_qa_v1 import parse


def test_explicit_authored_sentence_for_each_verified_headword():
    for question in (
        "What is the meaning of live and the IPA of road? Make one English sentence for each. Do not translate the examples.",
        "Give the meaning of book and IPA of school. Write a sentence for each word.",
        "Nghĩa của book và IPA của school. Đặt một câu tiếng Anh cho mỗi từ.",
    ):
        req=parse(question,grade=4)
        assert req and req.generated_examples and len(req.words)==2
        assert req.facets[0][1:] == (True,False) and req.facets[1][1:]==(False,True)


def test_no_generation_for_negated_or_requested_source_sentences():
    for question in (
        "Give the meaning of book and IPA of school. Do not make one English sentence for each.",
        "Give the meaning of book and IPA of school. Find one source sentence for each.",
    ):
        req=parse(question,grade=4)
        assert req and not req.generated_examples
