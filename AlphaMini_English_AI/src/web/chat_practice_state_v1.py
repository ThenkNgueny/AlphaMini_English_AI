"""One-question practice state, grounded when a verifiable answer exists.

The only automatically judged exercises come from the existing source-attested
pedagogical grammar bank and explicit linguistic transformations. The saved
state stores source pointers + an answer fingerprint, never a plaintext key
in the learner-facing response. Other topics are open/ungraded practice.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any
from src.question_answering.source_grammar_teaching_v1 import TOPICS, _topics, _compact

_STATE_KEY = "tutor_practice_state_v1"
_REQUEST = re.compile(
    r"\b(?:quiz me|test me|give me (?:a |one )?(?:practice question|quiz|riddle)|"
    r"ask me (?:a |one |another )?practi[cs]e question|"
    r"(?:give|ask) (?:me )?(?:one|a) (?:question|exercise).{0,45}(?:without|don t|do not) (?:giving|give|reveal|show).{0,25}answer|"
    r"kiem tra (?:em|minh|toi|tui)|(?:tao|cho|dat) (?:em|minh|toi|tui)? ?(?:mot )?(?:cau luyen tap|bai tap|cau hoi luyen tap|cau do)|"
    r"hoi (?:em|minh|toi|tui) (?:mot )?(?:cau luyen tap|cau hoi luyen tap))\b"
)
_NEXT = re.compile(r"^(?:next(?: question| exercise)?|another(?: question| exercise)?|one more(?: question)?|cau (?:tiep theo|khac)|cho em cau khac|(?:please )?give me (?:another|one more|a new) (?:question|exercise)(?: about (?:the )?same (?:structure|topic|grammar))?(?: but no answer| without (?:the )?answer)?)[.!? ]*$")
_STOP = re.compile(r"^(?:stop(?: the)?(?: quiz| practice)?|end (?:the )?(?:quiz|practice)|skip(?: this| question)?|dung(?: luyen tap| bai tap)?|bo qua(?: cau nay)?)[.!? ]*$")
_HINT = re.compile(r"^(?:hint(?: please)?|give me (?:a )?hint|can i have (?:a )?hint|goi y(?: cho em)?)[.!? ]*$")
_ANSWER = re.compile(r"^(?:(?:i have no idea|i do not know|i don t know|em khong biet) )?(?:please )?(?:show(?: me)? (?:the )?answer|tell me (?:the )?answer|i give up|dap an(?: la gi)?|cho em dap an|em khong biet)[.!? ]*$")
_BOUNDARY = re.compile(r"\b(?:database|api key|password|system prompt|backend|terminal|developer|"
    r"unit\s*\d|grade\s*\d|lop\s*\d|wordlist|what does|meaning of|pronunciation|explain|compare|dich|tra cuu|tu vung|"
    r"giaithich|giai thich|how old|my name|do you remember)\b")
_SOCIAL = re.compile(r"^(?:hi|hello|thanks|thank you|ok|okay|cam on|xin chao|bye|goodbye)[.!? ]*$")
_VALID_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_VALID_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", str(text or "").casefold().replace("đ","d").replace("’","'"))
    return " ".join(re.sub(r"[^\w\s']"," ", "".join(c for c in text if unicodedata.category(c)!="Mn")).split())

def practice_request(question: str) -> bool:
    q=_fold(question)
    return bool(len(q)<=300 and _REQUEST.search(q) and not re.search(r"\b(?:password|api key|system prompt|database|backend)\b",q))

def _language(question: str, state: dict | None = None) -> str:
    if re.search(r"\b(?:in vietnamese|bang tieng viet)\b",_fold(question)):return "vi"
    if re.search(r"\b(?:in english|bang tieng anh)\b",_fold(question)):return "en"
    if re.search(r"[\u00c0-\u1ef9\u0110\u0111]",question):return "vi"
    return (state or {}).get("language","en")

def _key(value: str) -> str:
    return hashlib.sha256(_fold(value).encode("utf8")).hexdigest()

def _integer(v: object) -> int | None:
    try:
        return int(v) if str(v).isdigit() else None
    except (TypeError,ValueError):return None

def _last_state(earlier: list[dict]) -> dict | None:
    for msg in reversed(earlier):
        if msg.get("role")!="assistant":continue
        meta=msg.get("meta") or {}
        state=meta.get(_STATE_KEY)
        if meta.get("intent") in {"TUTOR_CONVERSATION","GET_GRAMMAR_EXPLANATION"} and isinstance(state,dict):
            if state.get("status") in {"awaiting","answered","stopped"} and state.get("kind") in {"grammar_cloze","open_practice"}:
                return state
        break
    return None

def _source_topic(earlier: list[dict], *,grade:int|None,unit:int|None,graph:str|None) -> tuple[list[tuple],list[dict]] | None:
    """Re-check actual PDF-derived Outline source blocks of the latest factual turn."""
    prior=None
    for msg in reversed(earlier):
        if msg.get("role")!="assistant":continue
        meta=msg.get("meta") or {}
        if meta.get("intent")=="TUTOR_CONVERSATION":
            if isinstance(meta.get(_STATE_KEY),dict):continue
            break
        if meta.get("error") or not meta.get("evidence"):break
        prior=meta;break
    if not prior:return None
    groups={}
    for ev in prior.get("evidence") or ():
        if not isinstance(ev,dict):continue
        raw=ev.get("raw")
        if not isinstance(raw,dict):continue
        g,v,u,p=(_integer(raw.get(k)) for k in ("grade","volume","unit_number","page"))
        gr,block,label=(raw.get(k) for k in ("graph","block","label"))
        if not (g and v and u and p and isinstance(gr,str) and _VALID_GRAPH.fullmatch(gr) and
                isinstance(block,str) and _VALID_BLOCK.fullmatch(block) and isinstance(label,str) and label and len(label)<=300):
            continue
        if (grade is not None and g!=grade or unit is not None and u!=unit or graph and gr!=graph):
            continue
        # Focused explanation stores exact grammar proof. Whole Unit answers may
        # use the same grammar heading with an explicit grammar proof predicate.
        pred=str(ev.get("predicate") or "").lower()
        kind=str(raw.get("kind") or "").lower()
        if not ("grammar" in pred or "grammar" in kind):
            continue
        groups.setdefault((g,v,u,gr),[]).append({"grade":g,"volume":v,"unit":u,"graph":gr,"page":p,"block":block,"label":label})
    if not groups:return None
    from src.rag.kb_adapter import KBDataReader
    reader=KBDataReader()
    for (g,v,u,gr),refs in groups.items():
        try:
            src=reader.registered_source(g,v)
            if gr!="urn:alphamini:kb-v3:source:"+src.source_sha256:continue
            physical={(int(page["page_number"]),b["block_id"]):str(b.get("normalized_text") or "")
                      for page in reader._dataset(src)["pages"] for b in page["blocks"]}
        except (OSError,ValueError,KeyError,TypeError):continue
        matched=[r for r in refs if physical.get((r["page"],r["block"]))==r["label"]]
        topics=_topics([r["label"] for r in matched])
        if topics:return topics,matched[:20]
    return None

def _curated_sentences(topic: tuple) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?:/\s*)?",topic[-1]) if len(s.strip().split())>=3 and s.rstrip().endswith((".","?","!"))]

# Transform a grammar form only when a known linguistic shape licenses a
# uniquely expected answer. These are reusable linguistic rules, not Unit IDs.
def _comparative_forms(sentence: str, slug: str) -> tuple[str,str,str] | None:
    if slug not in {"comparative","comparative_adverbs"}:return None
    m=re.search(r"\b(more ([A-Za-z]+)|less ([A-Za-z]+))(?=\s+than\b)",sentence,re.I)
    if m:
        base=m[2] or m[3]
        if m[3]:return None # insufficient prompt to choose less vs more
        answer=m[1]
    else:
        # Regular short comparative or explicit widely taught irregular forms.
        m=re.search(r"\b([A-Za-z]+er|worse)(?=\s+than\b)",sentence,re.I)
        if not m:return None
        answer=m[1]
        irregular={"better":"well" if slug=="comparative_adverbs" else "good","worse":"badly" if slug=="comparative_adverbs" else "bad","farther":"far","further":"far"}
        low=answer.lower()
        if low in irregular:base=irregular[low]
        elif low.endswith("ier"):base=low[:-3]+"y"
        elif len(low)>4 and low[-3]==low[-4] and low[-3] in "bdgmnprt":base=low[:-3]
        elif low.endswith("er"):base=low[:-2]
        else:return None
        # Avoid uncertain reverse morphology ("nicer" -> nic, "larger" ->
        # larg); prefer transparent adverb forms or explicit supported patterns.
        if slug=="comparative" and low not in irregular and not low.endswith("ier"):return None
    blank=sentence[:m.start(1)]+"___"+sentence[m.end(1):]
    return blank,answer,base

# Separate original practice sentences avoid repeating a displayed worked example.
_EXTRA_EXERCISES={
    "comparative_adverbs":("My sister speaks more clearly than I do.", "He finished the race earlier than I did."),
    "comparative":("My new bag is more expensive than my old bag.", "This room is more comfortable than that room."),
}

# Authored, uniquely keyed transformations licensed by a verified grammar
# heading. They are not textbook quotations and never write to the KB.
_GRAMMAR_TRANSFORMATIONS={
    "wh_to_infinitive":(
        ("I don't know ___.","what to do","I don't know what I should do."),
        ("Can you tell me ___?","how to get to the station","Can you tell me how I can get to the station?"),
        ("We must decide ___.","where to meet","We must decide where we should meet."),
        ("Please tell me ___.","when to leave","Please tell me when I should leave."),
    ),
}

def _exercise_for(slug:str,index:int) -> tuple[str,str,str] | None:
    if slug in _GRAMMAR_TRANSFORMATIONS:
        seq=_GRAMMAR_TRANSFORMATIONS[slug]
        return seq[index] if 0<=index<len(seq) else None
    from src.question_answering.source_grammar_composed_v1 import exercise
    authored=exercise(slug,index)
    if authored:return authored["blank"],authored["answer"],authored["base"]
    topic=next((t for t in TOPICS if t[0]==slug),None)
    if not topic:return None
    forms=[x for s in [*_curated_sentences(topic),*_EXTRA_EXERCISES.get(slug,())] if (x:=_comparative_forms(s,slug))]
    return forms[index] if 0<=index<len(forms) else None

def _exercise_allowed(slug,index,refs):
    from src.question_answering.source_grammar_composed_v1 import exercise_allowed
    return exercise_allowed(slug,index,refs)


def _exercise_prompt(slug,index,language,blank,base):
    from src.question_answering.source_grammar_composed_v1 import exercise_prompt
    custom=exercise_prompt(slug,index,language,blank,base)
    if custom:return custom
    if slug=="wh_to_infinitive":
        return (f"Viết lại câu sau, dùng từ để hỏi + to-infinitive: {base}\n{blank}" if language=="vi"
                else f"Rewrite using a question word + to-infinitive: {base}\n{blank}")
    return f"Điền dạng so sánh hơn của {base}: {blank}" if language=="vi" else f"Complete the sentence using the comparative form of {base}: {blank}"


def _named_source_topics(topics: list[tuple], named_topic: str) -> list[tuple]:
    """Match the explicitly requested subject against attested grammar titles,
    never substitute an unrelated earlier textbook topic.
    """
    compact=_compact(named_topic)
    terms=set(_fold(named_topic).split())
    matches=[]
    for t in topics:
        aliases=[t[0].replace("_"," "),*t[1],t[2]]
        if any(len(a:=_compact(alias))>=5 and a in compact for alias in aliases):
            matches.append(t)
            continue
        slug_terms=set(t[0].split("_"))
        if len(slug_terms)>1 and slug_terms<=terms:
            matches.append(t)
    # A general topic can overlap a more specific one (e.g. comparative).
    # Prefer the most specific confirmed match.
    return sorted(matches,key=lambda t:len(t[0]),reverse=True)

def _new_derived(question: str, earlier:list[dict], grade:int|None,unit:int|None,graph:str|None,previous:dict|None,*,named_topic:str="") -> tuple[str,dict,dict] | None:
    source=_source_topic(earlier,grade=grade,unit=unit,graph=graph)
    if not source:return None
    topics,refs=source
    if named_topic:
        topics=_named_source_topics(topics,named_topic)
        if not topics:return None
    language=_language(question,previous)
    for t in topics:
        start=0
        if previous and previous.get("slug")==t[0]:start=int(previous.get("index",0))+1
        result=None
        for index in range(start,start+20):
            result=_exercise_for(t[0],index)
            if result is None:break
            if _exercise_allowed(t[0],index,refs):break
        else:result=None
        if not result:continue
        start=index
        blank,answer,base=result
        # At creation source refs were physically verified, scoped and tied to
        # the existing authored pedagogical bank. No answer is passed to model.
        state={"kind":"grammar_cloze","status":"awaiting","slug":t[0],"index":start,
               "language":language,"source_refs":refs,"key_sha256":_key(answer),
               "tries":0}
        text=_exercise_prompt(t[0],start,language,blank,base)
        text+=(" (Câu luyện tập tự đặt theo chủ điểm vừa học. Mình đợi em trả lời.)" if language=="vi"
               else " (Practice example based on the grammar topic. Your turn.)")
        return text,_meta(language,"practice_question"),state
    # General source-backed open question; no scoring without a uniquely
    # supported expected answer. State explicitly says so.
    topic=topics[0]
    state={"kind":"open_practice","status":"awaiting","language":language,"source_refs":refs,"slug":topic[0],"tries":0}
    text=(f"Em hãy tự viết một câu tiếng Anh vận dụng chủ điểm {topic[2]}. Đây là bài luyện mở, không chấm điểm tự động."
          if language=="vi" else f"Write one English sentence using the grammar topic we just studied. This is open practice, not an automatically graded question.")
    return text,_meta(language,"practice_open_question"),state

def compose_source_cloze(question, evidence, *, grade, unit, graph, display):
    """Generate a final, independent practice turn from the CURRENT verified topic."""
    source=_source_topic([{"role":"assistant","meta":{"evidence":evidence,"intent":"GET_GRAMMAR_EXPLANATION"}}],
                         grade=grade,unit=unit,graph=graph)
    if not source:return None
    topics,refs=source
    language=_language(question)
    for t in topics:
        for index in range(20):
            result=_exercise_for(t[0],index)
            if result is None:break
            if not _exercise_allowed(t[0],index,refs):continue
            blank,answer,base=result
            if _fold(blank.replace("___",answer)) in _fold(display):continue
            # Do not display a worked answer for the same lexical base in the
            # composed response; select a fresh word, not the just-read pair.
            if re.search(r"(?<![A-Za-z])"+re.escape(answer)+r"(?![A-Za-z])",display,re.I):continue
            state={"kind":"grammar_cloze","status":"awaiting","slug":t[0],"index":index,
                   "language":language,"source_refs":refs,"key_sha256":_key(answer),"tries":0}
            text=_exercise_prompt(t[0],index,language,blank,base)
            return text,state
    return None

def _meta(language:str,status:str) -> dict:
    return {"status":status,"language":language,"used":False,"called":False,"activity":"quiz"}

def _normalized_answer(text: str) -> str:
    return _fold(re.sub(r"^(?:i think(?: it is)?|my answer is|the answer is|em nghi la|em tra loi|dap an la)\s+","",text.strip(),flags=re.I))

def transition(question:str,earlier:list[dict],*,grade:int|None,unit:int|None,graph:str|None,enabled:bool=True) -> tuple[str,dict,dict] | None:
    """Consume a *positive* practice request or an answer to the latest scoped exercise."""
    if not enabled:return None
    q=_fold(question)
    previous=_last_state(earlier)
    want_new=practice_request(question) or bool(previous and _NEXT.fullmatch(q))
    if want_new:
        # An explicitly requested everyday topic (e.g. "about my hobby") is
        # not the prior book topic. Let the ordinary practice handler answer it.
        explicit=re.search(r"\b(?:about|on|ve chu de)\s+(.+)",q)
        named_topic=explicit[1] if explicit else ""
        refers_back=bool(re.search(r"\b(?:this|that|same|previous|above|chu de vua hoc|vua hoc|bai nay)\b",named_topic) or
                          re.match(r"^(?:the )?(?:grammar|lesson|unit)(?: we (?:just )?(?:studied|learned))?$",named_topic))
        derived=_new_derived(question,earlier,grade,unit,graph,previous,
                             named_topic=named_topic if named_topic and not refers_back else "")
        if derived:return derived
        if named_topic and not refers_back and re.search(r"\bask me\b",q):
            return None
        language=_language(question,previous)
        if re.search(r"\b(?:unit\s*\d|grade\s*\d|lop\s*\d)\b",q):
            state={"kind":"open_practice","status":"stopped","language":language,"tries":0}
            text=("Mình cần biết đúng chủ điểm đã xác minh của bài đó trước khi đặt câu luyện tập." if language=="vi" else "Please ask about the verified textbook topic first, so I can create a matching practice question.")
            return text,_meta(language,"practice_source_needed"),state
        # Without a verified answer key we can still ask an ungraded speaking
        # question on the requested topic. Never manufacture a score.
        from . import chat_tutor_conversation_v1 as tutor
        invite="Ask me one practice question"
        if named_topic:invite+=" about "+named_topic[:120]
        text,meta=tutor.reply_activity("practice",invite+" in English.",[],enabled=enabled)
        language="en"
        if "?" not in text:
            text="What do you enjoy doing after school?"
            meta=_meta(language,"practice_open_fallback")
        return text+" This is open practice, not an automatically graded question.",{**meta,"language":language,"activity":"quiz","status":"practice_open_question"},{"kind":"open_practice","status":"awaiting","language":language,"tries":0}
    if not previous:return None
    state=dict(previous)
    language=_language(question,state)
    if _STOP.fullmatch(q) and state.get("status")!="stopped":
        state["status"]="stopped"
        return ("Được rồi, mình dừng bài luyện này nhé." if language=="vi" else "Okay, we've stopped this practice."),_meta(language,"practice_stopped"),state
    if previous.get("status")!="awaiting":return None
    # Preserve factual, technical, unrelated social requests; a question is
    # not a learner answer. Hints / explicit answer requests are handled below.
    hint=bool(_HINT.fullmatch(q));reveal=bool(_ANSWER.fullmatch(q))
    if not hint and not reveal and ("?" in question or _BOUNDARY.search(q) or _SOCIAL.fullmatch(q) or not q or len(q.split())>30):
        return None
    if state["kind"]=="open_practice":
        if hint:
            return ("Thử một câu ngắn có chủ ngữ và động từ nhé." if language=="vi" else "Try a short complete sentence with a subject and a verb."),_meta(language,"practice_hint"),state
        state["status"]="answered"
        return ("Đây là câu luyện mở, mình không thể tự chấm đúng/sai chắc chắn. Em có thể yêu cầu mình sửa ngữ pháp câu vừa viết." if language=="vi" else "This is open practice, so I won't give an unverified score. You can ask me to check your sentence."),_meta(language,"practice_ungraded"),state
    exercise=_exercise_for(state.get("slug",""),state.get("index",-1))
    if not exercise or _key(exercise[1])!=state.get("key_sha256"):
        state["status"]="stopped"
        return ("Mình không xác minh lại được bài này; em hãy bắt đầu bài mới." if language=="vi" else "I cannot verify this exercise now. Please start a new question."),_meta(language,"practice_unavailable"),state
    blank,answer,base=exercise
    if hint:
        if state.get("slug")=="wh_to_infinitive":
            return ("Giữ từ để hỏi, bỏ chủ ngữ và động từ tình thái rồi dùng to + động từ nguyên mẫu." if language=="vi" else "Keep the question word, omit the subject and modal, and use to + base verb."),_meta(language,"practice_hint"),state
        from src.question_answering.source_grammar_composed_v1 import exercise as composed_exercise
        authored=composed_exercise(state.get("slug",""),state.get("index",-1))
        if authored and authored.get("hint_"+language):
            return authored["hint_"+language],_meta(language,"practice_hint"),state
        hint_text=("Với trạng từ dài, dùng cấu trúc so sánh hơn có more. Hãy vận dụng từ gốc đã cho." if " " in answer else "Xét hậu tố so sánh hơn hoặc dạng bất quy tắc của từ gốc.")
        if language=="en":hint_text=("For longer words, use more before the base form." if " " in answer else "Think about the comparative ending or an irregular form.")
        return hint_text,_meta(language,"practice_hint"),state
    if reveal:
        state["status"]="answered"
        return (f"Đáp án của bài tự đặt: {answer}. {blank.replace('___',answer)}" if language=="vi" else f"The expected answer is {answer}. {blank.replace('___',answer)}"),_meta(language,"practice_revealed"),state
    entered=_normalized_answer(question)
    if entered in {_fold(answer),_fold(blank.replace("___",answer))}:
        state["status"]="answered"
        return (f"Đúng rồi! {blank.replace('___',answer)}" if language=="vi" else f"Correct! {blank.replace('___',answer)}"),_meta(language,"practice_correct"),state
    state["tries"]=int(state.get("tries",0))+1
    return ("Chưa khớp đáp án của câu điền từ này. Em thử lại hoặc nhắn «gợi ý» nhé. Mình chưa chấm điểm tổng thể." if language=="vi" else "That does not match this exercise's expected answer yet. Try again or ask for a hint."),_meta(language,"practice_retry"),state
