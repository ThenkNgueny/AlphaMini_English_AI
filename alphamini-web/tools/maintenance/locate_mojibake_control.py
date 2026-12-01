from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend\control.html')
text=p.read_text(encoding='utf-8-sig')
markers=['\u00c3','\u00c4','\u00e1\u00ba','\u00e1\u00bb','\u00e2\u20ac','\ufffd']
for m in markers:
    start=0
    while True:
        i=text.find(m,start)
        if i<0: break
        print('marker',ascii(m),'idx',i,'context',ascii(text[max(0,i-100):i+180]))
        start=i+1
