"""Mixed-language candidate safety (no ASR dependency, audio device or network)."""
from types import SimpleNamespace
import unittest
from src.robot import mixed_asr_candidates as m

def word(w, a, b, p=.93):
    return SimpleNamespace(word=w, start=a, end=b, probability=p)

def span(text, words, lp=-.24, ns=.03):
    return SimpleNamespace(text=text, words=words, avg_logprob=lp, no_speech_prob=ns)

class MixedASRCandidateTests(unittest.TestCase):
    def test_corroboration_preserves_a_whole_vietnamese_candidate(self):
        vocabulary=m.scoped_terms("road, pencil sharpener, favourite, cat")
        self.assertTrue(m.choose_vietnamese_retry("pencil sharpener","Cụm từ pencil sharpener có nghĩa là gì?",vocabulary))
        self.assertTrue(m.choose_vietnamese_retry("favorite","Em muốn hỏi favourite là gì?",vocabulary))
        self.assertFalse(m.choose_vietnamese_retry("cat","Từ road có nghĩa gì?",vocabulary))
        self.assertFalse(m.choose_vietnamese_retry("quantum physics","Từ cat nghĩa là gì?",vocabulary))
        self.assertFalse(m.choose_vietnamese_retry("Từ cat nghĩa là gì?", "Em muốn hỏi cat là gì?", vocabulary))

    def test_known_english_sentence_does_not_need_a_vietnamese_retry(self):
        self.assertTrue(m.english_sentence("What does favourite mean?"))
        self.assertFalse(m.english_sentence("favourite"))
        self.assertEqual(m.heard_terms("cát",frozenset({"cat"})),set())

    def test_acoustic_target_gap_can_recover_single_and_multiword(self):
        ws=[word(" Từ",0,.26),word(" tiếng",.26,.41),word(" Anh,",.41,.55),
            word(" có",1.19,1.3),word(" nghĩa",1.3,1.5),word(" gì?",1.5,1.6)]
        i,a,b=m.timed_target_gap(ws)
        self.assertEqual((i,a,b),(2,.55,1.19))
        terms=m.scoped_terms("pencil sharpener, textbook")
        single=span(" textbook",[word(" textbook",0,.5)])
        multi=span(" Pencil Sharpener",[word(" pencil",0,.18),word(" sharpener",.18,.53)])
        self.assertEqual(m.accepted_crop([single],terms),"textbook")
        self.assertEqual(m.accepted_crop([multi],terms),"pencil sharpener")
        self.assertEqual(m.insert_decoded_crop(ws,i,"textbook"),"Từ tiếng Anh textbook có nghĩa gì?")

    def test_does_not_repair_actual_pause_or_unverified_audio(self):
        ws=[word(" Từ",0,.26),word(" nghĩa",.30,.52)]
        self.assertIsNone(m.timed_target_gap(ws))
        ws=[word(" Từ",0,.26),word(" nghĩa",.60,.8),word(" từ",.96,1.1),word(" có",1.5,1.6)]
        self.assertIsNone(m.timed_target_gap(ws))  # ambiguous multiple gaps
        terms=m.scoped_terms("book, notebook")
        good=[word(" book",0,.52)]
        self.assertEqual(m.accepted_crop([span(" bye",good)],terms),"")
        self.assertEqual(m.accepted_crop([span(" book",good, ns=.40)],terms),"")
        self.assertEqual(m.accepted_crop([span(" book",[word(" book",0,.52,.34)])],terms),"")


    def test_timed_cross_decoder_agreement_does_not_use_unrelated_words(self):
        vi = [word(" Từ",0,.25),word(" marker",.26,.55),word(" có",.55,.63),
              word(" nghĩa",.64,.80),word(" là",.80,.88),word(" gì?",.88,1.05)]
        slot=m.timed_ascii_head(vi,"Từ marker có nghĩa là gì?")
        self.assertEqual(slot,("marker",.26,.55))
        self.assertTrue(m.corroborated_english_head(slot,[span(" marker",[word(" marker,",.28,.51)])]))
        self.assertFalse(m.corroborated_english_head(slot,[span(" marker",[word(" marker",.72,.92)])]))
        self.assertFalse(m.corroborated_english_head(slot,[span(" marker",[word(" marker",.28,.51,.42)])]))
        self.assertFalse(m.corroborated_english_head(slot,[span(" pencil",[word(" pencil",.28,.51)])]))
        self.assertTrue(m.lexical_review_needed("Từ bọc. Còn yên là gì?"))
        self.assertTrue(m.lexical_review_needed("Cho em hỏi từ bức công niên là gì ạ?"))
        self.assertFalse(m.lexical_review_needed("Từ marker có nghĩa là gì?"))
        self.assertFalse(m.lexical_review_needed("What does marker mean?"))


    def test_spoken_directive_missing_target_uses_only_bounded_audio(self):
        ws=[word(" Đọc",0,.18),word(" tử.",.18,.31),word(" Giúp",.99,1.2),word(" em",1.2,1.4)]
        self.assertEqual(m.timed_target_gap(ws),(1,.31,.99))
        self.assertTrue(m.missing_lexical_target("Cô ơi, đọc tử. Giúp em với."))
        self.assertTrue(m.lexical_review_needed("Giải thích từ cho em nhé."))
        self.assertFalse(m.missing_lexical_target("Đọc từ sách giúp em."))
        self.assertIsNone(m.timed_target_gap([word(" Của",0,.31),word(" cho",.99,1.2)]))

    def test_gap_extension_needs_exactly_one_island_bounded_by_quiet(self):
        window=m.isolated_voice_window([0.0]*5+[.05]*8+[0.0]*7,1.0)
        self.assertIsNotNone(window)
        self.assertAlmostEqual(window[0],1.04)
        self.assertAlmostEqual(window[1],1.36)
        self.assertIsNone(m.isolated_voice_window([.08]*20,1.0))
        self.assertIsNone(m.isolated_voice_window([0.0]*24,1.0))
        self.assertIsNone(m.isolated_voice_window([0.0]*5+[.05]*8+[0.0]*6+[.06]*8+[0.0]*5,1.0))

if __name__=="__main__":
    unittest.main()
