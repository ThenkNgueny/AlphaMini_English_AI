"""Scope changes do not destroy a conversation; source changes isolate it."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src.robot.education_client import Session
from src.web.chat_context_v3 import scoped_chat_history

class ScopeSessionTests(unittest.TestCase):
    def test_every_grade_and_processing_mode_keeps_session(self):
        with tempfile.TemporaryDirectory() as root:
            e=Session("test",root);sid=e.sid
            for grade in [None,*range(1,13),None]:
                for kb,rag in [(True,True),(True,False),(False,True)]:
                    for llm in (True,False):
                        e.configure(dict(grade_scope=grade,kb_enabled=kb,rag_enabled=rag,ollama_enabled=llm))
                        self.assertEqual(e.sid,sid)
                        reload=Session("test",root)
                        self.assertEqual(reload.sid,sid)
                        self.assertEqual(reload.scope,e.scope)
    def test_source_identity_only(self):
        e=Session();official=e.sid
        for sha in ["a"*64,"b"*64,None]:
            previous=e.sid
            e.configure({"library_source":sha})
            self.assertNotEqual(e.sid,previous)
            current=e.sid
            e.configure({"library_source":sha,"kb_enabled":False,"rag_enabled":True})
            self.assertEqual(e.sid,current)
        self.assertNotEqual(e.sid,official)
        previous=e.sid;e.reset();self.assertNotEqual(previous,e.sid)
    def test_invalid_scope_does_not_change_session(self):
        e=Session();sid=e.sid;scope=e.scope.copy()
        with self.assertRaises(ValueError):e.configure({"kb_enabled":False,"rag_enabled":False})
        with self.assertRaises(ValueError):e.configure({"grade_scope":13})
        self.assertEqual(e.sid,sid);self.assertEqual(e.scope,scope)
    def test_failed_save_rolls_back_in_memory(self):
        e=Session();sid=e.sid;scope=e.scope.copy()
        with patch.object(e,"save",side_effect=OSError("disk")):
            with self.assertRaises(OSError):e.configure({"library_source":"a"*64})
        self.assertEqual(e.sid,sid);self.assertEqual(e.scope,scope)
    def test_retrieval_context_stops_at_scope_boundary_not_history(self):
        messages=[]
        for grade in (3,7):
            messages.extend([{"role":"user","content":"question"},{"role":"assistant","meta":{"dataset":"test","graph":None,"grade_scope":grade,"source_mode":"kb_rag"}}])
        for grade,expected in [(3,[]),(7,messages[2:])]:
            self.assertEqual(scoped_chat_history(messages,dataset="test",graph=None,source_mode="kb_rag",default_dataset="test",grade_scope=grade),expected)
        self.assertEqual(len(messages),4)
        self.assertEqual(scoped_chat_history(messages,dataset="test",graph=None,source_mode="rag_only",default_dataset="test",grade_scope=7),[])
if __name__=="__main__":unittest.main()
