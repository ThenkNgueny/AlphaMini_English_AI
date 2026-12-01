import sys
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
for q in ['Bạn tên gì?', 'Xin chào', 'Bạn khỏe không?', 'Cảm ơn Mini', 'Tạm biệt', 'Bạn làm được gì?']:
    print(q, '=>', bridge._assistant_builtin_reply(q))
print('ASR_HINTS=', bridge.ALPHA_MINI_COMMAND_ASR_HINTS)
print('PROMPT=', bridge._assistant_config.get('system_prompt'))
