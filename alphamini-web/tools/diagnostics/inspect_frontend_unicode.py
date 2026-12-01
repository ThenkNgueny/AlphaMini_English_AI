from pathlib import Path
for name in ['index.html','control.html','assistant.html']:
    p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend')/name
    text=p.read_text(encoding='utf-8-sig')
    print('---',name)
    for line in text.splitlines():
        if 'PIN' in line or 'auth-note' in line:
            print(ascii(line))
            print('codepoints:', ' '.join(f'U+{ord(c):04X}' for c in line[:220]))
