"""Regression: one short spoken number in a long Alpha Mini recording must survive VAD."""
import unittest
from unittest.mock import patch

import numpy as np

from src.robot import multilingual_asr_service as asr


class ShortDigitVadTests(unittest.TestCase):
    def test_spoken_250ms_digit_in_twelve_second_capture(self):
        rate = 16000
        audio = np.zeros(rate * 12, dtype=np.float32)
        start = rate
        end = start + rate // 4
        t = np.arange(end - start, dtype=np.float32) / rate
        audio[start:end] = 0.10 * np.sin(2 * np.pi * 220 * t)
        # Confirmed by VAD, but short relative to the capture window:
        # 250 ms / 12 s = 0.0208 < the old 0.045 ratio threshold.
        with patch.object(asr, "get_speech_timestamps",
                          return_value=[{"start": start, "end": end}]), \
             patch.object(asr, "VOICE_FILTER_ENABLED", True):
            processed, stats, reason = asr._speech_only_preprocess(audio)
        self.assertEqual(reason, "", stats)
        self.assertLess(stats["speech_ratio"], 0.045)
        self.assertGreaterEqual(stats["speech_ratio"], stats["min_speech_ratio_applied"])
        self.assertGreaterEqual(stats["speech_ms"], 200)
        self.assertGreater(processed.size, 0)

    def test_true_silence_stays_rejected(self):
        with patch.object(asr, "VOICE_FILTER_ENABLED", True):
            processed, stats, reason = asr._speech_only_preprocess(
                np.zeros(16000 * 12, dtype=np.float32)
            )
        self.assertIn("energy floor", reason)


if __name__ == "__main__":
    unittest.main()
