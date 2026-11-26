"""Unit/PDF provenance alignment regressions.

The mocked RDF Unit 8 sourcePage points to a Review page. The original PDF
SourceBlock opening and footer provide a stronger, independently verified
anchor. No Unit IDs or titles are hardcoded in production.
"""
from types import SimpleNamespace

from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_keyword_v3 import (
    _UNIT_CAPTION, _unit_sections, answer_unit_keyword_request,
    UnitKeywordRequest,
)

GRAPH = "urn:alphamini:kb-v3:source:" + "c" * 64


def _block(page, number, value, kind="other"):
    return dict(g=GRAPH, pageNum=str(page),
                blockId="d" + "c" * 22 + f"-p{page:04d}-b{number:04d}",
                label=value, kind=kind)


class SourceClient:
    def __init__(self):
        self.queries = []

    def query(self, sparql):
        self.queries.append(sparql)
        if "sourceContentType ?kind" in sparql:
            records = [
                _block(52, 1, "UNIT"), _block(52, 40, "Unit 7 – Timetables"),
                _block(58, 1, "UNIT"),
                _block(58, 38, "56 Unit 8 - My favourite subjects"),
                _block(60, 40, "58 Unit 8 - My favourite subjects"),
                _block(64, 1, "UNIT"),
                _block(64, 40, "Unit 9 Our sports day"),
                _block(76, 1, "Review 2", "heading"),
                _block(77, 45, "Review 2"),
            ]
        else:
            records = [
                _block(60, 11, "We like to listen to songs."),
                _block(76, 3, "Would you like to go to school?"),
                _block(77, 4, "Let's go to the park."),
            ]
        return {"results": {"bindings": records}}


def _service():
    client = SourceClient()
    return SimpleNamespace(
        context=ConversationContext(),
        fuseki=client,
        _graph_index=lambda: SimpleNamespace(
            dataset_graphs=[GRAPH],
            dataset_books={GRAPH: [SimpleNamespace(grade=4, volume=1)]},
        ),
        _bindings_to_rows=lambda records: records,
    )


def _corrupt_rdf_ranges():
    return {GRAPH: [
        dict(first=52, number=7),
        dict(first=76, number=8),  # WRONG: real PDF page 76 is Review 2.
        dict(first=64, number=9),
    ]}


def test_unit8_recovered_from_source_opening_and_footer():
    s = _service()
    item = _unit_sections(s, [GRAPH], _corrupt_rdf_ranges())[GRAPH]["sections"]
    assert (58, "unit", 8, "My favourite subjects") in item
    assert (76, "break", None, None) in item
    assert not any(p == 76 and kind == "unit"
                   for p, kind, _, _ in item)
    assert len(s.fuseki.queries) == 2
    assert "VALUES ?g" in s.fuseki.queries[0]


def test_review_pages_do_not_inherit_last_unit(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_keyword_v3._source_ranges",
        lambda *_: _corrupt_rdf_ranges(),
    )
    service = _service()
    result = answer_unit_keyword_request(
        service,
        "Find 10 units containing the word to in grade 4 volume 1",
        UnitKeywordRequest(word="to", count=10, grade=4, volume=1),
    )
    assert result.error is None
    assert len(result.rows) == 1
    row = result.rows[0]
    assert row["unit"] == "Unit 8 – My favourite subjects"
    assert row["unit_start_page"] == "58"
    assert row["page"] == "60"
    assert row["display_label"] == "We like to listen to songs."
    assert "Review 2" not in result.answer_text
    assert "trang PDF 60" in result.answer_text
    assert "Unit bắt đầu trang 58" in result.answer_text
    assert len(service.fuseki.queries) == 3



def test_grade6_volume2_verified_chapter_titles_override_phantom_index_units():
    """Weak TOC Unit anchors must not survive when source title proof exists."""
    class VerifiedClient(SourceClient):
        def query(self,sparql):
            if "unitVerifiedTitle" in sparql:
                self.queries.append(sparql)
                records=[
                    {
                        "g":GRAPH,"num":"7","title":"TIMETABLES",
                        "headerText":"Timetables","pageNum":"52",
                        "blockId":_block(52,1,"UNIT")["blockId"],
                    },
                    {
                        "g":GRAPH,"num":"8","title":"MYFAVOURITESUBJECTS",
                        "headerText":"My favourite subjects","pageNum":"58",
                        "blockId":_block(58,1,"UNIT")["blockId"],
                    },
                ]
                return {"results":{"bindings":records}}
            return super().query(sparql)
    s=_service()
    s.fuseki=VerifiedClient()
    info=_unit_sections(s,[GRAPH],{
        GRAPH:[
            dict(first=52,number=1),  # Phantom Unit from BookMap.
            dict(first=52,number=7),
            dict(first=58,number=8),
            dict(first=64,number=9),  # Not independently verified here.
        ]
    })[GRAPH]
    units=[x for x in info["sections"] if x[1]=="unit"]
    assert units==[
        (52,"unit",7,"Timetables"),
        (58,"unit",8,"My favourite subjects"),
    ]
    assert any(x[1]=="break" for x in info["sections"])
    assert 1 not in [x[2] for x in units]
    assert 9 not in [x[2] for x in units]
    assert len(s.fuseki.queries)==2

def test_concatenated_printed_page_number_does_not_lose_title():
    m = _UNIT_CAPTION.search("44Unit 6 - Our school facilities")
    assert m is not None
    assert m.group(1) == "6"
    assert m.group(2) == "Our school facilities"
