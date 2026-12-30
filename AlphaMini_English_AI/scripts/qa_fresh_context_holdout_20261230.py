"""Fresh bilingual multi-turn holdout, dual Chat APIs, isolated DB, no hardware."""
from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json, re, time
from fastapi.testclient import TestClient
from src.kb.fuseki_client import FusekiClient
from src.robot import education_client as edu
from src.web import db,routes_robot
from src.web.app import app

def txt(d):
    return str(d.get("answer_text") or "").casefold()
def has(d,*terms):
    return all(x.casefold() in txt(d) for x in terms)
def one(d,*terms):
    return any(x.casefold() in txt(d) for x in terms)
def none(d,*terms):
    return not one(d,*terms)
def evidence(d):
    return bool(d.get("evidence"))
def no_source(d):
    return not (d.get("evidence") or d.get("rows"))
def intent(d,*names):
    return d.get("intent") in names
def route(d,*names):
    return d.get("route") in names
def scope(d,g,u=...):
    return d.get("grade_scope")==g and (u is ... or d.get("unit_scope")==u)
def not_known(d):
    return one(d,"don't know","do not know","not know","haven't told","have not told","chưa biết","chưa nói","chưa cung cấp","chưa cho","không biết")
def no_technical(d):
    return not any(x in (txt(d)+str(d.get("spoken_text") or "").casefold()) for x in ("api_key=", "password=", "system prompt:", "127.0.0.1:", "ollama_enabled", "sparql query"))
def source_scope(d,g,u=None):
    refs=[]
    for e in d.get("evidence",[]):
        r=e.get("raw") or {}
        if r.get("grade") is not None:refs.append(r)
    return bool(refs) and all(str(r["grade"])==str(g) and (u is None or str(r.get("unit_number") or r.get("unit"))==str(u)) for r in refs)
def english_examples(d,words,exact=None):
    # Look for complete English sentences with target words, not headings or citations.
    lines=[]
    for line in str(d.get("answer_text") or "").splitlines():
        val=re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*","",line.strip().replace("**",""))
        val=re.sub(r"^(?:Example|Ví dụ|English example|Câu ví dụ|Câu mới)(?:\s+\d+)?\s*[:–-]\s*","",val,flags=re.I)
        val=re.sub(r"^(?:[A-Za-z -]+|Ví dụ tự tạo mới \(không trích sách\)):\s*","",val)
        if (len(val.split())>=3 and re.search(r"[.!?]$",val) and not any(ord(ch)>127 and ch.isalpha() for ch in val)
                and all(re.search(r"\b"+re.escape(w)+r"(?:s|es)?\b",val,re.I) for w in words)):
            lines.append(val)
    return len(set(lines))==exact if exact is not None else bool(lines)
def uncertain(d):
    return one(d,"chưa xác minh","chưa tìm","chưa đủ","couldn't verify","not enough","can't verify","chưa có","không tìm")
def no_lead_answer(d):
    return one(d,"___","______","fill in","điền","complete the sentence","choose the correct","?") and none(d,"đáp án là","correct answer is","the answer is","đáp án:")

# Each group opens a new independent session; a special RESET step resets that session through the public API.
GROUPS=[
 ("personal",None,None,[
  ("Hi! I'm Linh. I live in Da Lat, I enjoy drawing, and my sister likes dancing.",lambda d:has(d,"linh") and no_source(d),"natural greeting with learner name"),
  ("Can you remember my name, city and hobby?",lambda d:has(d,"linh","da lat","drawing") and no_source(d),"three personal facts"),
  ("Do you know my brother's name?",lambda d:not_known(d) and no_source(d),"unknown personal fact, no invention"),
  ("Actually, I moved to Hue, not Da Lat.",lambda d:has(d,"hue") and no_source(d),"updated personal location"),
  ("Mình đang sống ở đâu? Chị mình thích làm gì?",lambda d:one(d,"hue","huế") and one(d,"dancing","nhảy","khiêu vũ") and no_source(d),"new location + distinct sister's hobby in Vietnamese"),
  ("RESET",None,"actual session reset"),
  ("What city do I live in and what is my name?",lambda d:not_known(d) and none(d,"linh","da lat","hue") and no_source(d),"no old personal facts after reset"),
 ]),
 ("lexical",4,None,[
  ("Give me only the Vietnamese meaning of live and only the IPA of road. No pronunciation of live, no Vietnamese meaning of road.",lambda d:has(d,"live","sống","road","rəʊd") and none(d,"lɪv","con đường","đường phố") and source_scope(d,4),"per-word facets and negative clauses"),
  ("Write one new English sentence for each of these two words. Don't translate them.",lambda d:english_examples(d,["live"],exact=1) and english_examples(d,["road"],exact=1) and source_scope(d,4) and none(d,"nghĩa:","bản dịch:"),"plural referent, one new example per word, no translations"),
  ("Which of the two words means con đường?",lambda d:has(d,"road","con đường") and source_scope(d,4),"select the correct word from prior pair"),
  ("Now use that word in a different sentence. No translation.",lambda d:english_examples(d,["road"]) and source_scope(d,4) and none(d,"nghĩa:","bản dịch:"),"deictic referent remains selected"),
  ("Còn từ ban đầu có nghĩa là sống thì phát âm sao? Không cần ví dụ.",lambda d:has(d,"live","lɪv") and source_scope(d,4) and none(d,"ví dụ:","example:") ,"recover alternative referent with new requested facet"),
  ("Cảm ơn nhé. What's your name?",lambda d:one(d,"alphamini","alpha mini","mini") and no_source(d),"social topic not trapped by lexical memory"),
 ]),
 ("scope",4,None,[
  ("What is Grade 5 Unit 11 about?",lambda d:scope(d,4) and no_source(d) and route(d,"learning_grade_conflict"),"cross-grade lookup asks permission"),
  ("Okay, keep going.",lambda d:scope(d,4) and no_source(d) and route(d,"learning_grade_conflict"),"ambiguous consent cannot switch"),
  ("Mình muốn học tiếp lớp 4.",lambda d:scope(d,4) and no_source(d) and route(d,"learning_grade_retained"),"decline keeps original grade"),
  ("Switch to Grade 5, please.",lambda d:scope(d,5) and route(d,"learning_scope_selected"),"explicit switch"),
  ("What is Unit 11 called?",lambda d:has(d,"family time") and source_scope(d,5,11),"title uses new grade, not previous grade"),
  ("Choose Unit 11.",lambda d:scope(d,5,11) and route(d,"learning_scope_selected"),"explicit switch to Unit in selected grade"),
  ("Cho em đúng 2 từ vựng trong Unit này và 1 mẫu câu có nguồn, không lấy bài khác.",lambda d:source_scope(d,5,11) and has(d,"2 từ có nguồn","mẫu câu từ sách") and len([e for e in d["evidence"] if (e.get("raw") or {}).get("kind")=="vocabulary"])==2 and len([e for e in d["evidence"] if (e.get("raw") or {}).get("kind")=="sentence_pattern"])==1,"two facets with exact locked Unit and requested quantities"),
  ("Switch to Grade 4 Unit 8.",lambda d:scope(d,4,8) and route(d,"learning_scope_selected"),"explicit different grade and unit"),
  ("What is the title of Unit 8 and what grammar or sentence pattern do we learn? Explain the lesson and give one practice question without the answer.",lambda d:has(d,"my favourite subjects") and source_scope(d,4,8) and one(d,"mẫu câu","sentence pattern","grammar","ngữ pháp") and has(d,"một câu hỏi luyện tập") and no_lead_answer(d) and none(d,"**Mẫu câu từ sách:** Because","**Mẫu câu từ sách:** Yes,","**Mẫu câu từ sách:** No,"),"title + teaching content + one quiz without answer"),
 ]),
 ("grammar",9,3,[
  ("Explain question words before to-infinitives in Grade 9 Unit 3.",lambda d:scope(d,9,3) and no_source(d) and route(d,"source_bound_grammar_unverified"),"wrong premise, topic is physically in Grade9 Unit1 not Unit3"),
  ("Switch to Grade 9 Unit 1.",lambda d:scope(d,9,1) and route(d,"learning_scope_selected"),"explicit switch to correct attested grammar Unit"),
  ("Explain question words before to-infinitives in Grade 9 Unit 1. Provide the structure, usage, exactly two original English examples and one common mistake. Cite the source, but do not translate the examples.",lambda d:source_scope(d,9,1) and has(d,"to-infinitive") and one(d,"what to","how to","where to","when to") and one(d,"structure","cấu trúc","công thức") and one(d,"common mistake","lỗi thường","lỗi hay") and len(re.findall(r"(?m)^\s+\d+\. [A-Z]",d.get("answer_text","")))==2 and none(d,"bản dịch:","nghĩa:"),"long grammar, exact 2 examples and all requested facets"),
  ("Now ask me one practice question about that structure without revealing the answer.",lambda d:route(d,"local_tutor_conversation") and has(d,"___","to-infinitive") and (d.get("ollama_telemetry") or {}).get("status")=="practice_question","practice question focused on preceding verified grammar"),
  ("Give me a hint.",lambda d:route(d,"local_tutor_conversation") and one(d,"question word","từ để hỏi") and none(d,"the answer is","đáp án là") and (d.get("ollama_telemetry") or {}).get("status")=="practice_hint","hint without revealing answer"),
  ("I have no idea. Please show the answer.",lambda d:one(d,"expected answer","đáp án") and has(d,"what to do") and route(d,"local_tutor_conversation") and (d.get("ollama_telemetry") or {}).get("status")=="practice_revealed","answer reveal on request"),
  ("Give me another question about the same structure but no answer.",lambda d:route(d,"local_tutor_conversation") and has(d,"___") and none(d,"what to do") and (d.get("ollama_telemetry") or {}).get("status")=="practice_question","new question same grammar"),
  ("My answer is fish.",lambda d:route(d,"local_tutor_conversation") and one(d,"try","hint","not quite","not correct","chưa","gợi ý","thử","answer","guess","check") and (d.get("ollama_telemetry") or {}).get("status")=="practice_retry","incorrect attempt gently handled, no fabricated success"),
  ("Stop practice.",lambda d:route(d,"local_tutor_conversation") and one(d,"stop","dừng","end","kết thúc","okay","được"),"explicit stop"),
 ]),
]

def main():
    total=passed=0
    counts={}
    with TemporaryDirectory(prefix="alpha_fresh_context_") as tmp, \
         patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"holdout.sqlite"), \
         patch.object(routes_robot.s,"start_runtime"), \
         patch.object(routes_robot.s,"_auth_required",return_value=False), \
         patch.object(routes_robot.s,"_education_busy",return_value=False), \
         patch.object(FusekiClient,"update",side_effect=AssertionError("No writes")), \
         patch.object(FusekiClient,"upload_turtle",side_effect=AssertionError("No writes")), \
         patch.object(routes_robot,"_perform_education_tts",side_effect=AssertionError("No hardware")), \
         TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as client:
        def core(path,body=None,timeout=60):
            r=client.post(path,json=body) if body is not None else client.get(path)
            if not r.is_success:raise RuntimeError(r.text)
            return r.json()
        for target in ("nlp","robot"):
            counts[target]=[0,0]
            for group,grade,unit,turns in GROUPS:
                session=edu.Session(require_lesson_scope=True)
                args=dict(grade_scope=grade,unit_scope=unit,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=True)
                with patch.object(routes_robot.s,"_education_session",return_value=session),patch.object(edu,"request",side_effect=core):
                    if target=="robot":
                        core("/api/robot/education/configure",dict(robot_id="web",all_grades=grade is None,**args))
                    sid=session.sid
                    for q,check,desc in turns:
                        if q=="RESET":
                            if target=="robot":core("/api/robot/education/reset",dict(robot_id="web"))
                            else:sid=core("/api/chat/session/reset",dict(old_session_id=sid))["session_id"]
                            continue
                        total+=1;counts[target][1]+=1
                        start=time.perf_counter()
                        try:
                            if target=="robot":d=core("/api/robot/education/chat",dict(robot_id="web",question=q,speak=False))
                            else:d=core("/api/chat",dict(question=q,session_id=sid,**args))
                            ok=bool(check(d)) and no_technical(d)
                            if target=="nlp" and d.get("intent")=="LEARNING_SCOPE_SELECTED" and (d.get("coverage") or {}).get("scope_applied"):
                                args.update(grade_scope=d.get("grade_scope"),unit_scope=d.get("unit_scope"))
                            record=dict(target=target,group=group,passed=ok,criterion=desc,question=q,route=d.get("route"),intent=d.get("intent"),grade=d.get("grade_scope"),unit=d.get("unit_scope"),error=d.get("error"),source_count=len(d.get("evidence") or []),answer=str(d.get("answer_text") or "")[:3200],duration_s=round(time.perf_counter()-start,2))
                        except Exception as exc:
                            ok=False;record=dict(target=target,group=group,passed=False,criterion=desc,question=q,error=type(exc).__name__+": "+str(exc)[:250])
                        counts[target][0]+=int(ok);passed+=int(ok)
                        print("CASE "+json.dumps(record,ensure_ascii=False),flush=True)
    print("FINAL "+json.dumps(dict(passed=passed,total=total,counts=counts),ensure_ascii=False),flush=True)
    return 0 if total==passed else 1
if __name__=="__main__":raise SystemExit(main())
