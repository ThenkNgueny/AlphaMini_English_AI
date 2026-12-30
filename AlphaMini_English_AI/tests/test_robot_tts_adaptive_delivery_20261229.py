"""Adaptive robot TTS: never confuse SDK transport with audible playback."""
import threading
from unittest.mock import patch
from src.robot import service as s


def test_ack_rejection_does_not_replay_same_utterance():
    s._tts_no_ack_until.clear()
    slot={"base_url":"http://tts-test-worker","address":"192.168.0.20"}
    metrics={"last_command":{"sequence":9,"name":"tts","transport_mode":"ack","result":False}}
    with (patch.object(s,"_assistant_wait_for_tts_completion",return_value=False),
          patch.object(s,"worker_request_at",side_effect=[{"sequence":9},metrics]) as worker):
        result=s.speak_education_answer_delivery(slot,"Hello Mini",threading.Event())
    assert result=="completion_unconfirmed"
    assert [call.args[1] for call in worker.call_args_list]==["/api/tts","/api/metrics"]
    assert (slot["base_url"], slot["address"]) in s._tts_no_ack_until
    assert (slot["base_url"],"192.168.0.21") not in s._tts_no_ack_until
    s._tts_no_ack_until.clear()


def test_stale_tts_metrics_do_not_change_delivery_mode():
    slot={"base_url":"http://tts-stale-worker"}
    metrics={"last_command":{"sequence":8,"name":"tts","transport_mode":"ack","result":False}}
    with (patch.object(s,"_assistant_wait_for_tts_completion",return_value=False),
          patch.object(s,"worker_request_at",side_effect=[{"sequence":9},metrics])):
        assert s.speak_education_answer_delivery(slot,"Hello Mini",threading.Event())=="completion_unconfirmed"
    assert (slot["base_url"],"") not in s._tts_no_ack_until


def test_noack_dispatch_not_reported_as_speech_played():
    s._tts_no_ack_until.clear()
    slot={"base_url":"http://tts-test-worker"}
    s._tts_no_ack_until[(slot["base_url"],"")]=float("inf")
    class NoWait:
        def is_set(self):return False
        def wait(self,seconds):return False
    with (patch.object(s,"speak_education_answer") as ack,
          patch.object(s,"worker_request_at",return_value={"sequence":1}) as dispatch,
          patch.object(s,"_assistant_wait_for_tts_completion",return_value=True) as confirm):
        result=s.speak_education_answer_delivery(slot,"Hello Mini.",NoWait())
    assert result=="delivery_unconfirmed"
    ack.assert_not_called()
    assert dispatch.call_args.kwargs["payload"]["reliable"] is False
    assert confirm.call_args.kwargs["strict"] is True
    s._tts_no_ack_until.clear()


def test_rejected_noack_dispatch_never_allows_continue():
    s._tts_no_ack_until.clear()
    slot={"base_url":"http://tts-test-worker"}
    s._tts_no_ack_until[(slot["base_url"],"")]=float("inf")
    with (patch.object(s,"worker_request_at",return_value={"sequence":1}),
          patch.object(s,"_assistant_wait_for_tts_completion",return_value=False)):
        status=s.speak_education_answer_delivery(slot,"Hello Mini.",threading.Event())
    assert status=="completion_unconfirmed"
    s._tts_no_ack_until.clear()


def test_noack_stop_prevents_any_sdk_call():
    s._tts_no_ack_until.clear()
    stopped=threading.Event()
    stopped.set()
    with patch.object(s,"worker_request_at") as worker:
        assert s.speak_education_answer_delivery({"base_url":"http://worker"},"Hello",stopped)=="completion_unconfirmed"
    worker.assert_not_called()


def test_missing_worker_preserves_sdk_exception():
    with patch.object(s,"speak_education_answer",side_effect=TimeoutError("SDK timeout")):
        try:
            s.speak_education_answer_delivery({},"Hello",threading.Event())
        except TimeoutError as exc:
            assert "SDK timeout" in str(exc)
        else:
            raise AssertionError("SDK failure must remain observable")
