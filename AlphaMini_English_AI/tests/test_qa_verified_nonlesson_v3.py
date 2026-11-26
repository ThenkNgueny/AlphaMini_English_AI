"""Verified nonlesson pages answer truthfully without inventing vocabulary."""
from __future__ import annotations

from src.ingestion.grade_collections import build_collections
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.service import QAService
from src.question_answering.verified_nonlesson_v3 import lookup_verified_nonlesson

SHA="0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4"
GRAPH="urn:alphamini:kb-v3:source:"+SHA
PROOF="9f9655c5f31240dcf396fc0f4eaae207d49fae54364ac2cf463de4c44096889c"

class FakeFuseki:
    def query(self,statement):
        if 'pageContentStatus "VERIFIED_NONLESSON"' in statement:
            return {"results":{"bindings":[{
                "graph":{"type":"uri","value":GRAPH},
                "file":{"type":"literal","value":"Tieng-anh-3-Global-Success-Tap-1.pdf"},
                "proof":{"type":"literal","value":PROOF},
            }]}}
        return {"results":{"bindings":[]}}


def test_verified_decorative_page_returns_no_misleading_missing_data():
    qa=QAService(fuseki_client=FakeFuseki())
    qa._index=build_v3_graph_index(build_collections())
    answer=qa.ask("What is on page 3 in grade 3 volume 1?")
    assert answer.intent.intent=="GET_PAGE_CONTENT"
    assert answer.rows==[]
    assert answer.error is None
    assert answer.verification is not None and answer.verification.passed
    assert "trang trang trí" in answer.answer_text.lower()
    assert "Tieng-anh-3-Global-Success-Tap-1.pdf" in answer.answer_text
    assert GRAPH in answer.graphs


def test_nonlesson_proof_not_accepted_if_source_scope_is_unrelated():
    assert lookup_verified_nonlesson(FakeFuseki(),graph_uris=["urn:alphamini:kb-v3:grade-catalogue"],page=3) is None


def test_nonlesson_not_claimed_if_scope_has_multiple_hits():
    class Ambiguous(FakeFuseki):
        def query(self,statement):
            original=super().query(statement)
            if 'pageContentStatus "VERIFIED_NONLESSON"' in statement:
                original["results"]["bindings"] *= 2
            return original
    assert lookup_verified_nonlesson(Ambiguous(),graph_uris=[GRAPH],page=3) is None
