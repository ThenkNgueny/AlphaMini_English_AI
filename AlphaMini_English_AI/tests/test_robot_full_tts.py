import threading
import unittest
from unittest.mock import patch
from src.robot.education_client import speech_chunks
from src.robot import service

class FullSpeechTest(unittest.TestCase):
    def test_preserve_full_response(self):
        text="One source-checked meaning: Red is a colour. Other meanings need checking."
        parts=speech_chunks(text)
        self.assertEqual(parts,["One source-checked meaning: Red is a colour.","Other meanings need checking."])
        self.assertEqual(" ".join(parts),text)
    def test_long_response(self):
        text="Here are nine vocabulary words: bye, fine, goodbye, hello, hi, how, I, thank you, and you. "*20
        parts=speech_chunks(text)
        self.assertEqual(" ".join(parts),text.strip())
        self.assertTrue(all(len(x)<=48 for x in parts))
    def test_ack_every_chunk(self):
        text="One source-checked meaning: Red is a colour. Other meanings need checking."
        with patch.object(service,"worker_request_at",side_effect=[{"sequence":1},{"sequence":2}]) as send, patch.object(service,"_assistant_wait_for_tts_completion",return_value=True) as ack:
            self.assertTrue(service.speak_education_answer({"base_url":"test"},text,threading.Event()))
        self.assertEqual(" ".join(c.kwargs["payload"]["text"] for c in send.call_args_list),text)
        self.assertEqual(ack.call_count,2)
    def test_no_skip_on_failure(self):
        with patch.object(service,"worker_request_at",return_value={"sequence":1}) as send, patch.object(service,"_assistant_wait_for_tts_completion",return_value=False):
            self.assertFalse(service.speak_education_answer({"base_url":"test"},"One source-checked meaning: Red is a colour. Other meanings need checking.",threading.Event()))
        self.assertEqual([call.args[1] for call in send.call_args_list],["/api/tts","/api/metrics"])
if __name__=="__main__":unittest.main()
