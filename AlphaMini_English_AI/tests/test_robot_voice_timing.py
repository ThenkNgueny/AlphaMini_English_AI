import unittest
from unittest.mock import patch
from pydantic import ValidationError
from src.robot import service as s
from src.web.routes_robot import VoiceOptions

class VoiceTimingTests(unittest.TestCase):
    def test_default_and_choices(self):
        self.assertEqual(VoiceOptions().listen_seconds,12)
        for seconds in (3,5,8,12):
            self.assertEqual(VoiceOptions(listen_seconds=seconds).listen_seconds,seconds)
            with patch.object(s,"_assistant_status",return_value={"command_window_ms":seconds*1000}):
                self.assertEqual(s._assistant_window_ms("test"),seconds*1000)
        with self.assertRaises(ValidationError):VoiceOptions(listen_seconds=1)
        with patch.object(s,"_assistant_status",return_value={}):
            self.assertEqual(s._assistant_window_ms("test"),12000)
    def test_phase_timestamp_only_changes_on_transition(self):
        state={"phase":"idle"}
        with patch.object(s,"_assistant_session",return_value=state),patch.object(s,"_publish_event"),patch.object(s.time,"time",side_effect=[100,101,103]):
            a=s._assistant_update("test",phase="thinking",turn_started_at=100)
            b=s._assistant_update("test",last_qa_seconds=1.0)
            c=s._assistant_update("test",phase="speaking")
        self.assertEqual(a["phase_started_at"],100)
        self.assertEqual(b["phase_started_at"],100)
        self.assertEqual(b["last_qa_ready_seconds"],1)
        self.assertEqual(c["phase_started_at"],103)
    def test_capture_window_is_instrumented(self):
        with patch.object(s,"ALPHA_MULTILINGUAL_ASR_ENABLED",True),patch.object(s,"_assistant_status",return_value={"asr_language":"vi"}),patch.object(s,"worker_request_at",return_value={"ok":True,"text":"Câu hỏi","elapsed_seconds":6.2,"record_seconds":5.1,"transcribe_seconds":1.0}),patch.object(s,"_assistant_update") as update:
            s._assistant_command_asr({"base_url":"mock"},5000,"test")
        self.assertTrue(any(c.kwargs.get("capture_window_ms")==5000 for c in update.call_args_list))
        self.assertTrue(any(c.kwargs.get("asr_diagnostics",{}).get("elapsed_seconds")==6.2 for c in update.call_args_list))
if __name__=="__main__":unittest.main()
