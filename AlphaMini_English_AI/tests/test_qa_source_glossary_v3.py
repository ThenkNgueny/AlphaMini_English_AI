"""Regression: actual Global Success scanned glossary cells stay joined by page + bbox
and are read back from isolated Fuseki before being presented to NLP QA.
"""
from pathlib import Path
import json

from src.ingestion.grade_collections import build_collections
from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.source_glossary_v3 import (
    _visually_checked_overrides, glossary_rows_for_term, _sparql_for_source_cells,
)


def _rows(term):
    result = []
    for group in build_collections()["collections"]:
        for source in group["children"]:
            data = json.loads(
                (Path("data/datasets") / source["dataset_id"] / "dataset.json").read_text(encoding="utf8")
            )
            result.extend(glossary_rows_for_term(
                data, term, grade=group["grade"], volume=source["volume"],
            ))
    return result


def test_vietnamese_and_english_word_meaning_pronunciation_communications():
    cases = {
        "Từ book có nghĩa và giao tiếp là gì": "GET_WORD_ENTRY",
        'Từ "book" có nghĩa và cách phát âm là gì?': "GET_WORD_ENTRY",
        "Từ book nghĩa là gì?": "GET_WORD_MEANING",
        "book là gì?": "GET_WORD_MEANING",
        "What does the word book mean?": "GET_WORD_MEANING",
        "How do you pronounce book?": "GET_WORD_PRONUNCIATION",
        "Cách đọc của book": "GET_WORD_PRONUNCIATION",
        "Phiên âm của book là gì?": "GET_WORD_PRONUNCIATION",
        "Từ book phát âm như thế nào?": "GET_WORD_PRONUNCIATION",
        "Từ book giao tiếp dùng như thế nào?": "GET_WORD_USAGE",
        "Từ book xuất hiện ở những trang nào?": "FIND_WORD_OCCURRENCES",
        "Tất cả những lần xuất hiện của từ book có cùng một nghĩa không?": "COMPARE_WORD_SENSE",
    }
    for question, intent in cases.items():
        parsed = parse_lexical_question(question)
        assert parsed is not None, question
        assert parsed.intent == intent, (question, parsed)
        assert parsed.term == "book"
        assert classify_intent(question).intent == intent



def test_single_word_ner_distinguishes_six_from_generic_vocabulary_lists():
    """Both screenshot prompts must route to ONE source-backed lexical entry."""
    examples = {
        'Từ " Six" Có nghĩa và cách đọc là gì ?': ("GET_WORD_ENTRY", "six"),
        'Từ " Six " Có nghĩa và cách đọc là gì ?': ("GET_WORD_ENTRY", "six"),
        "Từ “ Six ” có nghĩa và cách đọc là gì?": ("GET_WORD_ENTRY", "six"),
        "Từ vựng six là gì": ("GET_WORD_MEANING", "six"),
        "Từ vựng SIX có nghĩa và cách đọc thế nào?": ("GET_WORD_ENTRY", "six"),
        "Từ Six nghĩa là gì?": ("GET_WORD_MEANING", "six"),
        "Từ vựng six phát âm như thế nào?": ("GET_WORD_PRONUNCIATION", "six"),
        "Từ vựng six xuất hiện ở trang nào?": ("FIND_WORD_OCCURRENCES", "six"),
    }
    for question, (expected_intent, word) in examples.items():
        parsed = parse_lexical_question(question)
        assert parsed is not None, question
        assert (parsed.intent, parsed.term) == (expected_intent, word)
        assert classify_intent(question).intent == expected_intent


def test_word_ner_preserves_list_requests_for_grade_unit_page_and_count():
    for question in (
        "Lấy 5 từ vựng?",
        "Cho tôi 5 từ vựng lớp 3 tập 1",
        "Từ vựng lớp 3 là gì?",
        "Từ vựng Unit 3 có những gì?",
        "Từ vựng trang 20 lớp 4",
        "Liệt kê các từ vựng trong Lesson 2",
    ):
        assert parse_lexical_question(question) is None, question
        assert classify_intent(question).intent == "GET_VOCAB", question


def test_six_is_scanned_glossary_headword_and_ipa_is_not_gold_verified():
    rows = _rows("six")
    assert len(rows) >= 1
    source = next(r for r in rows if r.grade == 1 and r.volume == 1 and r.page == 75)
    assert source.word == "six"
    assert source.meaning_ocr == "sáu (6)"
    assert source.ipa_ocr == "/sıks/"
    assert all(block_id and text for _kind, block_id, text in source.parts)
    meaning_fix, ipa_fix, verified = _visually_checked_overrides(source)
    assert not verified
    assert meaning_fix is None and ipa_fix is None


def test_two_real_books_book_meaning_and_ipa_from_same_row():
    found = _rows("book")
    assert {(r.grade, r.volume, r.page) for r in found} == {(1, 1, 74), (3, 1, 78)}
    assert all(r.word == "book" for r in found)
    assert all(r.meaning_ocr == "quyn sách" for r in found)
    assert all(r.ipa_ocr for r in found)
    assert all(len(r.parts) >= 3 for r in found)
    for row in found:
        meaning, ipa, checked = _visually_checked_overrides(row)
        assert checked
        assert meaning == "quyển sách"
        assert ipa == "/bʊk/"
        assert row.source_sha256 and row.graph_uri.endswith(row.source_sha256)
        assert all(block_id.endswith(("b0017", "b0018", "b0019", "b0026", "b0027", "b0028", "b0029"))
                   for _, block_id, _ in row.parts)


def test_varied_grades_and_ocr_columns_no_neighbor_mix():
    expect = {
        "cat": (2, "con mèo"),
        "football": (2, None),
        "bike": (2, None),
        "activity": (1, "hot đng"),
        "actor": (1, "din viên (nam)"),
        "different": (1, "khác bit"),
        "decorate": (1, "trang trí"),
        "bedroom": (1, "phòng ng"),
        "elephant": (1, "con voi"),
    }
    for term, (count, sample) in expect.items():
        # Original fixture counts cover the eight Grade 1-5 textbooks.
        # The 6-12 expansion is additive: identical headwords in newer
        # official books must NOT be treated as duplicate/invalid entries.
        found = [row for row in _rows(term) if row.grade <= 5]
        assert len(found) == count, (term, found)
        assert all(row.ipa_ocr and row.meaning_ocr for row in found), term
        if sample is not None:
            assert any(row.meaning_ocr == sample for row in found), term


def test_source_identifier_is_immutable_for_correction_overlay():
    source = _rows("book")[0]
    altered = type(source)(
        **{**source.__dict__, "parts": tuple(
            (field, block_id, "invented" if field == "meaning" else text)
            for field, block_id, text in source.parts
        )},
    )
    assert _visually_checked_overrides(altered) == (None, None, False)


def test_glossary_query_binds_source_graphs_and_exact_cells_not_unscoped_labels():
    found = _rows("book")
    query = _sparql_for_source_cells(found)
    assert "VALUES (?g ?blockId)" in query
    assert "GRAPH ?g" in query
    assert query.count("urn:alphamini:kb-v3:source:") == sum(len(r.parts) for r in found)
    assert "ex:sourceBlockId" in query and "ex:partOfPage" in query
    assert "book map" not in query.lower()

def test_adjacent_grade5_wordlist_column_cannot_steal_neighbour_ipa():
    """Grade-5 layout interleaves abbreviations and wordlist columns at same y."""
    def b(ident, word, x0, x1, kind="other"):
        return {
            "block_id": ident, "content_type": kind, "normalized_text": word,
            "bbox": [x0, 200, x1, 200, x1, 228, x0, 228],
        }
    dataset = {
        "source_sha256": "a" * 64,
        "source_filename": "Tieng-Anh-5-Global-Success-Tap-2.pdf",
        "pages": [{
            "page_number": 75,
            "blocks": [
                b("heading", "Wordlist", 20, 90, "heading"),
                b("left-label", "adj adjective", 30, 120, "vocabulary"),
                b("right-head", "dairy (n)", 450, 520, "vocabulary"),
                b("right-ipa", "/'deəri/", 580, 652),
                b("right-gloss", "bơ sữa", 700, 775),
            ],
        }],
    }
    assert glossary_rows_for_term(dataset, "adj adjective", grade=5, volume=2) == []
    matched = glossary_rows_for_term(dataset, "dairy", grade=5, volume=2)
    assert len(matched) == 1
    assert matched[0].ipa_ocr == "/'deəri/"
    assert matched[0].meaning_ocr == "bơ sữa"
    assert [field for field, _, _ in matched[0].parts] == [
        "headword", "pronunciation", "meaning"
    ]


def test_sha_dataset_lookup_cache_invalidates_on_file_version(tmp_path):
    """Incremental update must never reuse stale glossary JSON after write."""
    from src.question_answering.source_glossary_v3 import _load_physical_dataset_cached

    sha = "b" * 64
    file = tmp_path / ("ds-" + sha[:16]) / "dataset.json"
    file.parent.mkdir()
    original = {"dataset_id": "ds-" + sha[:16], "source_sha256": sha, "pages": []}
    file.write_text(json.dumps(original), encoding="utf8")
    stat = file.stat()
    first = _load_physical_dataset_cached(str(file), sha, stat.st_mtime_ns, stat.st_size)
    assert first["pages"] == []
    original["pages"] = [{"page_number": 1, "blocks": []}]
    file.write_text(json.dumps(original, indent=2), encoding="utf8")
    stat = file.stat()
    updated = _load_physical_dataset_cached(str(file), sha, stat.st_mtime_ns, stat.st_size)
    assert len(updated["pages"]) == 1
    assert _load_physical_dataset_cached.cache_info().maxsize <= 12

