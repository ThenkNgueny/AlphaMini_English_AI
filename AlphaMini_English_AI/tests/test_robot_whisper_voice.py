import threading
import unittest
from unittest.mock import patch, MagicMock
from src.robot import service as s

class WhisperVoiceTests(unittest.TestCase):
    def test_wake_and_question_use_single_whisper_service(self):
        slot={"base_url":"mock","port":8770}
        result={"ok":True,"text":"Hello Mini","audio_bytes":64000,"language":"en"}
        with patch.object(s,"ALPHA_MULTILINGUAL_ASR_ENABLED",True),patch.object(s,"worker_request_at",return_value=result) as worker,patch.object(s,"_assistant_update"),patch.object(s,"_education_session"),patch.object(s,"_assistant_status",return_value={"asr_language":"auto"}):
            self.assertEqual(s._assistant_command_asr(slot,8000,"test",wake=True),"Hello Mini")
            self.assertEqual(worker.call_args.args[1],"/api/speech/recognise-multilingual")
            self.assertEqual(worker.call_args.kwargs["payload"]["language"],"en")
            self.assertEqual(worker.call_args.kwargs["payload"]["hotwords"],"")
            s._assistant_command_asr(slot,8000,"test")
            self.assertEqual(worker.call_args.args[1],"/api/speech/recognise-multilingual")
            self.assertEqual(worker.call_args.kwargs["payload"]["language"],"auto")
    def test_no_firmware_fallback(self):
        with patch.object(s,"ALPHA_MULTILINGUAL_ASR_ENABLED",False),patch.object(s,"_assistant_asr") as legacy:
            with self.assertRaisesRegex(RuntimeError,"Whisper Small"):
                s._assistant_command_asr({"base_url":"mock"},8000)
            legacy.assert_not_called()
    def test_direct_to_qa_and_tts(self):
        e=MagicMock();e.sid="test";e.lock=threading.RLock()
        e.ask.return_value={"answer_text":"Nội dung","spoken_text":"A complete answer."}
        stop=threading.Event()
        with patch.object(s,"_slot_for_robot",return_value={"base_url":"mock"}),patch.object(s,"_assistant_command_asr",return_value="Từ book nghĩa là gì?"),patch.object(s,"_education_session",return_value=e),patch.object(s,"speak_education_answer",return_value=True) as speech,patch.object(s,"_assistant_update"):
            s._assistant_single_turn("test-direct",stop)
        e.ask.assert_called_once_with("Từ book nghĩa là gì?")
        self.assertEqual(speech.call_args.args[1],"A complete answer.")
    def test_wake_to_qa_and_tts(self):
        e=MagicMock();e.sid="test";e.lock=threading.RLock()
        e.ask.return_value={"answer_text":"Nội dung","spoken_text":"A complete answer."}
        stop=threading.Event()
        def speak(*args):stop.set();return True
        with patch.object(s,"_slot_for_robot",return_value={"base_url":"mock","port":8770}),patch.object(s,"_assistant_command_asr",side_effect=["Hello Mini","Từ book nghĩa là gì?"]) as asr,patch.object(s,"_assistant_play_wake_ack",return_value=True),patch.object(s,"_education_session",return_value=e),patch.object(s,"speak_education_answer",side_effect=speak),patch.object(s,"_assistant_update"):
            s._assistant_loop("test-wake",stop)
        self.assertTrue(asr.call_args_list[0].kwargs["wake"])
        e.ask.assert_called_once_with("Từ book nghĩa là gì?")
    def test_empty_speech_does_not_create_qa(self):
        e=MagicMock()
        stop=threading.Event()
        def silence_until_stopped(*args,**kwargs):
            # Silence no longer expires the listening session. The operator
            # can explicitly cancel, at which point no QA should be called.
            stop.set()
            return ""
        with patch.object(s,"_slot_for_robot",return_value={"base_url":"mock"}),patch.object(s,"_assistant_command_asr",side_effect=silence_until_stopped),patch.object(s,"_education_session",return_value=e),patch.object(s,"_assistant_update"):
            s._assistant_single_turn("test-empty",stop)
        e.ask.assert_not_called()
if __name__=="__main__":unittest.main()
