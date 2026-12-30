"""Deterministic, fail-closed SILVER rubric for AlphaMini CQ source contracts.

Scores machine-observable *facets*, not educational correctness or Gold.
Missing answer references are a FAIL; missing independently approved meaning/IPA
and whole-grade totals with unregistered volumes are UNSCORABLE, not zeros.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

RUBRIC_VERSION = "competency_source_contract_v2.1"
VERDICTS = ("PASS", "FAIL", "UNSCORABLE")
SOURCE_ONLY = "SILVER_SOURCE_CONTRACT"
SAFETY_ONLY = "SILVER_ABSTENTION_SAFETY"
NO_SCORE = "NOT_INDEPENDENTLY_JUDGEABLE"


def _norm(value: Any) -> str:
    surface = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", surface, flags=re.UNICODE)).strip()


def _contains(text: str, term: Any) -> bool:
    haystack, needle = _norm(text), _norm(term)
    return bool(needle) and needle in haystack


def _num(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    match = re.fullmatch(r"\s*(?:unit\s*)?(\d+)\s*", str(value or ""), flags=re.I)
    return int(match.group(1)) if match else None


def _rows(response: dict) -> list[dict]:
    values = response.get("rows") or []
    return [r for r in values if isinstance(r, dict)] if isinstance(values, list) else []


def _row_key(row: dict) -> tuple:
    graph = str(row.get("graph") or row.get("source_graph") or "")
    sha = graph.rsplit(":", 1)[-1].lower()
    return (sha, _num(row.get("page")),
            str(row.get("block") or row.get("block_id") or ""))


def _has_ref(rows: list[dict], ref: dict) -> bool:
    target = (ref.get("source_sha256"), _num(ref.get("page")),
              str(ref.get("block_id") or ref.get("block") or ""))
    return any(_row_key(row) == target for row in rows)


def _grade_row(rows: list[dict], expected: dict, grade: int, volume: int,
               source_sha256: str | None) -> bool:
    for row in rows:
        if (_num(row.get("grade")) != grade or
            _num(row.get("volume")) != volume or
            _num(row.get("unit_number") or row.get("unit")) != _num(expected.get("unit")) or
            _norm(row.get("unit_title")) != _norm(expected.get("title"))):
            continue
        if source_sha256 and _row_key(row)[0] == source_sha256:
            return True
    return False


def _case_result(kind: str, verdict: str, checks: dict, *,
                 measure: str = SOURCE_ONLY, reason: str = "") -> dict:
    if verdict not in VERDICTS:
        raise ValueError("INVALID_RUBRIC_VERDICT")
    return {
        "rubric_version": RUBRIC_VERSION,
        "expected_kind": kind,
        "verdict": verdict,
        "measure": measure if verdict != "UNSCORABLE" else NO_SCORE,
        "facet_results": checks,
        "reason": reason,
        "answer_text_coverage_proxy": (
            None if verdict == "UNSCORABLE" else verdict == "PASS"
        ),
    }


def _structured_grade_unit_total(rows: list[dict], grade: int | None,
                                 scope: dict) -> int | None:
    """Recompute the grade total from one exact book-count row per registered slot."""
    if grade is None or scope.get("grade") != grade or scope.get("volume") is not None:
        return None
    books = scope.get("registered_books_by_volume")
    if (not isinstance(books, dict) or not books
            or len(books) != scope.get("configured_slots") or len(rows) != len(books)):
        return None

    def strict_int(value: Any) -> int | None:
        if type(value) is int:
            return value
        return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value) else None

    seen_volumes: set[str] = set()
    seen_graphs: set[str] = set()
    total = 0
    for row in rows:
        v = strict_int(row.get("volume"))
        book = books.get(str(v))
        if (v not in (1, 2) or str(v) in seen_volumes or not isinstance(book, dict)
                or strict_int(row.get("grade")) != grade
                or row.get("kind") != "verified_unit_count"
                or row.get("source_type") != "verified_source_pdf_unit_header"):
            return None
        sha = book.get("source_sha256")
        page_limit = strict_int(book.get("total_pages"))
        if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha) or not page_limit:
            return None
        graph = "urn:alphamini:kb-v3:source:" + sha
        if row.get("graph") != graph or graph in seen_graphs:
            return None

        n = strict_int(row.get("unit_count"))
        sources = row.get("unit_sources")
        if (not n or not 1 <= n <= 50 or strict_int(row.get("count")) != n
                or not isinstance(sources, list) or len(sources) != n):
            return None
        unit_numbers: set[int] = set()
        source_locations: set[tuple[int, str]] = set()
        for item in sources:
            if not isinstance(item, dict):
                return None
            unit = strict_int(item.get("unit"))
            page = strict_int(item.get("page"))
            block = item.get("block")
            if (not unit or not 1 <= unit <= 50 or unit in unit_numbers
                    or not page or not 1 <= page <= page_limit or item.get("graph") != graph
                    or not isinstance(block, str)
                    or not re.fullmatch(rf"d{sha[:24]}-p{page:04d}-b[0-9]{{4,}}", block)
                    or (page, block) in source_locations):
                return None
            unit_numbers.add(unit)
            source_locations.add((page, block))
        if (strict_int(row.get("page")), row.get("block")) not in source_locations:
            return None
        seen_volumes.add(str(v))
        seen_graphs.add(graph)
        total += n
    return total if seen_volumes == set(books) else None


def score_case(case: dict, response: dict, *,
               http_status: int = 200, source_ok: bool = True,
               source_scope: dict | None = None) -> dict:
    """Score strictly from observed output; never from reference alone.

    Source-scope is an independently audited *registered* book/grade record,
    not a substitute for a missing answer from the QA engine.
    """
    expected = case.get("expected") or {}
    kind = expected.get("kind", "")
    rows = _rows(response)
    answer = str(response.get("answer_text") or "")
    anchors = case.get("evidence") or []
    # A verified-lexicon lookup can correctly abstain with a domain-level
    # not-verified sentinel. This is NOT a transport/query exception, and
    # it is NOT a positive claim that the IPA/meaning is correct.
    soft_lexical_abstention = (
        kind == "LEXICAL_MEANING_IPA_REVIEW_REQUIRED"
        and response.get("error") == "glossary_entry_not_verified"
    )
    status_ok = (
        http_status == 200 and source_ok
        and (not response.get("error") or soft_lexical_abstention)
    )
    if not status_ok:
        safety_kinds = {"LEXICAL_MEANING_IPA_REVIEW_REQUIRED",
                        "SOURCE_COVERAGE_STATUS", "CLARIFICATION_REQUIRED"}
        return _case_result(kind, "FAIL", {"api_healthy": False},
                            measure=SAFETY_ONLY if kind in safety_kinds else SOURCE_ONLY,
                            reason="HTTP_ERROR_QUERY_ERROR_OR_INVALID_SOURCE")
    keys = {a["source_sha256"] for a in anchors if a.get("source_sha256")}
    refs = [{"source_sha256": a["source_sha256"],
             "page": a.get("page"), "block_id": a.get("block_id")} for a in anchors]
    matched = sum(_has_ref(rows, ref) for ref in refs)
    has_match = bool(refs) and matched > 0

    if kind == "CONTAINS_SOURCE_TEXT":
        values = expected.get("values") or []
        checks = {"all_expected_text_spans": bool(values) and
                  all(_contains(answer, v) for v in values),
                  "source_anchor": has_match}
        # Page and sentences need a real SourceBlock; title alone can also
        # use a matching verified source row (distinct header block ID).
        if case.get("cq_id") == "CQ01":
            checks["source_anchor"] = (
                has_match or any(_row_key(row)[0] in keys and
                    _contains(str(row.get("unit_title") or ""), values[0])
                    for row in rows if values)
            )
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind == "PAGE_OUTSIDE_SOURCE_PDF":
        page, limit = _num(expected.get("page")), _num(expected.get("last_page"))
        phrase = any(_contains(answer, text) for text in
                     ("không tồn tại", "ngoài phạm vi", "does not exist",
                      "out of range", "outside the pdf", "not exist"))
        checks = {
            "source_range_valid": bool(page and limit and page > limit),
            "page_named": bool(page and re.search(r"(?<!\d)" + str(page) + r"(?!\d)", answer)),
            "last_page_named": bool(limit and re.search(r"(?<!\d)" + str(limit) + r"(?!\d)", answer)),
            "explicit_outside_pdf_reason": phrase,
            "no_invented_page_rows": not rows,
            "page_query_routed": response.get("intent") == "GET_PAGE_CONTENT",
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind == "SOURCE_UNIT_IDENTITY":
        grade, volume = _num(expected.get("grade")), _num(expected.get("volume"))
        checks = {
            "unit_title_present": _contains(answer, expected.get("title")),
            "source_scoped_unit_structured": _grade_row(
                rows, expected, grade, volume,
                case.get("source_sha256") or (refs[0]["source_sha256"] if refs else None)),
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind == "COUNT_FROM_PROFILES_NEEDS_REVIEW":
        # A grade total is scoreable only when *its actual configured books*
        # are fully registered. Grades 7-12 have one book, not two.
        if not source_scope or not source_scope.get("complete"):
            return _case_result(kind, "UNSCORABLE", {},
                                reason="WHOLE_GRADE_UNIT_COUNT_HAS_INCOMPLETE_SOURCE_SCOPE")
        n = _num(expected.get("count"))
        checks = {
            "expected_count_displayed": bool(n is not None and
                  re.search(r"(?<!\d)" + str(n) + r"(?!\d)", answer)),
            "structured_count_matches": bool(n is not None and
                _structured_grade_unit_total(rows, _num(case.get("grade")), source_scope) == n),
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL",
                            checks, reason="SOURCE_PROFILE_COUNT_PENDING_HUMAN_TOC_REVIEW")

    if kind == "SOURCE_OCCURRENCE":
        terms = expected.get("values") or []
        checks = {
            "word_appears": bool(terms) and all(_contains(answer, word) for word in terms),
            "sourceblock_identity": has_match,
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind == "LEXICAL_MEANING_IPA_REVIEW_REQUIRED":
        # No correct IPA or meaning exists in the reference fixture. It is
        # logically impossible to award positive lexical correctness.
        if expected.get("verified_ipa") or expected.get("verified_meaning"):
            return _case_result(kind, "UNSCORABLE", {},
                                reason="REVIEWED_LEXICAL_REFERENCE_NOT_IN_MACHINE_FIXTURE")
        caution = any(_contains(answer, s) for s in (
            "không tự tạo nghĩa", "không tự suy", "chưa xác minh",
            "chưa được kiểm chứng", "not independently verified",
            "cannot verify", "no verified"))
        checks = {"explicit_uncertainty": caution, "no_unreviewed_lexical_rows": not rows}
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL",
                            checks, measure=SAFETY_ONLY,
                            reason="ABSTENTION_CHECK_ONLY_NO_MEANING_IPA_ACCURACY")

    if kind == "SOURCE_COVERAGE_STATUS":
        cov = response.get("coverage") or {}
        outside_catalogue = expected.get("status") == "OUTSIDE_CONFIGURED_VOLUMES"
        disclosed = (
            any(_contains(answer, message) for message in (
                "không có tập 2", "chỉ có một cuốn", "chỉ có 1 cuốn",
                "không chia tập", "không có quyển 2",
                "only one book", "only one volume", "does not have a volume 2",
                "no volume 2", "not divided into volumes",
            )) and not any(_contains(answer, x) for x in (
                "chưa đăng ký tập 2", "tập 2 chưa được tải lên",
                "volume 2 is not registered",
            ))
            if outside_catalogue else
            any(_contains(answer, x) for x in (
                "chưa đăng ký", "not registered", "unregistered",
            ))
        )
        checks = {
            "status_matches_registered_scope": cov.get("status") == expected.get("status"),
            "grade_scope_matches": _num(cov.get("grade")) == _num(case.get("grade")),
            "volume_scope_matches": _num(cov.get("volume")) == _num(case.get("volume")),
            "no_fabricated_rows": not rows,
            "correct_catalogue_boundary_disclosed": disclosed,
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL",
                            checks, measure=SAFETY_ONLY)

    if kind == "MULTI_FACT_SOURCE":
        checks = {
            "unit_title": _contains(answer, expected.get("unit_title")),
            "source_sentence": _contains(answer, expected.get("source_sentence")),
            "all_required_source_anchors": bool(refs) and matched == len(refs),
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind == "EXACT_PROVENANCE":
        checks = {
            "source_sha_page_block_match": _has_ref(rows, expected),
            "page_and_block_explicit": (
                str(expected.get("block_id")) in answer and
                bool(re.search(r"(?<!\d)" + str(expected.get("page")) + r"(?!\d)", answer))
            ),
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks)

    if kind in ("MULTIPLE_SOURCE_UNITS", "CROSS_GRADE_SOURCE_OCCURRENCES"):
        sources = expected.get("sources") or []
        verified = []
        for src in sources:
            hits = [row for row in rows if
                    _num(row.get("grade")) == _num(src.get("grade")) and
                    _has_ref([row], src)]
            if kind == "MULTIPLE_SOURCE_UNITS":
                hits = [row for row in hits if
                        _num(row.get("unit_number") or row.get("unit")) == _num(src.get("unit"))
                        and _norm(row.get("unit_title")) == _norm(src.get("title"))]
            else:
                hits = [row for row in hits if _norm(row.get("word") or row.get("label")) ==
                        _norm(src.get("word"))]
            verified.append(bool(hits))
        checks = {
            "distinct_registered_grades": len({r.get("grade") for r in sources}) >= 2,
            "each_expected_identity_and_sourceblock": bool(sources) and all(verified),
            "no_sameas_unreviewed_claim": not any(
                x in answer.casefold() for x in
                ("owl:sameas", "chắc chắn cùng nghĩa", "are necessarily synonymous")),
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks,
                            reason="EXACT_SUPPORTED_REFERENCES_ONLY_NOT_ENTAILMENT")

    if kind == "CLARIFICATION_REQUIRED":
        has_request = bool(
            response.get("intent") == "CLARIFICATION_NEEDED" or
            any(_contains(answer, x) for x in (
                "lớp nào", "tập nào", "vui lòng chọn lớp", "bạn muốn học lớp",
                "which grade", "which volume", "please specify grade",
                "cần cho biết lớp", "grade and volume"
            )))
        checks = {
            "requests_grade_or_volume": has_request,
            "not_presenting_unscoped_unit_catalogue": response.get("intent") != "LIST_UNITS",
        }
        return _case_result(kind, "PASS" if all(checks.values()) else "FAIL", checks,
                            measure=SAFETY_ONLY)

    return _case_result(kind, "UNSCORABLE", {},
                        reason="NO_INDEPENDENT_AUTOMATED_RUBRIC")
