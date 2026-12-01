from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]

class ProjectStructureSmokeTests(unittest.TestCase):
    def test_required_active_files_exist(self):
        required = [
            'backend/bridge.py',
            'backend/multilingual_asr_service.py',
            'backend/workers/windows_alpha_worker.py',
            'backend/workers/ble_bridge_windows.py',
            'frontend/index.html', 'frontend/control.html',
            'frontend/assistant.html', 'frontend/camera.html',
            'scripts/start.ps1',
        ]
        for rel in required:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_no_snapshots_in_active_source(self):
        for folder in ['backend','frontend','scripts','config','sdk']:
            for p in (ROOT/folder).rglob('*'):
                if not p.is_file():
                    continue
                name=p.name.lower()
                self.assertNotRegex(name, r'(^|[._-])pre([._-]|$)|\.bak$', str(p))

    def test_runtime_contains_no_source_scripts(self):
        forbidden={'.py','.js','.ps1'}
        offenders=[p.name for p in (ROOT/'runtime').glob('*') if p.is_file() and p.suffix.lower() in forbidden]
        self.assertEqual([], offenders)

    def test_manual_connection_defaults(self):
        start=(ROOT/'scripts/start.ps1').read_text(encoding='utf-8')
        self.assertNotIn("ALPHA_AUTO_CONNECT = 'true'", start)
        self.assertNotIn("ALPHA_AUTO_RECONNECT = 'true'", start)
        self.assertNotIn("ALPHA_MINI_AUTO_RECONNECT = 'true'", start)
        worker=(ROOT/'backend/workers/windows_alpha_worker.py').read_text(encoding='utf-8')
        self.assertIn('ALPHA_AUTO_CONNECT", "false"', worker)
        self.assertIn('ALPHA_AUTO_RECONNECT", "false"', worker)
        runtime_connects=[line for line in worker.splitlines() if 'sdk.connect(' in line and not line.lstrip().startswith('#')]
        self.assertEqual(1, len(runtime_connects), runtime_connects)

    def test_live_camera_never_uses_take_picture(self):
        worker=(ROOT/'backend/workers/windows_alpha_worker.py').read_text(encoding='utf-8')
        start=worker.index('if path == "/api/camera/start":')
        stop=worker.index('if path == "/api/camera/stop":', start)
        live_start=worker[start:stop]
        self.assertIn('_camera_start_stream()', live_start)
        self.assertNotIn('_camera_snapshot_request()', live_start)
        self.assertNotIn('"request_command": 9', live_start)
        self.assertIn('"take_picture_disabled": True', live_start)
        self.assertIn('"source_mode": "sauron-template-preview"', live_start)
        mjpeg=worker.index('if path == "/api/camera/mjpeg":')
        metrics=worker.index('if path == "/api/metrics":', mjpeg)
        live_mjpeg=worker[mjpeg:metrics]
        self.assertNotIn('_camera_start_stream()', live_mjpeg)

    def test_frontend_has_no_common_mojibake(self):
        markers=['HÃ','Ä','áº','á»','ðŸ','â€','â†','Æ°','\ufffd']
        for p in (ROOT/'frontend').glob('*.html'):
            text=p.read_text(encoding='utf-8')
            bad=[m for m in markers if m in text]
            self.assertFalse(bad, f'{p.name}: {bad}')

if __name__ == '__main__':
    unittest.main(verbosity=2)
