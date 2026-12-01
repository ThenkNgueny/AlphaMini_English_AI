from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py")
s=p.read_text(encoding="utf-8")
start=s.index('        if path == "/api/camera/start":', s.index('    def do_GET(self):'))
end=s.index('        if path == "/api/language":', start)
post=s.index('    def do_POST(self):')
if start < post:
    s=s[:start]+s[end:]
p.write_text(s,encoding="utf-8")
