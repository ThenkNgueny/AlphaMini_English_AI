"""Mock tests: Android 7 read-only Binder STREAM_MUSIC, no robot side effects."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "workers"))
from robot_volume_probe import make_probe_script, normalized_status


class Proc:
    returncode = 0
    def __init__(self, stdout):
        self.stdout = stdout.encode("utf-8")


class VolumeRealtimeProbeTests(unittest.TestCase):
    def _run_robot_probe(self, handler):
        received = []
        calls = []
        def fake_run(cmd, capture_output=True, timeout=7):
            calls.append(cmd)
            return Proc(handler(cmd))
        def fake_post(req, timeout=8):
            received.append(json.loads(req.data))
            class Response:
                def read(self): return b"OK"
            return Response()
        with patch("subprocess.run", side_effect=fake_run):
            with patch("urllib.request.urlopen", side_effect=fake_post):
                exec(compile(make_probe_script("http://127.0.0.1:8890/volume/token"),
                             "readonly_probe.py", "exec"), {})
        self.assertEqual(len(received), 1)
        return received[0], calls

    def test_android7_binder_reads_real_step_without_setting_volume(self):
        values={8:9,9:0,10:15}
        def handler(cmd):
            if cmd[0]=='/system/bin/getprop':return "24\n"
            self.assertEqual(cmd[:3],['/system/bin/service','call','audio'])
            self.assertEqual(cmd[-2:],['i32','3'])
            return "Result: Parcel(00000000 %08x   '........')\n" % values[int(cmd[3])]
        result,calls=self._run_robot_probe(handler)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["source"],"android7-binder-iaudioservice")
        self.assertEqual(normalized_status(result)["volume"],60)
        self.assertEqual([int(x[3]) for x in calls[1:]],[8,9,10])
        for call in calls:
            self.assertNotIn("set", " ".join(call).lower())

    def test_reject_binder_remote_exception(self):
        def handler(cmd):
            if cmd[0]=='/system/bin/getprop':return "24"
            return "Result: Parcel(ffffffff 00000000)"
        result,_=self._run_robot_probe(handler)
        self.assertFalse(result["ok"])
        with self.assertRaises(ValueError):
            normalized_status(result)

    def test_android7_mutes_at_zero(self):
        def handler(cmd):
            if cmd[0]=='/system/bin/getprop':return "25"
            values={8:0,9:0,10:15}
            return "Result: Parcel(00000000 %08x)" % values[int(cmd[3])]
        result,_=self._run_robot_probe(handler)
        self.assertEqual(normalized_status(result)["volume"],0)

    def test_dumpsys_fallback_parses_speaker_not_default(self):
        output="""- STREAM_VOICE_CALL:
   Min: 0
   Max: 5
- STREAM_MUSIC:
   Muted: false
   Min: 0
   Max: 15
   Current: 40000000 (default): 7, 2 (speaker): 9
- STREAM_ALARM:
   Max: 7
"""
        def handler(cmd):
            if cmd[0]=='/system/bin/getprop':return "26"
            self.assertEqual(cmd, ['/system/bin/dumpsys','audio'])
            return output
        result,_=self._run_robot_probe(handler)
        self.assertTrue(result["ok"],result["error"])
        self.assertEqual(result["step"],9)
        self.assertEqual(normalized_status(result)["volume"],60)

    def test_dumpsys_security_error_is_not_faked(self):
        def handler(cmd):
            if cmd[0]=='/system/bin/getprop':return "23"
            return "Security exception: AudioService denied permission.DUMP"
        result,_=self._run_robot_probe(handler)
        self.assertFalse(result["ok"])
        with self.assertRaises(ValueError):
            normalized_status(result)


if __name__ == "__main__":
    unittest.main()
