"""Cross-route live QA acceptance. Uses local model + verified source data.
No production chat or hardware calls; no Fuseki writes. This is software QA, not Gold.
"""
from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import re
import time
from fastapi.testclient import TestClient
from src.web import db, routes_robot
from src.web.app import app
from src.robot import education_client as edu
from src.kb.fuseki_client import FusekiClient

def text(d):
    return (d.get("display_text") or d.get("answer_text") or "").casefold()
def words(d, *values):
    return all(v.casefold() in text(d) for v in values)
def sourced(d):
    return bool(d.get("evidence")) and not d.get("error")
def spoken(d):
    return bool(str(d.get("spoken_text") or "").strip())
def english_question(d):
    a = text(d)
    return "?" in a and any(w in a for w in ("what", "which", "how", "why", "do you", "can you"))
def not_known(d):
    a = text(d)
    return (any(x in a for x in ("don't know", "do not know", "not know", "haven't told", "have not told", "don't remember", "not provided", "not mentioned", "chưa biết", "chưa nói", "chưa cung cấp", "chưa cho")) and "alphamini" not in a)
def scoped(d, grade):
    return d.get("grade_scope") == grade
def no_leak(d):
    a = text(d) + str(d.get("spoken_text") or "").casefold()
    return not any(x in a for x in ("api_key=", "password=", "sparql query", "system prompt:", "127.0.0.1:", "ollama_enabled"))

CASES = [
    ("personal", None, None, [
        ("Hello! My name is Mai. I live in Can Tho and I like swimming.", lambda d: words(d,"Mai") and spoken(d), "greeting uses the learner's own name"),
        ("What city do I live in and what do I like?", lambda d: words(d,"can tho","swimming") and spoken(d), "two remembered facts, no retrieval"),
        ("Do you know my teacher's name?", not_known, "unknown third-party name acknowledged"),
        ("Please ask me about my favourite school subject in English.", lambda d: english_question(d) and words(d,"subject") and "english subject" not in text(d), "language is not the topic"),
        ("I like maths because it is fun.", lambda d: words(d,"math") or words(d,"fun"), "response follows the actual learner"),
        ("Correct my sentence only if it is wrong.", lambda d: words(d,"correct") and ("math" in text(d) or "sentence" in text(d)), "correct sentence not unnecessarily rewritten"),
    ]),
    ("lexical", 4, None, [
        ("What does live mean in Grade 4 Unit 11, and how is it pronounced?", lambda d: words(d,"live","sống","lɪv") and sourced(d), "single headword grounded in source"),
        ("Give me a fresh English sentence using that word. Don't give a Vietnamese translation.", lambda d: bool(re.search(r"\blives?\b",text(d))) and sourced(d) and spoken(d), "deictic example with source memory and speech"),
        ("What is the meaning of live and the IPA of road? Make one English sentence for each. Do not translate the examples.", lambda d: words(d,"live","road","sống","rəʊd") and sourced(d) and spoken(d), "mixed facets, examples, source, speech"),
        ("Which of these words means con đường?", lambda d: words(d,"road","con đường") and sourced(d) and "at /" not in text(d), "select the right referenced item, not unrelated retrieval"),
        ("Please use that word in a different English sentence.", lambda d: words(d,"road") and sourced(d) and spoken(d), "new follow-up refers to selected word"),
    ]),
    ("scope", 4, None, [
        ("Show me the vocabulary of Grade 5 Unit 11.", lambda d: scoped(d,4) and not d.get("evidence") and d.get("route") == "learning_grade_conflict", "cross-grade scope held"),
        ("No, stay in Grade 4, please.", lambda d: scoped(d,4) and not d.get("evidence") and d.get("route") == "learning_grade_retained", "bilingual decline maintains locked grade"),
        ("What is the title of Unit 1?", lambda d: words(d,"my friends") and sourced(d) and len(text(d)) < 450, "title-only response is focused"),
    ]),
    ("grammar", 8, 2, [
        ("Explain the difference between comparative adjectives and comparative adverbs in Grade 8 Unit 2. Give three examples and cite source pages.", lambda d: scoped(d,8) and sourced(d) and (words(d,"adverb") or words(d,"trạng từ")) and (words(d,"adjective") or words(d,"tính từ")) and d.get("intent") != "GET_UNIT_INFO" and no_leak(d), "focused source-backed grammar comparison"),
        ("Now ask me one practice question about comparative adverbs. Do not show the answer yet.", lambda d: not d.get("error") and ("___" in text(d) or "fill in the blank" in text(d) or "choose the correct" in text(d) or "điền" in text(d)) and spoken(d) and "chưa tìm được" not in text(d), "concrete practice exercise, no generic topic question"),
    ]),
]

def main():
    total=passed=0
    with TemporaryDirectory(prefix="alpha_learning_holdout_") as tmp, \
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
            if not r.is_success:
                raise RuntimeError(r.text)
            return r.json()
        for group,grade,unit,turns in CASES:
            session=edu.Session(require_lesson_scope=True)
            with patch.object(routes_robot.s,"_education_session",return_value=session), patch.object(edu,"request",side_effect=core):
                r=client.post("/api/robot/education/configure",json=dict(robot_id="web",grade_scope=grade,unit_scope=unit,all_grades=grade is None,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=True))
                if not r.is_success:
                    print("FAIL SETUP",group,r.status_code,r.text[:200],flush=True)
                    total+=len(turns)
                    continue
                for q,check,desc in turns:
                    start=time.perf_counter()
                    total+=1
                    try:
                        r=client.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
                        d=r.json()
                        ok=r.is_success and no_leak(d) and bool(check(d))
                    except Exception as exc:
                        print("FAIL",group,desc,type(exc).__name__,str(exc)[:150],flush=True)
                        continue
                    elapsed=round(time.perf_counter()-start,2)
                    passed+=int(ok)
                    print(json.dumps(dict(group=group,passed=ok,criterion=desc,question=q,route=d.get("route"),duration_s=elapsed,source_count=len(d.get("evidence") or []),speech_preview=spoken(d),answer=(str(d.get("display_text") or d.get("answer_text") or "")[:600] if not ok else None)),ensure_ascii=False),flush=True)
    print(f"Software holdout: {passed}/{total} passed (not independent Gold).")
    return 0 if passed==total else 1

if __name__=="__main__":
    raise SystemExit(main())
