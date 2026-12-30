from scripts.qa_fresh_context_holdout_20261230 import *
import sys
G=[
("all",None,None,[
"In Global Success Grade 11, compare the meanings of ‘manage’ in Unit 7 and Unit 8. Giải thích sự khác nhau, cho IPA và hai ví dụ Anh–Việt tương ứng. Dẫn nguồn từng Unit.",
"Ở lớp 4, give me only the Vietnamese meaning of ‘live’ and only the IPA of ‘road’. Không dịch road và không phiên âm live.",
"Compare Unit 7 and Unit 8 of Grade 4 về chủ đề, từ vựng, mẫu câu và phát âm. Give three bilingual examples for each unit and explain their differences. Cite the textbook pages.",
"Explain the difference between comparative adjectives and comparative adverbs in Grade 8 Unit 2. Cho công thức, ba cặp ví dụ Anh–Việt, lỗi thường gặp và lý do sửa lỗi.",
"Grade 5 Unit 11 is in Volume 1, right? Tell me its title, vocabulary and two sentence patterns.",
"Compare reported statements and reported questions. Giải thích cách lùi thì, đổi đại từ, thời gian và trật tự từ. Give three pairs of examples, then ask me one exercise without revealing the answer",
"Yesterday I go to school with my friend, but she don't bring her book. Can you correct my sentence, giải thích từng lỗi bằng tiếng Việt rồi hỏi mình một câu tiếng Anh liên quan?",
"Hi Mini! I'm feeling nervous about my English exam. Bạn giúp mình luyện giao tiếp nhé. Ask me one simple question in English and wait for my answer"]),
("memory",None,None,["My name is Nam. I live in Da Lat, and my sister likes dancing.","Actually, I moved to Hue last month.","Where do I live now, và chị mình thích làm gì?","Teach me the Vietnamese meaning of book and bike.","Thanks! Now give me only the IPA of the second word.","Use that word in a new English sentence, rồi dịch sang tiếng Việt."]),
("scope",None,None,["Let's study Grade 3 only.","Unit 2 lớp 4 có những mẫu câu gì?","No, stay in Grade 3.","Okay, switch to Grade 4, Unit 2.","Give me two sentence patterns from this unit and explain them in Vietnamese."])]
with TemporaryDirectory(prefix="alpha_user_qa_") as tmp, patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"holdout.sqlite"), patch.object(routes_robot.s,"start_runtime"), patch.object(routes_robot.s,"_auth_required",return_value=False), patch.object(routes_robot.s,"_education_busy",return_value=False), patch.object(FusekiClient,"update",side_effect=AssertionError("No writes")), patch.object(FusekiClient,"upload_turtle",side_effect=AssertionError("No writes")), patch.object(routes_robot,"_perform_education_tts",side_effect=AssertionError("No hardware")), TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as client:
 def core(path,body=None,timeout=60):
  r=client.post(path,json=body) if body is not None else client.get(path)
  if not r.is_success: raise RuntimeError(r.text)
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
     print("CASE "+json.dumps(dict(target=target,group=group,i=i,route=d.get("route"),grade=d.get("grade_scope"),unit=d.get("unit_scope"),q=q,answer=d.get("answer_text"),sources=len(d.get("evidence") or [])),ensure_ascii=False),flush=True)

