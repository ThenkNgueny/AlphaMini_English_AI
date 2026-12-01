"""DNTU-inspired UI regression tests on six portable HTML pages.

These assertions catch the actual previous regression: the generator emitted
literal backslash-n characters into the sidebar and hid the live session
status after replacing the legacy header. No robot or browser session needed.
"""
from __future__ import annotations
import math
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT=Path(__file__).resolve().parents[2]
PAGES=("index","control","assistant","camera","listening","system")
FRONT=ROOT/"frontend"


class Markup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids=[]
        self.raw_visible=[]
        self.in_block=None
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if "id" in d:self.ids.append(d["id"])
        if tag in {"style","script"}:self.in_block=tag
    def handle_endtag(self,tag):
        if tag==self.in_block:self.in_block=None
    def handle_data(self,data):
        if self.in_block is None:
            self.raw_visible.append(data)


def contrast(hex_fg,hex_bg="#ffffff"):
    def rgb(hex_color):
        values=[int(hex_color[i:i+2],16)/255 for i in (1,3,5)]
        return [v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4 for v in values]
    def luminance(hex_color):
        r,g,b=rgb(hex_color)
        return .2126*r+.7152*g+.0722*b
    a,b=sorted([luminance(hex_fg),luminance(hex_bg)],reverse=True)
    return (a+.05)/(b+.05)


class DNTUUIRegressionTests(unittest.TestCase):
    def test_reference_brand_red_blue_and_contrast(self):
        theme=(FRONT/"dntu-theme.css").read_text(encoding="utf-8")
        # These are DNTU website CSS colors, not copied university artwork.
        for color in ("#AB1F24","#911C24","#36348E"):
            self.assertIn(color,theme)
            self.assertGreaterEqual(contrast(color),4.5,color)
        self.assertIn("max-width:860px",theme)
        self.assertIn("max-width:560px",theme)

    def test_no_literal_backslash_newline_is_rendered(self):
        for page in PAGES:
            src=(FRONT/(page+".html")).read_text(encoding="utf-8")
            dom=Markup();dom.feed(src)
            text="".join(dom.raw_visible)
            with self.subTest(page=page):
                # Old nav() emitted visible '\\n' text nodes on every page.
                self.assertNotIn(chr(92)+"n",text)
                self.assertNotIn('\\\\n',text)
                self.assertEqual(dom.ids.count("studioNav"),1)
                self.assertEqual(dom.ids.count("studioNavToggle"),1)
                self.assertEqual(dom.ids.count("studioRuntimeStatus"),1)
                self.assertLess(src.index('id="studioRuntimeStatus"'), src.index('class="studio-topbar-right"'))
                self.assertEqual(dom.ids.count("studioStatusDot"),1)
                self.assertEqual(dom.ids.count("studioNavBackdrop"),1)

    def test_live_robot_status_is_preserved_after_relayout(self):
        generator=(ROOT/"tools"/"apply_premium_ui.py").read_text(encoding="utf-8")
        self.assertIn("nativeHeader?.querySelector('.status, .status-mini')",generator)
        self.assertIn("liveSlot.appendChild(livePill)",generator)
        self.assertIn("studioRuntimeStatus",generator)
        self.assertIn("menu.inert=",generator)
        self.assertIn("toggle.focus()",generator)
        theme=(FRONT/"dntu-theme.css").read_text(encoding="utf-8")
        self.assertIn(".studio-runtime-status .status",theme)
        # Dynamic status DOM IDs still exist as originals; do not clone them.
        for page in ("index","control","assistant"):
            dom=Markup()
            dom.feed((FRONT/(page+".html")).read_text(encoding="utf-8"))
            self.assertEqual(dom.ids.count("status"),1,page)
            self.assertEqual(dom.ids.count("dot"),1,page)
        dom=Markup()
        dom.feed((FRONT/"system.html").read_text(encoding="utf-8"))
        self.assertEqual(dom.ids.count("connectionStatus"),1)

    def test_preserves_original_control_ids(self):
        # The design generator should not delete controls or rename robot
        # element IDs relied upon by the original in-page JavaScript.
        expected={
          "index":("fleetPanel","healthRibbonNote"),
          "control":("queueBox",),
          "assistant":("asrLanguage","asrLessonMode","asrVocabulary","assistantState"),
          "camera":("frame","liveBadge","robot","retry","stop"),
          "listening":("tracks","preview","robot","volume","play","stop"),
          "system":("serviceList","healthRefresh","robotList"),
        }
        for page,ids in expected.items():
            dom=Markup()
            dom.feed((FRONT/(page+".html")).read_text(encoding="utf-8"))
            with self.subTest(page=page):
                for name in ids:
                    self.assertEqual(dom.ids.count(name),1,name)

    def test_nav_six_working_pages_and_local_assets(self):
        for page in PAGES:
            src=(FRONT/(page+".html")).read_text(encoding="utf-8")
            with self.subTest(page=page):
                self.assertEqual(src.count('class="studio-topbar"'),1)
                self.assertEqual(src.count('class="premium-nav shell"'),1)
                self.assertEqual(src.count('id="alphamini-premium-ui"'),1)
                self.assertIn("dntu-red:#AB1F24",src)
                self.assertIn('studio-sidebar-open',src)
                self.assertNotIn('https://cdn.',src)
                for dst in PAGES:
                    self.assertIn('href="'+dst+'.html"',src)

    def test_js_syntax_no_new_globals(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node optional")
        with tempfile.TemporaryDirectory() as work:
            for page in PAGES:
                html=(FRONT/(page+".html")).read_text(encoding="utf-8")
                scripts=re.findall(r"<script[^>]*>(.*?)</script\s*>",html,re.S|re.I)
                self.assertTrue(scripts,page)
                for i,script in enumerate(scripts):
                    path=Path(work)/(page+f"-{i}.js")
                    path.write_text(script,encoding="utf-8")
                    p=subprocess.run([node,"--check",str(path)],capture_output=True,text=True,timeout=15)
                    self.assertEqual(p.returncode,0, f"{page} script {i}: {p.stderr[:350]}")

    def test_strictly_solid_dntu_palette_no_css_gradients(self):
        import re
        pattern = re.compile("gradient" + chr(92) + "(" , re.I)
        for filename in ("premium.css", "cockpit.css", "dntu-theme.css"):
            css = (FRONT / filename).read_text(encoding="utf-8")
            with self.subTest(source=filename):
                self.assertNotRegex(css, pattern)
        for page in PAGES:
            src = (FRONT / (page + ".html")).read_text(encoding="utf-8")
            with self.subTest(page=page):
                self.assertNotRegex(src, pattern)
                self.assertIn("DNTU SOLID DESIGN / FINISHING SYSTEM", src)
        css = (FRONT / "dntu-theme.css").read_text(encoding="utf-8")
        for required in (
            "background:#AB1F24!important", "background:#911C24!important",
            "background:#36348E!important",
            "body[data-mini-page] .studio-topbar::after",
            "body[data-mini-page] .health-stat:nth-child(even)",
            "body[data-mini-page] .premium-nav a.active",
        ):
            self.assertIn(required, css)

    def test_enterprise_workspace_brand_hierarchy_and_single_navigation(self):
        enterprise = (FRONT / "enterprise.css").read_text(encoding="utf-8")
        self.assertNotIn("gradient(", enterprise)
        for marker in (
            "background: #fff!important", "background:var(--ew-red)!important",
            "background:var(--ew-blue)!important", "padding-left:248px!important",
            ".studio-topbar", ".premium-nav a.active",
            '.hero-quick a:first-child',
            ".health-ribbon",
            "@media(max-width:860px)", "@media(max-width:560px)",
            "prefers-reduced-motion",
        ):
            self.assertIn(marker, enterprise)
        generator = (ROOT / "tools" / "apply_premium_ui.py").read_text(encoding="utf-8")
        self.assertIn('(FRONT / "enterprise.css").read_text', generator)
        for page in PAGES:
            source = (FRONT / (page + ".html")).read_text(encoding="utf-8")
            with self.subTest(page=page):
                self.assertIn("DNTU Enterprise Workspace", source)
                self.assertIn("ROBOTICS WORKSPACE", source)
                self.assertIn('class="premium-nav shell"', source)
                self.assertEqual(source.count('id="studioRuntimeStatus"'),1)
                self.assertEqual(source.count('id="studioNavToggle"'),1)
                self.assertNotIn("gradient(", source)

    def test_generator_repeatable_offline(self):
        # Run a second time and prove no source file changed — the generator
        # must not add another nav, another topbar or visible escaped chars.
        py=ROOT/"tools"/"apply_premium_ui.py"
        hashes_before={page:(FRONT/(page+".html")).read_bytes() for page in PAGES}
        import sys
        p=subprocess.run([sys.executable,str(py)],capture_output=True,text=True,timeout=20)
        self.assertEqual(p.returncode,0,p.stderr)
        for page in PAGES:
            self.assertEqual((FRONT/(page+".html")).read_bytes(),hashes_before[page])

if __name__=="__main__":
    unittest.main(verbosity=2)
