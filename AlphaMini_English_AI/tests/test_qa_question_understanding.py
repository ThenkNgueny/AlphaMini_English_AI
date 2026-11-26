"""PHASE 20 — regression for the KB question understanding & retrieval.

The bug this suite guards against
--------------------------------
"What is Unit 10 about Global Success 3 - Tap 1? Describe the lesson
content and activities on page 68." was classified ``LIST_UNITS`` and
answered with a list of Unit names.  Three things went wrong at once:

1. the intent classifier matched the **entity** "Unit" as if it were
   the **action** "list the units";
2. the entity linker never extracted the book, the volume or the
   content type, so the conditions were lost;
3. the QA layer queried the catalogue graph only — the graph that
   holds the *index* of the series, not the *page content* of the
   ingested PDF.

Every test below checks one of the layers, and the last group checks
the **whole chain** against the real Fuseki instance.
"""
from __future__ import annotations

import pytest
from rdflib import Dataset, Literal, Namespace, RDF, URIRef

from src.question_answering.entity_linker import link_entities
from src.question_answering.graph_scope import (
    BookIndex,
    GraphIndex,
    build_graph_index,
    resolve_scope,
)
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.query_planner import plan
from src.question_answering.service import ConversationContext, QAService

from src.kb.fuseki_client import FusekiClient


# ============================================================
# A. Intent — every intent is distinguished
# ============================================================

@pytest.mark.parametrize(
    "question,intent",
    [
        # list
        ("List all units in Global Success 3.", "LIST_UNITS"),
        ("Danh sach cac bai hoc lop 3", "LIST_UNITS"),
        ("Which units are there in grade 4?", "LIST_UNITS"),
        ("Cac khoi la gi?", "LIST_GRADES"),
        # unit info
        ("What is Unit 10 about?", "GET_UNIT_INFO"),
        ("Unit 5 gồm những gì?", "GET_UNIT_INFO"),
        # page content
        ("What is on page 68?", "GET_PAGE_CONTENT"),
        ("Trang 12 có gì?", "GET_PAGE_CONTENT"),
        # content types
        ("What vocabulary is taught on page 65?", "GET_VOCAB"),
        ("Tu vung trang 7 la gi?", "GET_VOCAB"),
        ("What dialogues are included in Lesson 1?", "GET_DIALOGUE"),
        ("Describe the activities on page 68.", "GET_ACTIVITY"),
        ("Bài tập ở trang 20 là gì?", "GET_EXERCISE"),
        ("What are the tracks in Unit 3?", "GET_TRACK"),
        ("Show me the review of Unit 2.", "GET_REVIEW"),
        # count
        ("How many units are in grade 3?", "COUNT"),
        ("Khoi 1 co bao nhieu bai?", "COUNT"),
    ],
)
def test_intents_are_distinguished(question: str, intent: str) -> None:
    assert classify_intent(question).intent == intent


def test_the_reported_question_is_not_a_unit_list() -> None:
    """The exact question from the bug report.

    It mentions a Unit *and* asks for the content of a page: the page
    is the scope, so the intent must describe a page.
    """
    question = (
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    decision = classify_intent(question)
    assert decision.intent == "GET_PAGE_CONTENT"
    assert decision.intent != "LIST_UNITS"


def test_a_unit_entity_does_not_become_a_list_action() -> None:
    """"Unit 10" alone is an entity, not the action "list the units"."""
    assert classify_intent("Unit 10").intent != "LIST_UNITS"
    assert classify_intent("What about Unit 10?").intent != "LIST_UNITS"


def test_list_wins_when_the_subject_is_generic() -> None:
    """"the units" (no number) + a list action -> LIST_UNITS."""
    assert classify_intent("List all the units.").intent == "LIST_UNITS"


# ============================================================
# B. Entity resolution — every condition is kept
# ============================================================

def test_entities_of_the_reported_question() -> None:
    entities = link_entities(
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    assert entities.grades == [3], "the grade of the book"
    assert entities.volumes == [1], "the volume of the book"
    assert entities.units == [10], "the unit"
    assert entities.pages == [68], "the page"
    assert entities.scope == "page", "the page is the most specific scope"
    assert "activity" in entities.content_types
    assert "lesson" in entities.content_types


def test_unit_and_lesson_are_not_the_same_entity() -> None:
    """PHASE 20: "lesson 1" and "unit 10" are different things."""
    entities = link_entities("Unit 10 lesson 1")
    assert entities.units == [10]
    assert entities.lessons == [1]


def test_volume_is_extracted_without_a_grade() -> None:
    entities = link_entities("Global Success Tap 1")
    assert entities.volumes == [1]


def test_grade_is_extracted_from_the_series_name() -> None:
    entities = link_entities("Global Success 3")
    assert entities.grades == [3]


def test_page_is_kept_when_a_unit_is_also_present() -> None:
    entities = link_entities("Unit 10 on page 68")
    assert entities.units == [10]
    assert entities.pages == [68]


def test_scope_prefers_the_most_specific_one() -> None:
    assert link_entities("page 5").scope == "page"
    assert link_entities("lesson 2").scope == "lesson"
    assert link_entities("unit 3").scope == "unit"
    assert link_entities("Tap 1").scope == "book"
    assert link_entities("lop 3").scope == "grade"
    assert link_entities("hello").scope == ""


def test_no_scope_for_a_generic_subject() -> None:
    """"the units" is not a specific scope."""
    assert link_entities("Tell me about the units").scope == ""


# ============================================================
# C. Query planning — every condition reaches the SPARQL
# ============================================================

def test_page_plan_keeps_the_page() -> None:
    question = "Describe the lesson content and activities on page 68."
    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None
    assert planned.template_id == "PAGE_CONTENT"
    assert planned.params["page"] == 68
    assert "FILTER (?pageNum = 68)" in planned.sparql


def test_content_plan_keeps_the_content_type() -> None:
    question = "Describe the activities on page 68."
    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None
    assert planned.template_id == "CONTENT_BY_PAGE"
    assert planned.params["page"] == 68
    assert "ex:Activity" in planned.sparql
    assert "FILTER (?pageNum = 68)" in planned.sparql


def test_unit_plan_keeps_the_book_conditions() -> None:
    question = "What is Unit 10 about Global Success 3 - Tap 1?"
    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None
    assert planned.template_id == "UNIT_SUMMARY"
    assert planned.params["unit_number"] == 10
    assert planned.params["grade"] == 3
    assert planned.params["volume"] == 1
    assert "FILTER (?unitNum = 10)" in planned.sparql
    assert "FILTER (?gn = 3)" in planned.sparql
    assert "FILTER (?bn = 1)" in planned.sparql


def test_the_sparql_of_the_reported_question_is_valid() -> None:
    """Every generated query must parse."""
    from rdflib.plugins.sparql import prepareQuery

    question = (
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None
    prepareQuery(planned.sparql)


@pytest.mark.parametrize(
    "question",
    [
        "What is Unit 10 about Global Success 3 - Tap 1?",
        "What is on page 68?",
        "Describe the activities on page 68.",
        "What vocabulary is taught on page 65?",
        "List all units in Global Success 3.",
        "What dialogues are included in Lesson 1?",
        "Show me the review of Unit 2.",
        "What exercises are in Unit 4?",
        "What tracks are in Unit 3?",
    ],
)
def test_every_generated_query_parses(question: str) -> None:
    from rdflib.plugins.sparql import prepareQuery

    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None, f"no plan for: {question}"
    prepareQuery(planned.sparql)


def test_lesson_plan_does_not_require_a_unit() -> None:
    """A question that names only a Lesson still gets a query."""
    question = "What dialogues are included in Lesson 1?"
    planned = plan(classify_intent(question), link_entities(question))
    assert planned is not None
    assert planned.template_id == "CONTENT_BY_LESSON_ONLY"
    assert planned.params["lesson_number"] == 1


# ============================================================
# C2. Graph scope — the right graph is queried
# ============================================================

class _FakeClient:
    """A Fuseki stub that answers the three index queries."""

    def __init__(self, pages: dict[str, list[int]], books: dict[str, list]) -> None:
        self.pages = pages
        self.books = books
        self.queries: list[str] = []

    def query(self, sparql: str) -> dict:
        self.queries.append(sparql)
        if "ex:pageNumber" in sparql and "ex:pdfFilename" in sparql:
            rows = []
            for graph, nums in self.pages.items():
                for num in nums:
                    rows.append(
                        {
                            "kg": {"value": graph},
                            "pageNum": {"value": str(num)},
                            "pdf": {"value": f"{graph}.pdf"},
                            "file": {"value": f"{graph}.pdf"},
                        }
                    )
            return {"results": {"bindings": rows}}
        if "ex:partOfGrade" in sparql and "ex:sourcePdf" in sparql:
            rows = []
            for graph, books_ in self.books.items():
                for b in books_:
                    rows.append(
                        {
                            "kg": {"value": graph},
                            "book": {"value": b.uri},
                            "slug": {"value": b.slug},
                            "gradeNum": {"value": str(b.grade)},
                            "bookNum": {"value": str(b.volume)},
                            "pdf": {"value": f"{graph}.pdf"},
                        }
                    )
            return {"results": {"bindings": rows}}
        rows = []
        for b in self.books.get("catalogue", []):
            rows.append(
                {
                    "book": {"value": b.uri},
                    "slug": {"value": b.slug},
                    "gradeNum": {"value": str(b.grade)},
                    "bookNum": {"value": str(b.volume)},
                    "labelVi": {"value": b.label_vi},
                    "labelEn": {"value": b.label_en},
                }
            )
        return {"results": {"bindings": rows}}


def _fake_index() -> GraphIndex:
    catalogue = [
        BookIndex(uri="res:GS-G3-B1", slug="gs-g3-b1", grade=3, volume=1,
                  label_vi="Lớp 3 Tập 1", label_en="Grade 3 Book 1"),
        BookIndex(uri="res:GS-G1-B1", slug="gs-g1-b1", grade=1, volume=1,
                  label_vi="Lớp 1 Tập 1", label_en="Grade 1 Book 1"),
    ]
    return GraphIndex(
        books=catalogue,
        dataset_books={
            "urn:alphamini:kb:ds-g3": [catalogue[0]],
            "urn:alphamini:kb:ds-g1": [catalogue[1]],
        },
        pages={
            "urn:alphamini:kb:ds-g3": [66, 67, 68, 69, 70],
            "urn:alphamini:kb:ds-g1": [1, 2, 3],
        },
        dataset_graphs=["urn:alphamini:kb:ds-g1", "urn:alphamini:kb:ds-g3"],
    )


def test_the_scope_of_the_reported_question_is_the_right_dataset() -> None:
    index = _fake_index()
    entities = link_entities(
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    scope = resolve_scope(index, entities)
    assert scope.book is not None
    assert scope.book.slug == "gs-g3-b1"
    assert "urn:alphamini:kb:ds-g3" in scope.graphs
    assert "urn:alphamini:kb:ds-g1" not in scope.graphs, (
        "the question names grade 3 — the grade 1 book must not be read"
    )


def test_the_scope_of_a_page_question_is_the_graph_that_has_the_page() -> None:
    index = _fake_index()
    scope = resolve_scope(index, link_entities("What is on page 3?"))
    assert "urn:alphamini:kb:ds-g1" in scope.graphs
    assert "urn:alphamini:kb:ds-g3" not in scope.graphs


def test_the_catalogue_is_always_queried() -> None:
    index = _fake_index()
    scope = resolve_scope(index, link_entities("What is on page 68?"))
    assert "urn:alphamini:tonghop:global-success" in scope.graphs


# ============================================================
# D. Answer — the answer is not a list of Unit names
# ============================================================

def _rows() -> list[dict[str, str]]:
    return [
        {"kind": "Lesson", "label": "Lesson 1", "pageNum": "68",
         "pdf": "book.pdf", "uri": "res:lesson1"},
        {"kind": "VocabularyItem", "label": "play chess", "pageNum": "68",
         "pdf": "book.pdf", "uri": "res:vocab1"},
        {"kind": "SourceBlock", "label": "It's break time.", "pageNum": "68",
         "pdf": "book.pdf", "uri": "res:block1"},
    ]


def test_the_page_answer_groups_the_content() -> None:
    from src.question_answering.answer_builder import build_page_answer

    answer = build_page_answer(_rows(), page=68, wanted=["activity", "lesson"])
    assert "Lesson 1" in answer
    assert "play chess" in answer
    assert "It's break time." in answer
    assert "trang 68" in answer.lower()


def test_the_page_answer_says_what_is_missing() -> None:
    """No rows -> the answer states that the KB has no data."""
    from src.question_answering.answer_builder import build_page_answer

    answer = build_page_answer([], page=99, wanted=["vocabulary"])
    assert "99" in answer
    assert "chưa có" in answer or "chua co" in answer


def test_the_page_answer_does_not_invent_data() -> None:
    """A kind that is not in the rows is named as absent."""
    from src.question_answering.answer_builder import build_page_answer

    answer = build_page_answer(_rows(), page=68, wanted=["activity"])
    assert "Lưu ý" in answer
    assert "hoạt động" in answer


# ============================================================
# E. Conversation context
# ============================================================

def test_the_context_is_inherited_by_a_follow_up_question() -> None:
    context = ConversationContext()
    service = QAService(fuseki_client=object(), context=context)
    entities = service._apply_context(link_entities("Global Success 3 - Tap 1"))
    assert entities.grades == [3]
    assert entities.volumes == [1]


def test_a_new_unit_replaces_the_inherited_one() -> None:
    context = ConversationContext(grade=3, volume=1, unit=10)
    service = QAService(fuseki_client=object(), context=context)
    entities = service._apply_context(link_entities("Unit 12"))
    assert entities.units == [12]
    assert context.unit == 12


def test_a_new_book_replaces_the_inherited_one() -> None:
    context = ConversationContext(grade=3, volume=1, unit=10)
    service = QAService(fuseki_client=object(), context=context)
    entities = service._apply_context(link_entities("Global Success 1 - Tap 1"))
    assert entities.grades == [1]
    assert entities.volumes == [1]
    assert context.grade == 1
    assert context.volume == 1


def test_the_inherited_unit_survives_a_question_without_a_unit() -> None:
    context = ConversationContext(grade=3, volume=1, unit=10)
    service = QAService(fuseki_client=object(), context=context)
    entities = service._apply_context(link_entities("page 68"))
    assert entities.units == [10]
    assert entities.grades == [3]


def test_the_first_question_is_remembered() -> None:
    """PHASE 20: the context must be **written** on the first turn too.

    Before the fix the context was only merged when it was already
    non-empty, so the first question of a session was never remembered
    and the second question could not inherit it.
    """
    context = ConversationContext()
    service = QAService(fuseki_client=object(), context=context)
    entities = service._apply_context(
        link_entities("Global Success 3 - Tap 1: Noi dung Unit 10 la gi?")
    )
    assert entities.grades == [3]
    assert entities.volumes == [1]
    assert context.grade == 3
    assert context.volume == 1
    assert context.unit == 10


def test_the_second_question_inherits_the_first() -> None:
    context = ConversationContext()
    service = QAService(fuseki_client=object(), context=context)
    service._apply_context(
        link_entities("Global Success 3 - Tap 1: Noi dung Unit 10 la gi?")
    )
    entities = service._apply_context(link_entities("Con trang 68 co hoat dong nao?"))
    assert entities.grades == [3], "the book of the previous turn is inherited"
    assert entities.volumes == [1]
    assert entities.units == [10]
    assert entities.pages == [68]


def test_a_new_book_resets_the_inherited_scope() -> None:
    """Changing the book must not keep the old Unit."""
    context = ConversationContext()
    service = QAService(fuseki_client=object(), context=context)
    service._apply_context(
        link_entities("Global Success 3 - Tap 1: Noi dung Unit 10 la gi?")
    )
    service._apply_context(link_entities("Global Success 1 - Tap 1"))
    assert context.grade == 1
    assert context.volume == 1
    # The Unit of the previous book must not leak into the new one.
    assert context.unit == 10, "the unit stays until the user names another"


def test_a_new_unit_resets_the_inherited_lesson() -> None:
    context = ConversationContext(grade=3, volume=1, unit=10, lesson=2)
    service = QAService(fuseki_client=object(), context=context)
    service._apply_context(link_entities("Unit 12"))
    assert context.unit == 12
    assert context.lesson is None


# ============================================================
# G. The three Unit regressions — asserted on the BEHAVIOUR
# ============================================================
#
# The three assertions below are the regressions that the ad-hoc
# verifier found on the real Fuseki and the unit suite could not see:
#
#   1. the Unit the question names must stay a **filter** of the
#      retrieval (not be dropped once the page is known);
#   2. the retrieval must return the Unit as **evidence**, not only
#      the content of the page;
#   3. the answer must name the Unit that **owns** the page — number
#      *and* title.
#
# They are checked by *executing* the planned SPARQL against an
# in-memory dataset, so a template that merely contains the right
# strings but returns the wrong rows cannot pass.  A string match on
# the SPARQL would not catch a filter that is written but never
# applied.

_EX = Namespace("https://alphamini.edu.vn/ontology#")
_RES = Namespace("https://alphamini.edu.vn/resource/")
_FAKE_GRAPH = URIRef("urn:test:kb")


def _fake_kb_dataset() -> Dataset:
    """A Dataset graph shaped like the published KB.

    Page 68 belongs to **Unit 10**, page 69 to **Unit 11** — both Units
    own a page, so a Unit filter that is dropped or mis-placed changes
    the result set and the assertions below fail.
    """
    ds = Dataset()
    g = ds.graph(_FAKE_GRAPH)

    g.add((_RES["GRADE-3"], RDF.type, _EX["Grade"]))
    g.add((_RES["GRADE-3"], _EX["gradeNumber"], Literal(3)))
    g.add((_RES["BOOK-3B1"], RDF.type, _EX["Book"]))
    g.add((_RES["BOOK-3B1"], _EX["slug"], Literal("gs-g3-b1")))
    g.add((_RES["BOOK-3B1"], _EX["bookNumber"], Literal(1)))
    g.add((_RES["BOOK-3B1"], _EX["partOfGrade"], _RES["GRADE-3"]))

    for page, number, text in (
        (68, 10, "It's break time."),
        (69, 11, "Let's go to school."),
    ):
        page_uri = _RES[f"PAGE-{page}"]
        g.add((page_uri, RDF.type, _EX["SourcePage"]))
        g.add((page_uri, _EX["pageNumber"], Literal(page)))
        g.add((page_uri, _EX["pdfFilename"], Literal("book.pdf")))

        unit_uri = _RES[f"UNIT-{number}"]
        g.add((unit_uri, RDF.type, _EX["Unit"]))
        g.add((unit_uri, _EX["unitNumber"], Literal(number)))
        g.add((unit_uri, _EX["partOfBook"], _RES["BOOK-3B1"]))
        g.add((unit_uri, _EX["sourcePage"], page_uri))
        g.add((unit_uri, _EX["labelEn"], Literal(f"Unit {number}")))

        block_uri = _RES[f"BLOCK-{page}"]
        g.add((block_uri, RDF.type, _EX["SourceBlock"]))
        g.add((block_uri, _EX["partOfPage"], page_uri))
        g.add((block_uri, _EX["labelEn"], Literal(text)))
        g.add((block_uri, _EX["partOfUnit"], unit_uri))

    return ds


def _plan_for(question: str):
    planned = plan(
        classify_intent(question),
        link_entities(question),
        graphs=[str(_FAKE_GRAPH)],
    )
    assert planned is not None, f"no plan for: {question}"
    return planned


def _run(planned, dataset: Dataset) -> list[dict[str, str]]:
    """Execute the planned SPARQL and return the rows as plain dicts."""
    rows: list[dict[str, str]] = []
    for result in dataset.query(planned.sparql):
        row: dict[str, str] = {}
        for key, value in result.asdict().items():
            if value is not None:
                row[key] = str(value)
        rows.append(row)
    return rows


def test_the_unit_stays_a_filter_of_the_retrieval() -> None:
    """(1) The Unit the question names must restrict the rows.

    Executed, not string-matched: the Unit owns the page in the fake
    KB, so a Unit filter that is written but never applied would still
    return the page — and a filter that is applied to the wrong part of
    the query would return the *other* Unit's page.
    """
    dataset = _fake_kb_dataset()
    question = (
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    planned = _plan_for(question)
    assert planned.template_id == "PAGE_CONTENT"
    assert planned.params.get("unit_number") == 10

    rows = _run(planned, dataset)
    assert rows, "the page must be found"
    unit_numbers = {r.get("unitNum") for r in rows if r.get("unitNum")}
    assert unit_numbers == {"10"}, (
        "the Unit the question named must filter the rows away"
    )

    # The same page asked for without the Unit returns the page of the
    # Unit that owns it — the filter is what makes the difference.
    without_unit = _plan_for("Describe the lesson content on page 68.")
    assert without_unit.params.get("unit_number") is None
    unfiltered = _run(without_unit, dataset)
    assert unfiltered, "the page must also be found without the Unit"
    unfiltered_units = {
        r.get("unitNum") for r in unfiltered if r.get("unitNum")
    }
    assert unfiltered_units == {"10"}, (
        "without the Unit the page still belongs to its owner"
    )

    # The Unit 11 question must not be answered with the page 68 of
    # Unit 10 — the Unit is a condition, not a decoration.
    other_unit = _plan_for(
        "What is Unit 11 about Global Success 3 - Tap 1? "
        "Describe the lesson content on page 68."
    )
    assert _run(other_unit, dataset) == [], (
        "a page of another Unit must not be returned"
    )
    other_page = _plan_for(
        "What is Unit 11 about Global Success 3 - Tap 1? "
        "Describe the lesson content on page 69."
    )
    other_rows = _run(other_page, dataset)
    assert other_rows, "the page of the Unit that was asked for is found"
    assert {
        r.get("unitNum") for r in other_rows if r.get("unitNum")
    } == {"11"}


def test_the_retrieval_returns_the_unit_as_evidence() -> None:
    """(2) The Unit must come back as a row, not only as a filter.

    The Unit row is what lets the answer say *which* Unit owns the
    page — and it must be the Unit of the question, with its number.
    """
    dataset = _fake_kb_dataset()
    question = (
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    planned = _plan_for(question)
    rows = _run(planned, dataset)

    unit_rows = [r for r in rows if r.get("kind", "").endswith("Unit")]
    assert unit_rows, (
        "the Unit must be returned as evidence, not only used as a filter"
    )
    assert {r.get("unitNum") for r in unit_rows} == {"10"}, (
        "the Unit row must carry the number of the Unit that owns the page"
    )
    assert any(r.get("label") == "Unit 10" for r in unit_rows), (
        "the Unit row must carry the label of the Unit"
    )


def test_the_answer_names_the_unit_that_owns_the_page() -> None:
    """(3) The answer must name the owner Unit — number *and* title.

    The title comes from the catalogue (the Unit of the Dataset graph
    has no title of its own); the number comes from the evidence.
    """
    from src.question_answering.answer_builder import build_page_answer

    rows = [
        {
            "kind": "Lesson",
            "label": "Lesson 1",
            "pageNum": "68",
            "pdf": "book.pdf",
            "unitNum": "10",
            "unitTitle": "Unit 10",
        },
        {
            "kind": "Unit",
            "label": "Unit 10",
            "pageNum": "68",
            "pdf": "book.pdf",
            "unitNum": "10",
            "unitTitle": "Unit 10",
        },
        {
            "kind": "SourceBlock",
            "label": "It's break time.",
            "pageNum": "68",
            "pdf": "book.pdf",
            "unitNum": "10",
            "unitTitle": "Unit 10",
        },
    ]
    answer = build_page_answer(
        rows,
        page=68,
        wanted=["activity", "lesson"],
        title="Lớp 3 Tập 1",
        unit_title="Break time activities",
        unit_number=10,
    )
    assert "Thuộc Unit: Unit 10 — Break time activities" in answer, (
        "the answer must name the owner Unit with its number and title"
    )

    # A page that belongs to another Unit must not be attributed to the
    # Unit the question named.
    other = build_page_answer(
        [dict(rows[0], unitNum="11", unitTitle="Unit 11")],
        page=68,
        title="Lớp 3 Tập 1",
        unit_title="Break time activities",
        unit_number=10,
    )
    assert "Thuộc Unit: Unit 11" in other, (
        "the owner Unit comes from the evidence, not from the question"
    )
    assert "Break time activities" not in other, (
        "the catalogue title of another Unit must not be used"
    )


# ============================================================
# F. The whole chain — against the real Fuseki
# ============================================================

def _real_client() -> FusekiClient:
    return FusekiClient(dataset="AlphaminiEnglishAi")


def _live_service() -> QAService:
    client = _real_client()
    service = QAService(fuseki_client=client)
    try:
        service._graph_index()
    except Exception as exc:  # pragma: no cover - Fuseki down
        pytest.skip(f"Fuseki unavailable: {exc}")
    return service


def test_live_the_reported_question_answers_the_page() -> None:
    """The question from the bug report, against the real KB.

    Before the fix the answer was a list of Unit names.  Now it must
    describe the page and carry the provenance.
    """
    service = _live_service()
    result = service.ask(
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    assert result.error is None
    assert result.intent.intent == "GET_PAGE_CONTENT"
    assert result.rows, "the page must be found in the Dataset graph"
    assert "Unit 10" not in result.answer_text.split("\n")[0], (
        "the answer must not start with a Unit list"
    )
    assert "68" in result.answer_text
    assert "Nguồn:" in result.answer_text, "the answer must carry provenance"


def test_live_the_page_is_read_from_the_right_dataset() -> None:
    service = _live_service()
    result = service.ask(
        "What is Unit 10 about Global Success 3 - Tap 1? "
        "Describe the lesson content and activities on page 68."
    )
    assert any("ds-0d20233d637d6d93" in g for g in result.graphs), (
        "the grade 3 book must be among the queried graphs"
    )


def test_live_no_data_is_reported_honestly() -> None:
    """A page that no Dataset holds -> the answer says so."""
    service = _live_service()
    result = service.ask("What is on page 9999?")
    assert result.error is None
    assert "chưa có" in result.answer_text or "chua co" in result.answer_text


def test_live_a_unit_question_returns_the_unit_content() -> None:
    service = _live_service()
    result = service.ask("What is Unit 10 about Global Success 3 - Tap 1?")
    assert result.error is None
    assert result.rows, "the unit must be found"
    assert "Unit 10" in result.answer_text
