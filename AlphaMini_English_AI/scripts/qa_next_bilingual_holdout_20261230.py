from scripts.qa_fresh_context_holdout_20261230 import *
import sys
G=[["grammar",8,2,["Compare comparative adjectives and comparative adverbs. Cho đúng hai cặp ví dụ Anh–Việt, giải thích từng cặp và một lỗi hay gặp. Cite the source pages.","Now quiz me on the same grammar. Ask one question without the answer.","Give me a hint.","Stop practice."]],["speech",None,None,["Name Unit 1 and give one sourced English sentence from it in Grade 12 Volume 1.","Cho một câu tiếng Anh có nguồn trong Unit 1 lớp 12 tập 1.","What is Grade 4 Unit 2 called?","Give the IPA of ‘book’ and the Vietnamese meaning of ‘bike’ in Grade 1."]],["lexical",None,None,["Tell me the Vietnamese meaning of ball and book.","Now give me only the pronunciation of the first word.","Write a new English sentence using that word. Dịch câu đó sang tiếng Việt.","What is the Vietnamese meaning of bike?","What about its IPA?"]],["scope",None,None,["Can we study Grade 7 only?","Unit 2 lớp 8 học gì?","No, keep studying Grade 7.","Alright, switch to Grade 4 Unit 2.","Give me one sentence pattern from this unit and explain it in Vietnamese.","Which Grade is this lesson from?"]],["personal",None,None,["Hello! My name is Minh. I live in Can Tho, and my brother enjoys swimming.","Actually, I moved to Da Nang last week.","Where do I live now, và anh mình thích làm gì?","Last week I eat lunch at school, but he doesn't bring his lunch. Correct my sentence, giải thích bằng tiếng Việt, then ask a related English question.","I'm worried about my speaking test. Hỏi mình một câu tiếng Anh đơn giản về school nhé."]]]
with TemporaryDirectory(prefix="alpha_next_qa_") as tmp, patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"holdout.sqlite"), patch.object(routes_robot.s,"start_runtime"), patch.object(routes_robot.s,"_auth_required",return_value=False), patch.object(routes_robot.s,"_education_busy",return_value=False), patch.object(FusekiClient,"update",side_effect=AssertionError("No writes")), patch.object(FusekiClient,"upload_turtle",side_effect=AssertionError("No writes")), patch.object(routes_robot,"_perform_education_tts",side_effect=AssertionError("No hardware")), TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as client:
 def core(path,body=None,timeout=60):
  r=client.post(path,json=body) if body is not None else client.get(path)
  if not r.is_success:raise RuntimeError(r.text)
  return r.json()
 for target in (sys.argv[1:] or ["nlp","robot"]):
  for group,grade,unit,turns in G:
   session=edu.Session(require_lesson_scope=True)
   args=dict(grade_scope=grade,unit_scope=unit,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=True)
   with patch.object(routes_robot.s,"_education_session",return_value=session),patch.object(edu,"request",side_effect=core):
    if target=="robot":core("/api/robot/education/configure",dict(robot_id="web",all_grades=grade is None,**args))
    for i,q in enumerate(turns,1):
     if target=="robot":d=core("/api/robot/education/chat",dict(robot_id="web",question=q,speak=False))
     else:d=core("/api/chat",dict(question=q,session_id=session.sid,**args))
     if target=="nlp" and d.get("intent")=="LEARNING_SCOPE_SELECTED" and (d.get("coverage") or {}).get("scope_applied"):args.update(grade_scope=d.get("grade_scope"),unit_scope=d.get("unit_scope"))
     print("CASE "+json.dumps(dict(target=target,group=group,i=i,route=d.get("route"),grade=d.get("grade_scope"),unit=d.get("unit_scope"),q=q,answer=d.get("answer_text"),speech=d.get("spoken_text") or d.get("speech_text"),parts=d.get("speech_segments") or d.get("spoken_parts") or d.get("speech_parts"),sources=len(d.get("evidence") or [])),ensure_ascii=False),flush=True)

