from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-fast-response.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
s=s.replace('for item in history[-8:]:','for item in history[-2:]:')
old='''                if content:\n                    pieces.append(str(content))\n'''
new='''                if content:\n                    pieces.append(str(content))\n                    current = "".join(pieces).strip()\n                    sentence = re.match(r"(?s)^(.{12,180}?[.!?。！？])(?:\\s|$)", current)\n                    if sentence:\n                        pieces = [sentence.group(1).strip()]\n                        break\n                    if len(current) >= 180:\n                        clipped = current[:180].rsplit(" ", 1)[0].strip()\n                        pieces = [clipped or current[:180].strip()]\n                        break\n'''
if old not in s: raise SystemExit('stream content marker not found')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8')
print('CODE_UPDATED')
print('backup=',bak)
