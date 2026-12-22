import threading
import unittest
from unittest.mock import MagicMock, patch
from src.robot import service as s
from src.web.routes_robot import VoiceOptions
from pydantic import ValidationError

class BilingualVoiceTests(unittest.TestCase):
    def test_modes(self):
        slot={"base_url":"mock"}
        for lang in ("auto","vi","en"):
            with self.subTest(lang=lang),patch.object(s,"ALPHA_MULTILINGUAL_ASR_ENABLED",True),patch.object(s,"_assistant_status",return_value={"asr_language":lang}),patch.object(s,"_assistant_update"),patch.object(s,"_education_session"),patch.object(s,"worker_request_at",return_value={"ok":True,"text":"speech"}) as worker:
                s._assistant_command_asr(slot,8000,"robot")
                self.assertEqual(worker.call_args.kwargs["payload"]["language"],lang)
                s._assistant_command_asr(slot,8000,"robot",wake=True)
                self.assertEqual(worker.call_args.kwargs["payload"]["language"],"en")
    def test_review_preserves_transcript_and_does_not_send_qa(self):
        with patch.object(s,"_slot_for_robot",return_value={"base_url":"mock"}),patch.object(s,"_assistant_command_asr",return_value="Từ book nghĩa là gì?"),patch.object(s,"_assistant_status",return_value={"review_transcript":True}),patch.object(s,"_assistant_update") as update,patch.object(s,"_education_session") as qa,patch.object(s,"speak_education_answer") as tts:
            s._assistant_single_turn("review-test",threading.Event())
            self.assertTrue(any(c.kwargs.get("transcript_pending")=="Từ book nghĩa là gì?" for c in update.call_args_list))
            qa.assert_not_called()
            tts.assert_not_called()
    def test_invalid_language_rejected(self):
        for invalid in ("fr", "", "mixed"):
            with self.subTest(invalid=invalid),self.assertRaises(ValidationError):
                VoiceOptions(language=invalid)
    def test_default_backward_compatible(self):
        self.assertEqual(VoiceOptions().language,"auto")
        self.assertFalse(VoiceOptions().review)
if __name__=="__main__":unittest.main()
