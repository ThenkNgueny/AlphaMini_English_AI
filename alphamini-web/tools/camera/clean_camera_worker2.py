from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py")
s=p.read_text(encoding="utf-8")
g=s.index("    def do_GET(self):"); q=s.index("    def do_POST(self):",g)
block_start=s.find('        if path == "/api/camera/start":',g,q)
if block_start!=-1:
    block_end=s.find('        if path == "/api/language":',block_start,q)
    if block_end!=-1:s=s[:block_start]+s[block_end:]
p.write_text(s,encoding="utf-8")
