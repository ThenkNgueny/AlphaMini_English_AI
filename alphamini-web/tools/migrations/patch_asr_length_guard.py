from pathlib import Path
for path in [
    Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py'),
    Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py'),
]:
    s=path.read_text(encoding='utf-8-sig')
    needle='''    if count < 10:\n        return ""\n'''
    repl='''    if count > 45:\n        return f"implausibly-long transcript tokens={count}"\n    if count < 10:\n        return ""\n'''
    if needle not in s:
        raise SystemExit(f'guard marker missing in {path}')
    s=s.replace(needle,repl,1)
    path.write_text(s,encoding='utf-8',newline='\n')
    print('PATCHED',path)
