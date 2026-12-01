import sys,json
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
samples=[
 "I'm here! Dance for me.",
 "I'm here. Dance for me!",
 "I am here, what is your name?",
 "I'm here",
 "Dance for me.",
 "Do you know I'm here?"
]
for s in samples:
    cleaned,echo=bridge._assistant_strip_wake_ack_echo(s)
    print(json.dumps({'raw':s,'echo':echo,'cleaned':cleaned,'builtin':bridge._assistant_builtin_reply(cleaned) if cleaned else None},ensure_ascii=False))
