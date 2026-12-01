"""Safe checks for AlphaMini volume readback; never changes robot loudness."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "workers"))
from robot_volume_probe import make_probe_script, normalized_status


class VolumeReadingTests(unittest.TestCase):
    def test_robot_probe_compiles(self):
        script = make_probe_script("http://192.168.52.15:8890/volume/test")
        self.assertTrue(script.startswith(b"CALLBACK_URL"))
        compile(script, "robot_readonly_probe.py", "exec")
        self.assertIn(b"dumpsys", script)
        self.assertNotIn(b"setStreamVolume", script)

    def test_android_step_conversion(self):
        status = normalized_status(
            {"ok": True, "min_step": 0, "max_step": 15, "step": 7, "muted": False}
        )
        self.assertTrue(status["verified"])
        self.assertEqual(status["volume"], 47)
        self.assertEqual(status["raw_volume"], 7)
        self.assertEqual(status["max_volume"], 15)

    def test_min_and_max(self):
        for step, pct in ((0, 0), (15, 100)):
            status = normalized_status(
                {"ok": True, "min_step": 0, "max_step": 15, "step": step}
            )
            self.assertEqual(status["volume"], pct)

    def test_muted(self):
        status = normalized_status(
            {"ok": True, "min_step": 0, "max_step": 15, "step": 10, "muted": True}
        )
        self.assertEqual(status["volume"], 0)
        self.assertEqual(status["raw_volume"], 10)

    def test_bad_ranges_do_not_fake_percentage(self):
        for bad in (
            {"ok": False, "error": "Android volume not accessible"},
            {"ok": True, "min_step": 0, "max_step": 0, "step": 0},
            {"ok": True, "min_step": 0, "max_step": 15, "step": 16},
        ):
            with self.assertRaises(ValueError):
                normalized_status(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
