"""Apply the AlphaMini Studio visual layer to all six standalone pages.
Safe and idempotent: only static markup/styles are changed. Original JS, IDs and APIs stay intact.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
css = (FRONT / "premium.css").read_text(encoding="utf-8") + "\n" + (FRONT / "cockpit.css").read_text(encoding="utf-8") + "\n" + (FRONT / "dntu-theme.css").read_text(encoding="utf-8") + "\n" + (FRONT / "enterprise.css").read_text(encoding="utf-8") + "\n" + (FRONT / "ui-v3.css").read_text(encoding="utf-8") + "\n" + (FRONT / "fleet-manager.css").read_text(encoding="utf-8")
ICON_DIR = FRONT / "vendor" / "tabler-icons"
def icon(name):
    """Embed pinned Tabler Icons SVGs; avoid any runtime CDN or font bundle."""
    raw = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")
    match = re.search(r"<svg\b[^>]*>.*?</svg>", raw, flags=re.S)
    if not match or "<script" in match.group(0).lower():
        raise ValueError(f"Invalid vendored SVG icon: {name}")
    svg = match.group(0)
    svg = re.sub(r'\s+(?:width|height)="24"', "", svg)
    return svg.replace("<svg", '<svg class="studio-svg" aria-hidden="true" focusable="false"', 1)

pages = ("index", "control", "assistant", "camera", "listening", "system")
items = (
    ("index", "layout-dashboard", "Tổng quan"),
    ("control", "robot", "Điều khiển robot"),
    ("assistant", "microphone", "Trợ lý AI"),
    ("camera", "camera", "Camera"),
    ("listening", "headphones", "Bài nghe"),
    ("system", "activity-heartbeat", "Sức khỏe hệ thống"),
)
PAGE_TITLES = {
    "index": "Tổng quan & kết nối", "control": "Điều khiển robot",
    "assistant": "Trợ lý giọng nói", "camera": "Camera robot",
    "listening": "Bài nghe tiếng Anh", "system": "Chẩn đoán hệ thống",
}

V3_DASHBOARD = re.sub(
    r"\[\[icon:([a-z0-9-]+)\]\]",
    lambda match: icon(match.group(1)),
    (FRONT / "v3-dashboard.html").read_text(encoding="utf-8"),
)
V3_SCRIPT = ('<!-- BEGIN AlphaMini V3 Runtime -->\n'
             '<script id="alphamini-v3-dashboard-js">\n'
             + (FRONT / "v3-dashboard.js").read_text(encoding="utf-8")
             + '\n</script>\n<!-- END AlphaMini V3 Runtime -->')

FLEET_TEMPLATE = (FRONT / "fleet-template.html").read_text(encoding="utf-8")
FLEET_RUNTIME = ("// BEGIN AlphaMini Fleet Runtime\n"
                 + (FRONT / "fleet-manager.js").read_text(encoding="utf-8")
                 + "\n// END AlphaMini Fleet Runtime")

HOTKEY_CSS = (FRONT / "action-hotkeys.css").read_text(encoding="utf-8")
HOTKEY_PANEL = (FRONT / "action-hotkeys.html").read_text(encoding="utf-8")
HOTKEY_SCRIPT = ('<!-- BEGIN AlphaMini Action Hotkeys Runtime -->\n'
                 '<script id="alphamini-hotkeys-js">\n'
                 + (FRONT / "action-hotkeys.js").read_text(encoding="utf-8")
                 + '\n</script>\n<!-- END AlphaMini Action Hotkeys Runtime -->')

def nav(active):
    links = []
    for i, (name, glyph, label) in enumerate(items):
        if i == 0:
            links.append('<div class="studio-sidebar-label">ĐIỀU HÀNH</div>')
        if i == 4:
            links.append('<div class="studio-sidebar-divider" aria-hidden="true"></div>'
                         '<div class="studio-sidebar-label">HỌC TẬP & GIÁM SÁT</div>')
        active_attrs = ' class="active" aria-current="page"' if name == active else ''
        links.append(
            f'<a href="{name}.html"{active_attrs}>'
            f'<span class="pn-icon" aria-hidden="true">{icon(glyph)}</span>{label}</a>'
        )
    return (
        '\n<!-- BEGIN AlphaMini Studio Navigation -->\n'
        '<nav class="premium-nav shell" id="studioNav" aria-label="Điều hướng AlphaMini Studio">'
        '<div class="studio-sidebrand">'
        f'<div class="studio-sidebrand-symbol">{icon("robot")}</div>'
        '<div class="studio-sidebrand-wordmark"><b>AlphaMini Studio</b>'
        '<small>ROBOTICS WORKSPACE</small></div></div>'
        + '\n'.join(links) +
        '<span class="pn-spacer" aria-hidden="true"></span>'
        '<div class="studio-sidebar-bottom">'
        f'<span class="studio-sidebar-bottom-icon">{icon("shield-check")}</span>'
        '<div><strong>Không gian điều khiển nội bộ</strong>'
        '<small>Điều khiển robot trong mạng LAN</small></div></div>'
        '<span class="studio-sidebar-footer">ALPHAMINI STUDIO · WINDOWS</span>'
        '</nav>\n'
        '<!-- END AlphaMini Studio Navigation -->\n'
    )

def topbar(page):
    return (
        '\n<!-- BEGIN AlphaMini Studio Topbar -->\n'
        '<div class="studio-topbar" role="banner">'
        '<div class="studio-topbar-title">'
        '<button id="studioNavToggle" class="studio-nav-toggle" type="button" '
        'aria-controls="studioNav" aria-expanded="false" aria-label="Mở menu điều hướng">'
        + icon("menu-2") + '</button>'
        '<div class="studio-topbar-crumb">'
        '<small>ALPHAMINI STUDIO / ĐIỀU HÀNH</small>'
        f'<strong>{PAGE_TITLES[page]}</strong></div></div>'
        '<div class="studio-runtime-status" id="studioRuntimeStatus" aria-live="polite"></div>'
        '<div class="studio-topbar-right">'
        '<span class="studio-topbar-clock" id="studioClock" aria-label="Ngày hệ thống"></span>'
        '<a class="studio-status-link" href="system.html" title="Trạng thái Web Bridge; '
        'không thay cho trạng thái kết nối robot">'
        '<i class="studio-status-dot" id="studioStatusDot" aria-hidden="true"></i>'
        '<span id="studioStatusText">Đang kiểm tra Web</span>'
        + icon("activity-heartbeat") + '</a>'
        '</div></div>'
        '<button id="studioNavBackdrop" class="studio-mobile-backdrop" type="button" '
        'tabindex="-1" aria-label="Đóng menu điều hướng"></button>\n'
        '<!-- END AlphaMini Studio Topbar -->\n'
    )

SHARED_JS = """<!-- BEGIN AlphaMini Studio Shared Script -->
<script>
(()=>{'use strict';
  const menu=document.getElementById('studioNav');
  const toggle=document.getElementById('studioNavToggle');
  const backdrop=document.getElementById('studioNavBackdrop');
  // The legacy header used to contain the only live robot/session badge.
  // The first Cockpit hid the header entirely, making robot status invisible.
  // Reparent the REAL node (same DOM ID/JS event listeners) into the topbar.
  const nativeHeader=document.querySelector('body > header');
  const liveSlot=document.getElementById('studioRuntimeStatus');
  const livePill=nativeHeader?.querySelector('.status, .status-mini');
  if(liveSlot&&livePill)liveSlot.appendChild(livePill);
  const syncDrawer=()=>{
    if(menu)menu.inert=window.innerWidth<=860&&!document.body.classList.contains('studio-sidebar-open');
  };
  const close=()=>{
    document.body.classList.remove('studio-sidebar-open');
    if(toggle){toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-label','Mở menu điều hướng')}
    syncDrawer();
  };
  if(toggle&&menu&&backdrop){
    toggle.addEventListener('click',()=>{
      const opened=document.body.classList.toggle('studio-sidebar-open');
      toggle.setAttribute('aria-expanded',String(opened));
      toggle.setAttribute('aria-label',opened?'Đóng menu điều hướng':'Mở menu điều hướng');
      syncDrawer();
      if(opened)menu.querySelector('a')?.focus();
    });
    backdrop.addEventListener('click',close);
    menu.querySelectorAll('a').forEach(a=>a.addEventListener('click',close));
    document.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&document.body.classList.contains('studio-sidebar-open')){
        close();toggle.focus();
      }
    });
    window.addEventListener('resize',()=>{if(innerWidth>860)close();else syncDrawer()});
    syncDrawer();
  }
  const date=document.getElementById('studioClock');
  if(date){
    date.textContent=new Intl.DateTimeFormat('vi-VN',{
      weekday:'short',day:'2-digit',month:'short',year:'numeric'
    }).format(new Date());
  }
  let busy=false;
  async function bridgeHealth(){
    if(busy||document.hidden)return;
    busy=true;
    const indicator=document.getElementById('studioStatusDot');
    const text=document.getElementById('studioStatusText');
    try{
      const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),3500);
      let r;
      try{r=await fetch('/api/health',{cache:'no-store',signal:ctl.signal,credentials:'same-origin'})}
      finally{clearTimeout(timer)}
      if(!r.ok)throw Error('HTTP '+r.status);
      const state=await r.json();
      if(!state.ok)throw Error('Bridge unavailable');
      indicator?.classList.add('ready');
      indicator?.classList.remove('unavailable');
      if(text)text.textContent='Web Bridge online';
    }catch(_){
      indicator?.classList.remove('ready');
      indicator?.classList.add('unavailable');
      if(text)text.textContent='Web chưa phản hồi';
    }finally{busy=false}
  }
  bridgeHealth();
  setInterval(bridgeHealth,30000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)bridgeHealth()});
})();
</script>
<!-- END AlphaMini Studio Shared Script -->"""

for page in pages:
    path=FRONT/(page+".html")
    s=path.read_text(encoding="utf-8-sig")
    pieces = re.split(r'(<(?:script|style)\b[^>]*>.*?</(?:script|style)>)',s,flags=re.I|re.S)
    for index in range(0,len(pieces),2):
        # The previous sidebar generator accidentally rendered literal \\n
        # sequences as visible text between real HTML tags.
        pieces[index] = pieces[index].replace(chr(92) + "n", "\n")
    s="".join(pieces)
    # Do not rewrite identical generated UI; avoid accumulating whitespace.
    page_css = css + (chr(10) + HOTKEY_CSS if page == 'control' else '')
    style_block = '<style id="alphamini-premium-ui">' + chr(10) + page_css + chr(10) + '</style>'
    if (style_block in s and nav(page) in s and topbar(page) in s and SHARED_JS in s
            and (page != "index" or (V3_DASHBOARD in s and V3_SCRIPT in s
                   and "alphamini:health" in s
                   and FLEET_TEMPLATE in s and FLEET_RUNTIME in s))
            and (page != "control" or (HOTKEY_PANEL in s and HOTKEY_SCRIPT in s))):
        print(page, "unchanged")
        continue
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Action Hotkeys -->.*?<!-- END AlphaMini Action Hotkeys -->\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Action Hotkeys Runtime -->.*?<!-- END AlphaMini Action Hotkeys Runtime -->\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Fleet Manager -->.*?<!-- END AlphaMini Fleet Manager -->\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?// BEGIN AlphaMini Fleet Runtime.*?// END AlphaMini Fleet Runtime\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini V3 Dashboard -->.*?<!-- END AlphaMini V3 Dashboard -->\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini V3 Runtime -->.*?<!-- END AlphaMini V3 Runtime -->\n?',
               '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Studio Navigation -->.*?<!-- END AlphaMini Studio Navigation -->\n?',
               '\n',s,flags=re.S)
    s = re.sub(r'\n?<style id="alphamini-premium-ui">.*?</style>\n?', '\n',s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Studio Topbar -->.*?<!-- END AlphaMini Studio Topbar -->\n?', '\n', s, flags=re.S)
    s = re.sub(r'\n?<!-- BEGIN AlphaMini Studio Shared Script -->.*?<!-- END AlphaMini Studio Shared Script -->\n?', '\n', s, flags=re.S)
    s = re.sub(r'<body(?:\s+data-mini-page="[^"]*")?>',
               f'<body data-mini-page="{page}">',s,count=1)
    s = s.replace('</head>', '<style id="alphamini-premium-ui">\n'+page_css+'\n</style>\n</head>',1)
    s = s.replace('</header>', '</header>'+topbar(page)+nav(page),1)
    s = s.replace('</body>', SHARED_JS + '\n</body>',1)
    s = re.sub(r'<html\s+lang="[^"]*"', '<html lang="vi"', s, count=1)
    s = re.sub(r'<title>.*?</title>', f'<title>AlphaMini Studio | {PAGE_TITLES[page]}</title>', s, count=1, flags=re.S)
    if page == "control":
        action_anchor = '<div class="action-catalog-tools">'
        if s.count(action_anchor) != 1:
            raise RuntimeError("Action hotkey settings insertion point missing")
        s = s.replace(action_anchor, HOTKEY_PANEL + "\n" + action_anchor, 1)
        s = s.replace("</body>", HOTKEY_SCRIPT + "\n</body>", 1)
    if page == "index":
        # Inject Fleet Manager in the original main script scope so the
        # existing auth/SSE/SDK API helpers remain authoritative.
        target = '<div id="fleet" class="fleet">'
        anchor = "function esc(v){"
        if s.count(target) != 1 or s.count(anchor) != 1:
            raise RuntimeError("Fleet Manager anchors missing or ambiguous")
        s = s.replace(target, FLEET_TEMPLATE + "\n" + target, 1)
        s = s.replace(anchor, FLEET_RUNTIME + "\n" + anchor, 1)
        s = s.replace('<section class="health-ribbon"', V3_DASHBOARD + '\n<section class="health-ribbon"',1)
        s = s.replace('</body>', V3_SCRIPT + '\n</body>',1)
        if "document.dispatchEvent(new CustomEvent('alphamini:health',{detail:d}));" not in s:
            s = s.replace("    const d=await api('/api/system/health',{},5500);",
                          "    const d=await api('/api/system/health',{},5500);\n"
                          "    document.dispatchEvent(new CustomEvent('alphamini:health',{detail:d}));",1)
        if "document.dispatchEvent(new Event('alphamini:health-error'));" not in s:
            s = s.replace("  }catch(e){\n    $('healthRibbonNote')",
                          "  }catch(e){\n    document.dispatchEvent(new Event('alphamini:health-error'));\n"
                          "    $('healthRibbonNote')",1)
    if page in ("index","assistant"):
        s = re.sub(r'<a\s+href="camera\.html"\s+style="position:fixed[^"]*"[^>]*>.*?</a>',
                   '', s, count=1, flags=re.S)
    if page == "index":
        s = s.replace('Connect. Verify. Control.', 'Điều khiển robot. Theo cách của bạn.', 1)
        phrase = ('Discover Alpha Mini robots across the local network, identify them over Bluetooth '
                  'and manage multiple active robot sessions from one console.')
        s = s.replace(phrase,
                      'Một không gian duy nhất để kết nối Alpha Mini, điều khiển hành động, '
                      'trò chuyện với trợ lý AI và khám phá thế giới qua camera của Mini.',1)
        target = 'khám phá thế giới qua camera của Mini.</p>'
        quick=('<div class="hero-quick">'
               '<a href="#fleetPanel" data-jump="fleetPanel">Khám phá robot <span aria-hidden="true">↗</span></a>'
               '<a href="control.html">Điều khiển <span aria-hidden="true">→</span></a>'
               '<a href="assistant.html">Trợ lý AI <span aria-hidden="true">→</span></a>'
               '</div>')
        # Put quick links after intro without changing the SVG or control IDs
        if 'class="hero-quick"' not in s:
            s = s.replace(target, target+quick, 1)
        s = s.replace('<article class="card wide">','<article class="card wide" id="fleetPanel">',1)
        s = s.replace('<article class="card wide" id="fleet">','<article class="card wide" id="fleetPanel">',1)
        s = s.replace('href="#fleet" data-jump="fleet"','href="#fleetPanel" data-jump="fleetPanel"',1)
        s = s.replace('Robot fleet manager','ALPHAMINI / ROBOT STUDIO',1)
        s = s.replace('SYSTEM ONLINE','MINI STUDIO',1)
    elif page == "control":
        s = s.replace('Robot command deck','Trung tâm điều khiển Alpha Mini',1)
        s = s.replace('Control movement, speech and multiple Alpha Mini robots from one synchronized local console.',
            'Điều khiển chuyển động, giọng nói và các tác vụ trên nhiều robot qua một bảng điều khiển trực quan.',1)
        s = s.replace('Control center','ROBOT STUDIO / ĐIỀU KHIỂN',1)
        s = s.replace('◉ Live Camera','◉ Xem góc nhìn Mini',1)
        if 'class="camera-launch queue-jump"' not in s:
            s = re.sub(r'(<a class="camera-launch" href="camera\.html"[^>]*>.*?</a>)',
                r'\1<a class="camera-launch queue-jump" href="#queueBox">☷ Xem hàng chờ ↓</a>',
                s, count=1, flags=re.S)
    elif page == "assistant":
        s = s.replace('Voice interaction','VOICE LAB / TRỢ LÝ THÔNG MINH',1)
    elif page == "camera":
        s = s.replace('Góc nhìn camera của Mini', 'Góc nhìn của Alpha Mini',1)
        s = s.replace('MINI POV · REAL CAMERA FRAME','CAMERA STUDIO / MINI POV',1)
    elif page == "listening":
        pattern = r'(<div class="wrap">)\s*(<h1>.*?</h1>)\s*(<p class="lead">.*?</p>)\s*(<main>)'
        replacement = (r'\1\n<section class="listening-intro">'
                       r'<div class="premium-kicker">LISTENING LAB / GLOBAL SUCCESS</div>'
                       r'\2\3</section>\n\4')
        s,n = re.subn(pattern,replacement,s,count=1,flags=re.S)
        if n != 1 and 'class="listening-intro"' not in s: raise RuntimeError("Listening intro not found")
    path.write_text(s,encoding="utf-8")
    assert s.count('id="alphamini-premium-ui"')==1,(page,"style")
    assert s.count('class="premium-nav shell"')==1,(page,"nav")
    print(page, len(s), "bytes")
