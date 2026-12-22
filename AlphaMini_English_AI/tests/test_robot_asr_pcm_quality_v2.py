"""Robot PCM quality / decoder regression (run under the local ASR venv).

Run:
  .runtime/robot/.asr-venv/Scripts/python.exe tests/test_robot_asr_pcm_quality_v2.py
This suite uses only generated signals and mocked decoder outputs; no mic recording.
"""
from __future__ import annotations

import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from src.robot import multilingual_asr_service as asr


class ASRRobotPCMQualityTests(unittest.TestCase):
    def test_fir_suppresses_alias_noise_without_losing_speech(self):
        n=32000*3
        times=np.arange(n)/32000.0
        voice=np.sin(2*np.pi*2000*times).astype(np.float32)
        hiss=np.sin(2*np.pi*12000*times).astype(np.float32)
        before=hiss.reshape(-1,2).mean(axis=1)
        voice_filtered=asr._resample_robot_pcm_32k_to_16k(voice)
        hiss_filtered=asr._resample_robot_pcm_32k_to_16k(hiss)
        rms=lambda arr:float(np.sqrt(np.mean(arr[500:-500]**2)))
        self.assertEqual(voice_filtered.size,n//2)
        self.assertGreater(rms(voice_filtered)/rms(voice),0.9)
        self.assertLess(rms(hiss_filtered)/rms(before),0.1)

    def test_fast_wake_keeps_normal_question_accuracy_beam(self):
        wave=(np.sin(np.arange(32000*3)/32000*2*np.pi*200)*2600).astype("<i2").tobytes()
        seg=SimpleNamespace(text="Hello Mini.",avg_logprob=-0.12,no_speech_prob=0.04)
        info=SimpleNamespace(language="en",language_probability=0.98)
        fake=SimpleNamespace(transcribe=MagicMock(side_effect=lambda *a,**k:(iter([seg]),info)))
        with patch.object(asr,"model",fake),patch.object(asr,"VOICE_FILTER_ENABLED",False):
            wake=asr._transcribe_pcm(wave,"",language="en",wake_only=True)
            wake_params=fake.transcribe.call_args.kwargs
            question=asr._transcribe_pcm(wave,"",language="vi",wake_only=False)
            normal_params=fake.transcribe.call_args.kwargs
        self.assertEqual(wake[0],"Hello Mini.")
        self.assertEqual(wake_params["beam_size"],1)
        self.assertEqual(wake_params["language"],"en")
        self.assertIsNone(wake_params["initial_prompt"])  # Wake cannot be biased by lesson words.
        self.assertLessEqual(wake_params["max_new_tokens"],32)
        self.assertEqual(normal_params["beam_size"],3)
        self.assertEqual(normal_params["language"],"vi")
        self.assertIsNone(normal_params["initial_prompt"])  # No prompt supplied for this test.
        with patch.object(asr,"model",fake), patch.object(asr,"VOICE_FILTER_ENABLED",False):
            asr._transcribe_pcm(wave,"Từ vựng, Unit, lớp, nghĩa.",language="vi")
        self.assertEqual(fake.transcribe.call_args.kwargs["initial_prompt"],
                         "Từ vựng, Unit, lớp, nghĩa.")
        self.assertEqual(question[4]["mean_segment_logprob"],-0.12)

    def test_english_word_is_acoustically_rechecked_not_found_in_books(self):
        def word(text,start,end,probability=.92):
            return SimpleNamespace(word=text,start=start,end=end,probability=probability)
        vi_words=[word(" Từ",.10,.29),word(" bút",.31,.69),
                  word(" có",.72,.84),word(" nghĩa",.86,1.03),
                  word(" là",1.06,1.14),word(" gì?",1.16,1.45)]
        vi=SimpleNamespace(text="Từ bút có nghĩa là gì?",words=vi_words,avg_logprob=-.20,no_speech_prob=.03)
        en=SimpleNamespace(text="book",words=[word(" book",0,.3)],avg_logprob=-.20,no_speech_prob=.03)
        wave=(np.sin(np.arange(32000*12)/32000*2*np.pi*200)*2800).astype("<i2").tobytes()
        info=lambda lang:SimpleNamespace(language=lang,language_probability=.91)
        fake=SimpleNamespace(transcribe=MagicMock(side_effect=[(iter([vi]),info("vi")),(iter([en]),info("en"))]))
        with patch.object(asr,"model",fake),patch.object(asr,"_speech_only_preprocess",side_effect=lambda s,m:(s[:26000],{"speech_ms":1500.}, "")):
            text,_,_,_,stats,_=asr._transcribe_pcm(wave,"",language="auto",lesson_mode="vocabulary",hotwords="television, viewer")
        self.assertEqual(text,"Từ book có nghĩa là gì?")
        self.assertEqual(stats["mixed_candidate"],"acoustic_english_slot")
        self.assertEqual(stats["mixed_original"],"Từ bút có nghĩa là gì?")
        opts=fake.transcribe.call_args.kwargs
        self.assertEqual(opts["language"],"en")
        self.assertIsNone(opts["hotwords"])
        self.assertIsNone(opts["initial_prompt"])
        self.assertLess(fake.transcribe.call_args.args[0].size,10000)

    def test_hallucinated_long_text_from_short_speech_is_rejected(self):
        # Measured failure mode: less than one second of VAD-confirmed speech,
        # yet the decoder invented a long fluent transcript from background.
        heard = "Hãy subscribe cho kênh Ghiền Mì Gõ để không bỏ lỡ những video hấp dẫn"
        reason = asr._implausible_speech_rate_reason(heard, {"speech_ms": 808})
        self.assertIn("transcript exceeds detected speech duration", reason)
        self.assertFalse(asr._implausible_speech_rate_reason(
            "What does book mean?", {"speech_ms": 800}))
        self.assertFalse(asr._implausible_speech_rate_reason(
            "Từ book nghĩa là gì?", {"speech_ms": 900}))

    def test_decoder_discards_impossible_utterance_without_guessing_text(self):
        words = "Hôm nay bạn có thể kể cho tôi nghe một bài học tiếng Anh đơn giản không"
        seg=SimpleNamespace(text=words,avg_logprob=-0.20,no_speech_prob=0.02)
        info=SimpleNamespace(language="vi",language_probability=0.94)
        mocked=SimpleNamespace(transcribe=MagicMock(side_effect=lambda *a,**kw:(iter([seg]),info)))
        pcm=(np.sin(np.arange(32000)/32000*2*np.pi*270)*2600).astype("<i2").tobytes()
        def prepared(audio,lesson_mode="general"):
            return audio, {"speech_ms": 650.0}, ""
        with patch.object(asr, "model", mocked),patch.object(asr,"_speech_only_preprocess",side_effect=prepared):
            text,lang,prob,elapsed,stats,reason=asr._transcribe_pcm(
                pcm,"",language="vi",wake_only=False)
        self.assertEqual(text,"")
        self.assertIn("transcript exceeds detected speech duration", reason)

    def test_soft_voice_retries_vad_only_with_real_speech_spans(self):
        audio=(np.sin(np.arange(16000*2) / 16000 * 2 * np.pi * 210)*0.09).astype(np.float32)
        with patch.object(asr,"get_speech_timestamps",side_effect=[
            [], [{"start":2000,"end":26000}],
        ]) as vad, patch.object(asr,"VOICE_FILTER_ENABLED",True):
            clean,stats,reason=asr._speech_only_preprocess(audio)
        self.assertEqual(reason,"")
        self.assertTrue(stats.get("vad_retry_used"))
        self.assertEqual(vad.call_count,2)
        self.assertGreater(clean.size,10000)

    def test_silence_does_not_bypass_voice_filter(self):
        audio=np.zeros(16000,dtype=np.float32)
        with patch.object(asr,"get_speech_timestamps") as vad:
            clean,stats,reason=asr._speech_only_preprocess(audio)
        self.assertIn("energy floor",reason)
        vad.assert_not_called()

    def test_resampling_is_fast_for_three_second_audio(self):
        sample=np.ones(32000*3,dtype=np.float32)*0.02
        started=time.perf_counter()
        output=asr._resample_robot_pcm_32k_to_16k(sample)
        self.assertLess(time.perf_counter()-started,1.0)
        self.assertEqual(output.size,48000)


if __name__ == "__main__":
    unittest.main()
