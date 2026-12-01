from pathlib import Path
import shutil

root=Path(r'D:\KB\english-robot-rag\alphamini-web')
front=root/'frontend'

def html_ascii(s:str)->str:
    out=[]
    for ch in s:
        o=ord(ch)
        out.append(ch if o<128 else f'&#{o};')
    return ''.join(out)

def js_ascii(s:str)->str:
    out=[]
    for ch in s:
        o=ord(ch)
        if o<128:
            out.append(ch)
        elif o<=0xFFFF:
            out.append(f'\\u{o:04x}')
        else:
            o-=0x10000
            hi=0xD800+(o>>10); lo=0xDC00+(o&0x3FF)
            out.append(f'\\u{hi:04x}\\u{lo:04x}')
    return ''.join(out)

replacements={
    '🔐 Alpha Mini Control': html_ascii('🔐 Alpha Mini Control'),
    'Nhập PIN điều khiển được hiển thị trên máy Windows khi AlphaMini Web khởi động. Phiên đăng nhập được giữ bằng cookie HttpOnly.': html_ascii('Nhập PIN điều khiển được hiển thị trên máy Windows khi AlphaMini Web khởi động. Phiên đăng nhập được giữ bằng cookie HttpOnly.'),
    'Nhập PIN điều khiển được hiển thị trên máy Windows khi AlphaMini Web khởi động.': html_ascii('Nhập PIN điều khiển được hiển thị trên máy Windows khi AlphaMini Web khởi động.'),
    'Mở khóa': html_ascii('Mở khóa'),
    'Worker SDK và BLE chỉ chạy nội bộ trên 127.0.0.1; trình duyệt chỉ truy cập bridge :8765.': html_ascii('Worker SDK và BLE chỉ chạy nội bộ trên 127.0.0.1; trình duyệt chỉ truy cập bridge :8765.'),
    "'Đang xác thực…'": "'"+js_ascii('Đang xác thực…')+"'",
    "'Không đọc được trạng thái xác thực: '": "'"+js_ascii('Không đọc được trạng thái xác thực: ')+"'",
}

for name in ('index.html','control.html','assistant.html'):
    p=front/name
    bak=front/(name+'.pre-utf8-hardening')
    if not bak.exists(): shutil.copy2(p,bak)
    s=p.read_text(encoding='utf-8-sig')
    if '<meta charset="utf-8">' in s and 'http-equiv="Content-Type"' not in s:
        s=s.replace('<meta charset="utf-8">','<meta charset="utf-8">\n<meta http-equiv="Content-Type" content="text/html; charset=utf-8">',1)
    for old,new in replacements.items():
        s=s.replace(old,new)
    p.write_text(s,encoding='utf-8',newline='\n')
    print('PATCHED',name)

bridge=root/'backend'/'bridge.py'
bak=bridge.with_name('bridge.pre-utf8-hardening.py')
if not bak.exists(): shutil.copy2(bridge,bak)
s=bridge.read_text(encoding='utf-8-sig')
old='''    def _headers(self, content_type: str = "application/json; charset=utf-8") -> None:\n        self.send_header("Content-Type", content_type)\n        self.send_header("Cache-Control", "no-store")\n'''
new='''    def _headers(self, content_type: str = "application/json; charset=utf-8") -> None:\n        self.send_header("Content-Type", content_type)\n        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")\n        self.send_header("Pragma", "no-cache")\n        self.send_header("Expires", "0")\n        self.send_header("Content-Language", "vi")\n        self.send_header("X-AlphaMini-UI-Version", "utf8-20260929-1")\n'''
if old not in s: raise SystemExit('headers block not found')
s=s.replace(old,new,1)
old='''        body = index.read_bytes()\n        try:\n'''
new='''        # Decode and re-encode explicitly so every HTML response is canonical UTF-8\n        # even if an editor previously saved a BOM or mixed line endings.\n        body = index.read_text(encoding="utf-8-sig").encode("utf-8")\n        try:\n'''
if old not in s: raise SystemExit('html body block not found')
s=s.replace(old,new,1)
bridge.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED bridge.py')
