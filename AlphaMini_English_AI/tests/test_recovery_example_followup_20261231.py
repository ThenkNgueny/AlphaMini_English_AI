from types import SimpleNamespace
import pytest
from src.web import recovery_qa as q

def body(question,**kwargs):
    values=dict(question=question, dataset=None,graph=None,grade_scope=None,unit_scope=None,
        tutor_only=False,kb_enabled=True,rag_enabled=False,ollama_enabled=True,use_qwen3=True)
    values.update(kwargs)
    return SimpleNamespace(**values)

def lexical(word="happy",**meta):
    return {"role":"assistant","content":f"**{word}**\n\nNghĩa tham khảo: hạnh phúc",
        "meta":{"dataset":q.PRODUCTION_DATASET,"graph":None,"grade_scope":None,"unit_scope":None,
                "route":"rdf_recovery_hybrid","error":None,"entities":{"word":word},**meta}}

def user(content):return {"role":"user","content":content}

@pytest.mark.parametrize("question",[
    "hãy đặt câu với với từ đó",
    "hãy đặt câu với từ đó",
    "Đặt 3 câu với từ này nhé!",
    "cho mình ví dụ với cụm từ vừa hỏi",
    "dùng từ đó để đặt câu",
    "viết câu sử dụng từ vừa tra",
    "đặt câu",
    "cho mình 2 ví dụ đi",
    "write an example sentence using that word",
    "give me an example",
])
def test_reference_variants(question):
    assert q.parse_example_request(question)==(True,None)

@pytest.mark.parametrize("question,word",[
    ("đặt câu với happy","happy"),
    ("Hãy đặt 4 câu với từ HAPPY nhé","happy"),
    ("cho ví dụ với cụm từ \"making models\"","making models"),
    ("make a sentence with happy","happy"),
    ("write two examples using 'take care'","take care"),
])
def test_explicit_expression(question,word):
    assert q.parse_example_request(question)==(True,word)

@pytest.mark.parametrize("question",[
    "Tìm câu có từ happy trong sách",
    "cho ví dụ nguyên văn sách giáo khoa",
    "hãy đặt câu với từ đó trong sách",
    "find a sentence with happy in the book",
    "cho 3 câu tiếng Anh về food",
    "happy nghĩa là gì",
])
def test_non_example_requests_do_not_hijack(question):
    assert not q.example_request(question)

def test_previous_legacy_failed_retry_and_scope():
    b=body("hãy đặt câu với với từ đó")
    earlier=[user("happy nghĩa là gì"),lexical(),
        user("hãy đặt câu với với từ đó"),
        lexical("",route="rdf_recovery_hybrid",error="no_recovery_evidence",entities={})]
    assert q.previous_target(b,earlier)=="happy"
    assert q.previous_target(body(b.question,grade_scope=4),earlier) is None

def test_never_skip_unrelated_or_explicit_failure():
    b=body("đặt câu với từ đó")
    bad=lexical("",error="no_recovery_evidence",entities={})
    assert q.previous_target(b,[lexical(),user("hỏi bài tập"),bad]) is None
    assert q.previous_target(b,[lexical(),user("đặt câu với sad"),bad]) is None
    assert q.previous_target(b,[lexical(),user("đặt câu với từ đó"),{**bad,"meta":{**bad["meta"],"grade_scope":5}}]) is None

@pytest.fixture
def mock_recovery(monkeypatch):
    info=SimpleNamespace(name=q.PRODUCTION_DATASET)
    monkeypatch.setattr(q,"resolve_selection",lambda dataset,graph:(info,graph))
    monkeypatch.setattr(q,"available",lambda info,graph:[{"grade":4,"volume":1,"graph":"urn:example"}])
    retrieved=[]
    def lookup(client,question,books,target):
        retrieved.append(target)
        return [{"source_graph":"urn:example","page":20,"grade":4,"volume":1,"text":target}], "query"
    monkeypatch.setattr(q,"lookup",lookup)
    monkeypatch.setattr(q,"FusekiClient",lambda **kwargs:object())
    generated=[]
    def generate(target,question):
        generated.append(target)
        return [{"en":f"I feel {target} today.","vi":"Hôm nay tôi cảm thấy vui."}],"local-test"
    monkeypatch.setattr(q,"generate_example",generate)
    return retrieved,generated

def test_real_screenshot_turn_dispatch(mock_recovery):
    retrieved,generated=mock_recovery
    earlier=[user("happy nghĩa là gì"),lexical(),
        user("hãy đặt câu với với từ đó"),
        lexical("",error="no_recovery_evidence",entities={})]
    output=q.run(body("hãy đặt câu với với từ đó"),earlier)
    assert output["route"]=="rdf_recovery_example" and output["intent"]=="GET_WORD_EXAMPLE"
    assert output["error"] is None and output["entities"]=={"word":"happy"}
    assert "I feel happy today." in output["answer_text"] and "không phải trích dẫn" in output["answer_text"]
    assert output["evidence"]==[] and output["qwen3_used"]
    assert retrieved==generated==["happy"]

def test_explicit_target_overrides_prior_word(mock_recovery):
    retrieved,generated=mock_recovery
    out=q.run(body("đặt câu với sad"),[lexical("happy")])
    assert out["entities"]["word"]=="sad"
    assert retrieved==generated==["sad"]

def test_no_word_clarifies_without_generation(mock_recovery):
    retrieved,generated=mock_recovery
    out=q.run(body("đặt câu với từ đó"),[])
    assert out["route"]=="rdf_recovery_example_clarification"
    assert not retrieved and not generated

def test_disabled_model_stays_disabled(mock_recovery):
    retrieved,generated=mock_recovery
    out=q.run(body("đặt câu với từ đó",ollama_enabled=False),[lexical()])
    assert out["error"]=="llm_disabled" and not out["qwen3_called"] and not generated

def test_brief_followup_resolves_current_context(mock_recovery):
    out=q.run(body("cho mình ví dụ đi"),[lexical()])
    assert out["entities"]["word"]=="happy"
