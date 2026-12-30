"""VAD speech accounting, trim and safe transcript gate (no real mic)."""
import unittest
from unittest.mock import patch
import numpy as np
from src.robot import multilingual_asr_service as asr


class VADFlowTests(unittest.TestCase):
    def test_unpadded_duration_and_single_context(self):
        audio=np.zeros(16000*5,dtype=np.float32)
        audio[32000:48000]=.12*np.sin(2*np.pi*220*np.arange(16000)/16000)
        with patch.object(asr,"get_speech_timestamps",return_value=[{"start":32000,"end":48000}]) as vad, patch.object(asr,"VOICE_FILTER_ENABLED",True), patch.object(asr,"ASR_PRESERVE_PAUSES",True), patch.object(asr,"VOICE_VAD_PAD_MS",500):
            output,stats,reason=asr._speech_only_preprocess(audio)
        self.assertFalse(reason)
        self.assertEqual(vad.call_args.kwargs["vad_options"].speech_pad_ms,0)
        self.assertEqual(stats["speech_ms"],1000)
        self.assertEqual(stats["filtered_seconds"],2)
        self.assertEqual(stats["vad_end_gap_ms"],2000)
        self.assertEqual(len(output),32000)

    def test_pad_never_counts_for_false_speech(self):
        audio=(.09*np.sin(2*np.pi*220*np.arange(80000)/16000)).astype(np.float32)
        with patch.object(asr,"get_speech_timestamps",return_value=[{"start":32000,"end":32800}]), patch.object(asr,"VOICE_FILTER_ENABLED",True):
            _,stats,reason=asr._speech_only_preprocess(audio)
        self.assertEqual(stats["speech_ms"],50)
        self.assertIn("speech too short",reason)

    def test_foreign_script_and_replacement_character_never_enter_vi_en_chat(self):
        for text in ("ლ"*21+"�", "hello ლ", "�"):
            self.assertIn("unsupported script",asr._transcript_quality_reason(text))
        for text in ("What's your name?", "Cho em hỏi từ bike nghĩa là gì?", "Đồng Nai", "2"):
            self.assertFalse(asr._transcript_quality_reason(text))

    def test_end_gap_distinguishes_live_capture_cutoff(self):
        audio=(.10*np.sin(2*np.pi*220*np.arange(80000)/16000)).astype(np.float32)
        with patch.object(asr,"get_speech_timestamps",return_value=[{"start":64000,"end":79520}]), patch.object(asr,"VOICE_FILTER_ENABLED",True):
            _,stats,reason=asr._speech_only_preprocess(audio)
        self.assertFalse(reason)
        self.assertEqual(stats["vad_end_gap_ms"],30)


if __name__=="__main__":
    unittest.main()
