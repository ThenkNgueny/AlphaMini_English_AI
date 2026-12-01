from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend\assistant.html')
lines=p.read_text(encoding='utf-8').splitlines()
for i in range(40,82):
    if i <= len(lines): print(f'{i}: {lines[i-1]}')
