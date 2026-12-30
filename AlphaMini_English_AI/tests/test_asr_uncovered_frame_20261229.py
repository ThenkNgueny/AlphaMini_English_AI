"""Review-only ASR coverage tests; use ASR venv, no mic/network/restart."""
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import numpy as np
from src.robot import multilingual_asr_service as asr


def word(text, start, end, prob=.95):
    return SimpleNamespace(word=text, start=start, end=end, probability=prob)


def segment(text, words, *, logprob=-.30):
    return SimpleNamespace(text=text, words=words, avg_logprob=logprob,
                           no_speech_prob=.04)


def stats(**kw):
    return dict(pauses_preserved=True, speech_segments=3, speech_ms=1440.,
                filtered_seconds=3.508, vad_pad_ms=500,
                vad_start_gap_ms=128., vad_end_gap_ms=581.6) | kw


class ASRFrameGuard(unittest.TestCase):
    def test_incomplete_low_confidence_auto_en_frame_needs_review(self):
        words=[word(" Turn",.74,1.24,.30),word(" on",1.24,1.42,.98),
               word(" the",1.42,1.50,.99),word(" light",1.50,1.82,.94)]
        seg=segment("Turn on the light", words, logprob=-.64)
        info=SimpleNamespace(language="en",language_probability=.635)
        self.assertGreaterEqual(asr._partial_auto_frame_gap_ms([seg],info,stats()),450)
        # The real service path marks but keeps the exact raw text. No extra decode.
        waveform=(np.sin(np.arange(32000*4)/32000*2*np.pi*220)*2000).astype("<i2").tobytes()
        data=np.ones(56128,dtype=np.float32)*.06
        fake=SimpleNamespace(transcribe=lambda *a,**kw:(iter([seg]),info))
        with patch.object(asr,"model",fake),patch.object(asr,"PREVIEW_ONLY",False),              patch.object(asr,"_speech_only_preprocess",return_value=(data,stats(),"")):
            result=asr._transcribe_pcm(waveform,"",language="auto")
        self.assertEqual(result[0],"Turn on the light")
        self.assertEqual(result[4]["mixed_candidate"],"partial_frame_needs_review")
        self.assertEqual(result[4]["review_policy"],asr.ASR_REVIEW_POLICY_VERSION)

    def test_valid_english_controls_and_real_pauses_unchanged(self):
        info=SimpleNamespace(language="en",language_probability=.99)
        complete=segment("What does notebook mean?", [word(" What",0,.18,.75),
                         word(" does",.18,.38),word(" notebook",.38,.62),word(" mean?",.62,.96)])
        one=stats(speech_segments=1, filtered_seconds=1.62,speech_ms=1024,
                  vad_start_gap_ms=96,vad_end_gap_ms=588)
        self.assertEqual(asr._partial_auto_frame_gap_ms([complete],info,one),0)
        pause=segment("I like to read books", [word(" I",.25,.4),word(" like",.4,.55),
                       word(" to",.55,.7),word(" read",2.25,2.6),word(" books",2.6,2.88)])
        self.assertEqual(asr._partial_auto_frame_gap_ms([pause],info,stats()),0)
        self.assertEqual(asr._partial_auto_frame_gap_ms([pause],info,stats(pauses_preserved=False)),0)

    def test_high_confidence_vietnamese_frame_remains_normal(self):
        info=SimpleNamespace(language="vi",language_probability=.99)
        seg=segment("Hôm nay em học bài.", [word(" Hôm",.12,.31),word(" nay",.31,.51),
                    word(" em",.51,.7),word(" học",2.1,2.39),word(" bài.",2.4,2.9)])
        self.assertEqual(asr._partial_auto_frame_gap_ms([seg],info,stats()),0)
        self.assertFalse(asr._unconfirmed_lexical_head([seg],seg.text))

    def test_weak_heard_lexical_head_is_review_not_replaced(self):
        words=[word(" Cụm",.0,.2),word(" từ",.2,.4),
               word(" Watching",.5,.8,.21),word(" Machine",.8,1.2,.94),
               word(" đọc",1.45,1.68),word(" thế",1.68,1.8),word(" nào?",1.82,2.0)]
        seg=segment("Cụm từ Watching Machine đọc thế nào?",words)
        self.assertTrue(asr._unconfirmed_lexical_head([seg],seg.text))
        words[2].probability=.91
        self.assertFalse(asr._unconfirmed_lexical_head([seg],seg.text))
        self.assertFalse(asr._unconfirmed_lexical_head([seg],"I like to read books"))

    def test_no_flag_for_missing_timing_or_intentionally_short_explicit_language(self):
        info=SimpleNamespace(language="en",language_probability=.62)
        seg=segment("hello",[],logprob=-.9)
        self.assertEqual(asr._partial_auto_frame_gap_ms([seg],info,stats()),0)
        seg.words=[word(" hello",1.,1.4,.25)]
        waveform=(np.sin(np.arange(32000*4)/32000*2*np.pi*220)*2000).astype("<i2").tobytes()
        fake=SimpleNamespace(transcribe=lambda *a,**kw:(iter([seg]),info))
        with patch.object(asr,"model",fake),patch.object(asr,"_speech_only_preprocess",
                return_value=(np.ones(56128,dtype=np.float32)*.06,stats(),"")):
            result=asr._transcribe_pcm(waveform,"",language="en")
        self.assertNotIn("mixed_candidate",result[4])


if __name__=="__main__":
    unittest.main()
