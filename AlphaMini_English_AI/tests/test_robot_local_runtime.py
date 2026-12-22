"""Local robot access and stop-command regression; no hardware or live credentials."""
import unittest
from unittest.mock import patch
from starlette.requests import Request
from fastapi import HTTPException
from src.web import routes_robot as r
from src.robot import service as s

def request(method="GET", host="127.0.0.1:8000", origin=None, site=None,
            ip="127.0.0.1", content_type="application/json"):
    headers=[(b"host",host.encode()),(b"content-type",content_type.encode())]
    if origin is not None:headers.append((b"origin",origin.encode()))
    if site is not None:headers.append((b"sec-fetch-site",site.encode()))
    return Request({"type":"http","method":method,"scheme":"http","path":"/api/robot",
                    "headers":headers,"client":(ip,50000),"server":("127.0.0.1",8000)})

class LocalRobotTests(unittest.TestCase):
    def test_local_mode_no_pin(self):
        with patch.object(s,"AUTH_MODE","local"),patch.object(s,"start_runtime"):
            self.assertEqual(r.auth_session(request()),{"required":False,"authenticated":True,"mode":"local"})
            r.require_auth(request())
    def test_optional_pin_still_required(self):
        with patch.object(s,"AUTH_MODE","pin"),patch.object(s,"start_runtime"),patch.object(s,"_auth_validate",return_value=False):
            with self.assertRaises(HTTPException) as cm:r.require_auth(request())
            self.assertEqual(cm.exception.status_code,401)
    def test_nonlocal_host_and_cross_origin(self):
        with patch.object(s,"start_runtime") as start:
            for req in [request(ip="192.168.1.23"),request(host="example.invalid"),request(origin="http://127.0.0.1:8001"),request(site="cross-site"),request(site="same-site")]:
                with self.assertRaises(HTTPException) as cm:r.require_local(req)
                self.assertEqual(cm.exception.status_code,403)
            start.assert_not_called()
    def test_json_only_mutations(self):
        with patch.object(s,"start_runtime") as start:
            with self.assertRaises(HTTPException) as cm:
                r.require_local(request(method="POST",content_type="text/plain"))
            self.assertEqual(cm.exception.status_code,415)
            start.assert_not_called()
            r.require_local(request(method="POST",origin=r.ORIGIN,site="same-origin"))
            start.assert_called_once()
    def test_manual_listen_only(self):
        self.assertFalse(s._robot_auto_listen("demo"))
        self.assertFalse(hasattr(s,"_assistant_generate"))
        self.assertFalse(hasattr(s,"_assistant_reply_cache"))
    def test_stop_only_explicit_target(self):
        rows=[{"robot_id":"one","connected":True},{"robot_id":"two","connected":True}]
        with patch.object(s,"AUTH_MODE","local"),patch.object(s,"start_runtime"),patch.object(s,"robot_list",return_value=rows),patch.object(s,"_education_busy",return_value=False),patch.object(s,"_slot_for_robot",return_value={"base_url":"mock-one"}),patch.object(s,"_set_fleet_action_paused") as pause,patch.object(s,"worker_request_at",return_value={"ok":True}) as worker:
            result=r.command(r.Command(robot_ids=["one"],command="stop"),request(method="POST"))
            self.assertTrue(result["ok"])
            self.assertEqual([x["robot_id"] for x in result["results"]],["one"])
            pause.assert_called_once_with(True)
            worker.assert_called_once_with("mock-one","/api/stop-all",method="POST",payload={},timeout=6)
    def test_reject_disconnected_robot(self):
        with patch.object(s,"AUTH_MODE","local"),patch.object(s,"start_runtime"),patch.object(s,"robot_list",return_value=[]),patch.object(s,"worker_request_at") as worker:
            with self.assertRaises(HTTPException) as cm:r.command(r.Command(robot_ids=["one"],command="stop"),request(method="POST"))
            self.assertEqual(cm.exception.status_code,409)
            worker.assert_not_called()
if __name__=="__main__":unittest.main()
