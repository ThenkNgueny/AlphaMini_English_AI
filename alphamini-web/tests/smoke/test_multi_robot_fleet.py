"""Regression checks for actual many-AlphaMini discovery, selection and SDK actions.

No robots are controlled. The Node behavior harness uses a fake authenticated
Bridge API with four distinct online robots and one offline candidate.
"""
from __future__ import annotations
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
FRONT=ROOT/"frontend"
PAGE=FRONT/"index.html"
RUNTIME=FRONT/"fleet-manager.js"


class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
    def handle_starttag(self,tag,attrs):
        ident=dict(attrs).get("id")
        if ident:self.ids.append(ident)


class MultiRobotFleetTests(unittest.TestCase):
    def test_fleet_manager_is_visible_with_usable_controls(self):
        src=PAGE.read_text(encoding="utf-8")
        doc=Markup();doc.feed(src)
        for name in (
            "fleetPanel","fleet","selectedCount","connectSelected",
            "disconnectSelected","selectAll","clear","wifiScan",
            "fleetSearch","fleetFilterGroup","fleetVisibleCount",
            "fleetConnectedCount","fleetAvailableCount",
            "fleetProgressWrap","fleetProgress","fleetProgressCount",
            "fleetOperationStatus","fleetLastSync","fleetBatchResult"
        ):
            with self.subTest(name=name):
                self.assertEqual(doc.ids.count(name),1,name)
        self.assertEqual(src.count("<!-- BEGIN AlphaMini Fleet Manager -->"),1)
        self.assertEqual(src.count("// BEGIN AlphaMini Fleet Runtime"),1)
        self.assertEqual(src.count("// END AlphaMini Fleet Runtime"),1)
        self.assertIn("kết nối đồng thời",src)
        self.assertIn("Chưa kết nối",src)
        self.assertIn('type="search"',src)
        self.assertIn('aria-pressed="true"',src)
        self.assertIn('aria-live="polite"',src)

    def test_real_parallel_backend_commands_are_bounded_and_verified(self):
        js=RUNTIME.read_text(encoding="utf-8")
        self.assertIn("const fleetOperationConcurrency = 2;",js)
        self.assertIn("async function bulk(connect)",js)
        self.assertIn("await Promise.all(",js)
        self.assertNotIn("Promise.allSettled",js)
        self.assertIn("response.connected!==true",js)
        self.assertIn("response.ok!==true",js)
        self.assertIn('selectedIds.delete(id)',js)
        self.assertIn('selectedIds.add(id)',js)
        self.assertIn('fleetOp.progress.failed++',js)
        self.assertIn('robot_id',js)
        self.assertIn('"/api/robots/connect-ip"',js)
        self.assertIn('"/api/robots/"+segment+"/"+command',js)
        self.assertNotIn(".innerHTML",js)
        self.assertIn("window.confirm",js)

    def test_offline_robots_and_duplicate_ip_excluded(self):
        markup=PAGE.read_text(encoding="utf-8")
        self.assertIn("function isOnlineFleetRobot(r)",markup)
        self.assertIn("if(health==='OFFLINE'",markup)
        self.assertIn("r.online===false",markup)
        js=RUNTIME.read_text(encoding="utf-8")
        self.assertIn("const byIp = new Map()",js)
        self.assertIn('fleetCanonical([...server,...cached])',js)
        self.assertIn("fleetScanCacheMs = 75000",js)
        self.assertIn("fleetVisibleRows()",js)
        self.assertIn("fleetOp.filter",js)

    def test_fleet_css_responsive_dntu_without_gradients(self):
        css=(FRONT/"fleet-manager.css").read_text(encoding="utf-8")
        for text in (
            '#AB1F24','#36348E',
            '#fleetPanel','#fleet .robot',
            '.fleet-v4-toolbar','.fleet-v4-filter-btn.active',
            '.fleet-v4-progress-wrap','@media(max-width:860px)',
            '@media(max-width:580px)','prefers-reduced-motion'
        ):
            self.assertIn(text,css)
        self.assertNotIn("gradient(",css)
        self.assertIn("fleet-manager.css",(ROOT/"tools"/"apply_premium_ui.py").read_text(encoding="utf-8"))

    def test_file_generator_is_source_of_truth(self):
        source=(ROOT/"tools"/"apply_premium_ui.py").read_text(encoding="utf-8")
        self.assertIn('FLEET_TEMPLATE =',source)
        self.assertIn('FLEET_RUNTIME =',source)
        self.assertIn('fleet-template.html',source)
        self.assertIn('fleet-manager.js',source)
        self.assertIn('fleet-manager.css',source)
        self.assertIn("Fleet Manager anchors missing",source)
        self.assertIn('FLEET_TEMPLATE in s and FLEET_RUNTIME in s',source)

    def test_node_behavior_without_touching_robot(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node.js optional")
        path=ROOT/"tests"/"smoke"/"test_multi_robot_fleet_node.js"
        proc=subprocess.run([node,str(path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(proc.returncode,0,proc.stderr[-2200:])
        self.assertIn("MULTI_ROBOT_FLEET_BEHAVIOR_PASS",proc.stdout)
        self.assertIn("maxConcurrent: 2",proc.stdout)

    def test_fleet_runtime_js_valid(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node.js optional")
        proc=subprocess.run([node,"--check",str(RUNTIME)],capture_output=True,text=True,timeout=15)
        self.assertEqual(proc.returncode,0,proc.stderr)

    def test_generator_idempotent_after_fleet_injection(self):
        pages=("index","control","assistant","camera","listening","system")
        before={name:(FRONT/(name+".html")).read_bytes() for name in pages}
        proc=subprocess.run([sys.executable,str(ROOT/"tools"/"apply_premium_ui.py")],
                            capture_output=True,text=True,timeout=30)
        self.assertEqual(proc.returncode,0,proc.stderr[-2000:])
        for name in pages:
            with self.subTest(name=name):
                self.assertEqual((FRONT/(name+".html")).read_bytes(),before[name])

if __name__=="__main__":
    unittest.main(verbosity=2)
