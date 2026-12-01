"""Enterprise V3 UI — API-independent contract and read-only rendering tests.

Exercises actual HTML shipped to Windows Portable and the isolated dashboard JS
with a small DOM stub, never connects to hardware or modifies user sessions.
"""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT=Path(__file__).resolve().parents[2]
FRONT=ROOT/"frontend"
PAGES=("index","control","assistant","camera","listening","system")


class IDs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
        self.scripts=0
        self.title=None
        self.is_title=False
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if "id" in d:self.ids.append(d["id"])
        if tag=="title":self.is_title=True
        if tag=="script":self.scripts+=1
    def handle_endtag(self,tag):
        if tag=="title":self.is_title=False
    def handle_data(self,data):
        if self.is_title:self.title=data


class UIv3(unittest.TestCase):
    def test_all_pages_share_language_title_system_and_dntu_solid_theme(self):
        for page in PAGES:
            text=(FRONT/(page+".html")).read_text(encoding="utf-8")
            dom=IDs();dom.feed(text)
            with self.subTest(page=page):
                self.assertIn('lang="vi"',text)
                self.assertTrue((dom.title or "").startswith("AlphaMini Studio | "))
                self.assertEqual(dom.ids.count("studioNav"),1)
                self.assertEqual(dom.ids.count("studioStatusDot"),1)
                self.assertEqual(dom.ids.count("studioRuntimeStatus"),1)
                self.assertIn("AlphaMini Studio — Enterprise V3",text)
                self.assertIn("#AB1F24",text)
                self.assertIn("#36348E",text)
                self.assertNotIn("[[icon:",text)
                self.assertNotIn("gradient(",text.lower())
                duplicates=[name for name in set(dom.ids) if dom.ids.count(name)>1]
                self.assertFalse(duplicates,duplicates)

    def test_live_index_command_center_has_real_verified_counters(self):
        text=(FRONT/"index.html").read_text(encoding="utf-8")
        ids=IDs();ids.feed(text)
        expected=[
            "v3CommandCenter","v3OpsTitle","v3Connected","v3Detected","v3Services",
            "v3Issues","v3ConnectedNote","v3IssuesNote","v3FleetLive",
            "v3FleetSummary","v3ServiceList","v3SystemBadge","v3Refresh",
            "v3LastUpdate","v3StateNotice","v3WorkflowsTitle","fleetPanel",
        ]
        for name in expected:
            self.assertEqual(ids.ids.count(name),1,name)
        self.assertEqual(text.count('<!-- BEGIN AlphaMini V3 Dashboard -->'),1)
        self.assertEqual(text.count('<!-- END AlphaMini V3 Dashboard -->'),1)
        self.assertEqual(text.count('id="alphamini-v3-dashboard-js"'),1)
        self.assertIn("CustomEvent('alphamini:health',{detail:d})",text)
        self.assertIn("new Event('alphamini:health-error')",text)
        self.assertEqual(text.count("document.dispatchEvent(new CustomEvent('alphamini:health',{detail:d}));"),1)
        self.assertEqual(text.count("document.dispatchEvent(new Event('alphamini:health-error'));"),1)
        for target in ("control.html","assistant.html","camera.html","listening.html"):
            self.assertIn('href="'+target+'" class="v3-shortcut"',text)

    def test_readonly_api_and_safe_labels(self):
        code=(FRONT/"v3-dashboard.js").read_text(encoding="utf-8")
        for phrase in (
            "document.createElement", "textContent", "document.addEventListener",
            "window.refreshQuickHealth", "robot.connected",
        ):
            self.assertIn(phrase,code)
        for forbidden in (".innerHTML", "POST", "connect-ip", "RobotAction",
                          "TakePicture", "localStorage", "new Audio("):
            self.assertNotIn(forbidden,code)

    def test_dashboard_v3_components_are_single_source(self):
        source=(ROOT/"tools"/"apply_premium_ui.py").read_text(encoding="utf-8")
        self.assertIn('v3-dashboard.html',source)
        self.assertIn('v3-dashboard.js',source)
        self.assertIn('ui-v3.css',source)
        self.assertIn('V3_DASHBOARD',source)
        self.assertIn('V3_SCRIPT',source)
        self.assertIn('alphamini:health-error',source)
        css=(FRONT/"ui-v3.css").read_text(encoding="utf-8")
        for key in (".v3-metrics",".v3-ops-columns",".v3-fleet-live",
                    ".v3-shortcut-grid",".v3-service-row",
                    "@media(max-width:620px)","prefers-reduced-motion"):
            self.assertIn(key,css)

    def test_v3_script_can_render_live_and_empty_with_real_dom_api(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node not available")
        harness=r"""
const fs=require('fs');
const vm=require('vm');
const assert=require('assert');
const nodes=new Map(),events={};
function element(tag='div'){
  const x={
    tagName:tag,children:[],textContent:'',className:'',id:'',
    append(...items){this.children.push(...items)},
    replaceChildren(...items){this.children=[...items]},
    replaceWith(item){nodes.delete(this.id);nodes.set(item.id,item)},
    setAttribute(name,value){this.attributes??={};this.attributes[name]=value},
    addEventListener(kind,handler){this.listeners??={};this.listeners[kind]=handler},
  };
  return x;
}
const ids=%IDS%;
for(const id of ids){let x=element();x.id=id;nodes.set(id,x)}
global.Node={TEXT_NODE:3};
global.document={
  getElementById(id){return nodes.get(id)||null},
  createElement(tag){return element(tag)},
  addEventListener(name,fn){events[name]=fn},
};
global.window={refreshQuickHealth:async()=>{}};
global.console=console;
vm.runInThisContext(fs.readFileSync(process.argv[2],'utf8'));
const payload={ok:true,overall:'ready',timestamp:'2026-11-03T08:00:00Z',
  summary:{connected_robots:1,detected_robots:2,ready:4,degraded:0},
  robots:[{name:'Mini 1',connected:true},{name:'<b>NOT HTML</b>',connected:false}],
  components:[
    {id:'bridge',state:'ready',detail:'Bridge đã phản hồi'},
    {id:'worker',state:'ready',detail:'SDK đã phản hồi'},
    {id:'ble',state:'ready',detail:'BLE đã phản hồi'},
    {id:'asr',state:'ready',detail:'Whisper đã phản hồi'},
    {id:'camera',state:'standby',detail:'Chưa có frame thật'},
    {id:'listening',state:'ready',detail:'5 file mẫu'},
  ]};
events['alphamini:health']({detail:payload});
assert.equal(nodes.get('v3Connected').textContent,'1');
assert.equal(nodes.get('v3Detected').textContent,'2');
assert.equal(nodes.get('v3Services').textContent,'4');
assert.equal(nodes.get('v3Issues').textContent,'0');
assert.equal(nodes.get('v3FleetLive').children.length,2);
assert.equal(nodes.get('v3ServiceList').children.length,6);
const row=nodes.get('v3FleetLive').children[1];
const renderedName=row.children[1].children[0].textContent;
assert.equal(renderedName,'<b>NOT HTML</b>'); // rendered via textContent only
events['alphamini:health-error']();
assert.equal(nodes.get('v3Connected').textContent,'1'); // stale data shown with warning
events['alphamini:health']({detail:{
  ...payload,overall:'standby',
  summary:{connected_robots:0,detected_robots:0,ready:3,degraded:1},
  robots:[],
}});
assert.equal(nodes.get('v3Connected').textContent,'0');
assert.equal(nodes.get('v3FleetLive').children.length,1);
assert.equal(nodes.get('v3Issues').textContent,'1');
console.log('V3_DOM_RENDER_PASS');
"""
        ids=["v3CommandCenter","v3Connected","v3Detected","v3Services","v3Issues",
             "v3ConnectedNote","v3IssuesNote","v3FleetLive","v3FleetSummary",
             "v3ServiceList","v3SystemBadge","v3Refresh","v3LastUpdate","v3StateNotice"]
        import json
        text=harness.replace("%IDS%",json.dumps(ids))
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"v3-test.js"
            file.write_text(text,encoding="utf-8")
            proc=subprocess.run([node,str(file),str(FRONT/"v3-dashboard.js")],
                                capture_output=True,text=True,timeout=20)
        self.assertEqual(proc.returncode,0,proc.stderr[:2000])
        self.assertIn("V3_DOM_RENDER_PASS",proc.stdout)

    def test_ui_v3_source_js_parses(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node not available")
        proc=subprocess.run([node,"--check",str(FRONT/"v3-dashboard.js")],
                            capture_output=True,text=True,timeout=15)
        self.assertEqual(proc.returncode,0,proc.stderr)

if __name__=="__main__":
    unittest.main(verbosity=2)
