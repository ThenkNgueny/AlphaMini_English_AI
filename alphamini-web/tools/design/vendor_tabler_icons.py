"""Vendor a bounded, pinned subset of Tabler SVG icons for offline AlphaMini UI.

MIT license: https://github.com/tabler/tabler-icons
All SVGs and LICENSE retained in frontend/vendor/tabler-icons.
No third-party JS/CDN; the design will embed these verified SVGs directly.
"""
from pathlib import Path
from urllib.request import Request, urlopen
import json, re

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'frontend'/'vendor'/'tabler-icons'
OUT.mkdir(parents=True,exist_ok=True)
HEADERS={'User-Agent':'AlphaMini-Studio-build','Accept':'application/vnd.github+json'}
def fetch(url, timeout=18):
    with urlopen(Request(url,headers=HEADERS),timeout=timeout) as res:
        return res.read()
api=json.loads(fetch('https://api.github.com/repos/tabler/tabler-icons/commits/main'))
sha=api['sha']
if not re.fullmatch(r'[0-9a-f]{40}',sha): raise RuntimeError('Bad commit SHA')
icons=['layout-dashboard','robot','microphone','camera','headphones',
       'activity-heartbeat','settings','wifi','shield-check','cpu','arrow-up-right',
       'chevron-right','menu-2','x','sun','moon','bell','command','external-link',
       'arrow-right','bolt','check','circle-dot','plug-connected','refresh',
       'server','network','sparkles','player-play','volume','photo']
raw=f'https://raw.githubusercontent.com/tabler/tabler-icons/{sha}'
for name in icons:
    try: svg=fetch(f'{raw}/icons/outline/{name}.svg')
    except Exception as ex:
        print('OPTIONAL_SKIPPED',name,str(ex)[:130])
        continue
    if b'<svg' not in svg or b'</svg>' not in svg or len(svg)>12000: raise RuntimeError('Invalid SVG: '+name)
    (OUT/(name+'.svg')).write_bytes(svg)
    print('ICON',name,len(svg))
license_blob=fetch(f'{raw}/LICENSE')
if b'MIT License' not in license_blob:raise RuntimeError('LICENSE changed, manual review required')
(OUT/'LICENSE').write_bytes(license_blob)
(OUT/'SOURCE.md').write_text('# Tabler Icons\n\nOrigin: https://github.com/tabler/tabler-icons\nCommit: '+sha+'\nLicense: MIT (see LICENSE).\nOnly a limited set of SVG icons is bundled.\n',encoding='utf-8')
print('PINNED_COMMIT',sha)
print('COMPLETE',len(list(OUT.glob('*.svg'))))
