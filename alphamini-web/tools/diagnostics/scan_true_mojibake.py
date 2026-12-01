from pathlib import Path
root=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend')
markers=['\u00c3','\u00c2','\u00c4','\u00e1\u00ba','\u00e1\u00bb','\u00e2\u20ac','\ufffd']
for p in root.glob('*.html'):
    text=p.read_text(encoding='utf-8-sig')
    hits=[]
    for i,line in enumerate(text.splitlines(),1):
        if any(m in line for m in markers):
            hits.append((i,line))
    print(f'{p.name}: {len(hits)} true-mojibake lines')
    for i,line in hits[:40]:
        print(i, ascii(line[:500]))
