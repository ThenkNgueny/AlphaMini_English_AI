from pathlib import Path
import re,sys
p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend\assistant.html')
s=p.read_text(encoding='utf-8')
m=re.search(r'<script>([\s\S]*?)</script>',s)
if not m: raise SystemExit('NO_SCRIPT')
Path(r'D:\KB\tools\assistant_ui_check.js').write_text(m.group(1),encoding='utf-8')
print('SCRIPT_EXTRACTED')
