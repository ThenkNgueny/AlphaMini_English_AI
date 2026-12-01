from pathlib import Path
for name in ['index.html','control.html','assistant.html']:
    p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend')/name
    lines=p.read_text(encoding='utf-8-sig').splitlines()
    print('---',name)
    for i,line in enumerate(lines,1):
        if 'authTitle' in line or 'auth-note' in line or 'authSubmit' in line or "Dang x" in line or 'Đang x' in line:
            print(i,ascii(line))
