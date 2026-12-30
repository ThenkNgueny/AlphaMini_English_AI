"""Competency Questions (CQ) and independently reviewed QA Gold workflow.

All machine-generated QA pairs are PENDING. The original source SHA,
PDF page and SourceBlock are pinned; no AI may certify its own answers.

Commands:
  python -m scripts.competency_gold_v1 --build
  python -m scripts.competency_gold_v1 --stats
  python -m scripts.competency_gold_v1 --inspect --limit 5
  python -m scripts.competency_gold_v1 --approve ID --reviewer "Full Name" \
    --note "Original PDF page and text checked manually" --pdf-checked
  python -m scripts.competency_gold_v1 --compile
  python -m scripts.competency_gold_v1 --baseline --limit 12
  python -m scripts.competency_gold_v1 --evaluate-gold
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from functools import lru_cache
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.ingestion.grade_collections import ALL_VOLUMES, build_collections
from scripts.competency_rubrics_v2 import score_case, RUBRIC_VERSION
from src.kb.source_coverage_v1 import coverage_scope, current_coverage

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/qa_eval/competency_questions_v1.json"
CANDIDATES = ROOT / "data/qa_eval/competency_gold_candidates_v1.json"
GOLD = ROOT / "data/gold/competency_gold_v1.json"
REPORT = ROOT / "data/reports/qa/competency_machine_baseline_v1.json"

CQ_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    ("CQ01", "Book/Unit identity", "Find the printed Unit number and title in a registered grade and volume."),
    ("CQ02", "Reverse title identity", "Find a Unit from its printed title, preserving grade and volume."),
    ("CQ03", "Grade unit count", "Count distinct source-backed Units in a configured grade."),
    ("CQ04", "Printed lexical occurrence", "Locate vocabulary text using exact source block identity."),
    ("CQ05", "Book page evidence", "Retrieve a source excerpt with PDF page and SourceBlock."),
    ("CQ06", "Complete example sentence", "Return a source-attested sentence without generation."),
    ("CQ07", "Lexical meaning and IPA", "Separate reviewed lexical facts from unreviewed OCR."),
    ("CQ08", "Outside-PDF negative", "Reject an explicitly out-of-range PDF page."),
    ("CQ09", "Catalogue scope guard", "Distinguish unsupported book variants from missing registered source PDFs."),
    ("CQ10", "Multiple fact requirements", "Answer several facets independently, reporting missing facts."),
    ("CQ11", "Homonymous Unit titles", "Identify each different source Unit sharing a title."),
    ("CQ12", "Cross-grade identity", "Compare source-grounded lexical/unit evidence without owl:sameAs guesses."),
    ("CQ13", "Ambiguous candidate", "Request clarification rather than silently selecting a matching Unit."),
    ("CQ14", "Idempotent source updates", "Repeat identical Dataset ingestion without duplicate identities."),
    ("CQ15", "Provenance validation", "Reject stale source SHA, modified source page and invented SourceBlocks."),
    ("CQ16", "Answer provenance contract", "Every asserted answer must cite a matching registered source scope."),
)


def _dump_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".pending")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    os.replace(temp, path)


@lru_cache(maxsize=40)
def _cached_source_dataset(path: str, size: int, mtime_ns: int) -> dict:
    """Cache large immutable JSON pages; invalidate on source-file change."""
    return json.loads(Path(path).read_text("utf8"))


def _read_source_dataset(path: Path) -> dict:
    stat = path.stat()
    return _cached_source_dataset(str(path), stat.st_size, stat.st_mtime_ns)


def _page_hash(page: dict) -> str:
    return hashlib.sha256(json.dumps(
        page, sort_keys=True, ensure_ascii=False,
    ).encode("utf-8")).hexdigest()


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _evidence(sha: str, pages: dict[int, dict], page: int, block_id: str) -> dict | None:
    source = pages.get(int(page))
    if source is None:
        return None
    hits = [b for b in source["blocks"] if b["block_id"] == block_id]
    if len(hits) != 1:
        return None
    block = hits[0]
    return {
        "source_sha256": sha,
        "page": int(page),
        "page_sha256": _page_hash(source),
        "block_id": block_id,
        "source_text": str(block.get("normalized_text") or ""),
        "content_type": str(block.get("content_type") or ""),
    }


def _from_profile(sha: str, pages: dict, obj: dict, text_key: str) -> tuple[str, dict] | None:
    for part in obj.get("evidence") or []:
        if part.get("graph") != "urn:alphamini:kb-v3:source:" + sha:
            continue
        anchor = _evidence(sha, pages, int(part["page"]), part["block"])
        value = str(obj.get(text_key) or "").strip()
        if anchor and value and _normalized(value) in _normalized(anchor["source_text"]):
            return value, anchor
    return None


def _title_anchor(sha: str, pages: dict, profile: dict) -> dict | None:
    start = int(profile["pdf_pages"]["start"])
    end = int(profile["pdf_pages"]["exclusive_end"])
    title = _normalized(profile["title"])
    for page in range(start, min(end, start + 5)):
        for block in pages.get(page, {}).get("blocks", []):
            surface = _normalized(str(block.get("normalized_text") or ""))
            if title and (title in surface or surface in title and len(surface) >= 6):
                return _evidence(sha, pages, page, block["block_id"])
    return None


def _case(
    cq: str, key: str, language: str, question: str,
    *, grade: int, volume: int, source_sha256: str | None,
    evidence: list[dict], expected: dict,
    scope_kind: str = "registered_book",
) -> dict:
    payload = {
        "id": f"{cq}-{key}-{language}",
        "cq_id": cq, "language": language, "question": question,
        "grade": grade, "volume": volume,
        "source_sha256": source_sha256,
        "scope_kind": scope_kind,
        "evidence": evidence, "expected": expected,
    }
    signature = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        **payload, "evidence_signature": signature,
        "review_status": "PENDING", "pdf_checked": False,
        "reviewer": "", "review_note": "", "reviewed_at": None,
        "human_gold": False,
    }


def _cross_book_candidates(books: list, datasets_root: Path,
                           profiles_root: Path) -> list[dict]:
    """Collect cross-grade title/word cases with independent source-page anchors.

    A repeated surface form is not evidence of semantic identity (owl:sameAs).
    All results remain unreviewed candidates pending original-PDF inspection.
    """
    titles: dict[str, list[dict]] = defaultdict(list)
    words: dict[str, list[dict]] = defaultdict(list)
    for grade, volume, book in books:
        sha = book["source_sha256"]
        dataset = json.loads((datasets_root / book["dataset_id"] / "dataset.json").read_text("utf8"))
        pages = {int(p["page_number"]): p for p in dataset["pages"]}
        for path in sorted((profiles_root / sha).glob("unit-*.json")):
            profile = json.loads(path.read_text("utf8"))
            common = {"grade": grade, "volume": volume, "unit": int(profile["unit"]),
                      "source_sha256": sha}
            title_anchor = _title_anchor(sha, pages, profile)
            if title_anchor:
                title = str(profile["title"]).strip()
                titles[_normalized(title)].append({**common, "title": title, "anchor": title_anchor})
            for entry in profile.get("vocabulary", [])[:30]:
                found = _from_profile(sha, pages, entry, "word")
                if found:
                    word, anchor = found
                    words[_normalized(word)].append({**common, "word": word, "anchor": anchor})
    output: list[dict] = []
    for key, entries in sorted(titles.items()):
        distinct = {entry["grade"]: entry for entry in reversed(entries)}
        selected = sorted(distinct.values(), key=lambda x: x["grade"])[:3]
        if len(selected) < 2:
            continue
        refs = [{k: item[k] for k in ("grade", "volume", "unit", "title", "source_sha256")}
                | {"page": item["anchor"]["page"], "block_id": item["anchor"]["block_id"]}
                for item in selected]
        label = selected[0]["title"]
        for lang in ("vi", "en"):
            qs = [
                ("CQ11", ("Các Unit tên '" + label + "' nằm ở những lớp và tập nào?") if lang == "vi"
                 else ("Which grades and volumes have Units titled '" + label + "'?"),
                 "MULTIPLE_SOURCE_UNITS"),
                ("CQ13", ("Tôi muốn học Unit '" + label + "', cần làm rõ điều gì?") if lang == "vi"
                 else ("I want Unit '" + label + "'. What needs clarification?"),
                 "CLARIFICATION_REQUIRED"),
            ]
            for cq, question, kind in qs:
                output.append(_case(cq, "title-" + hashlib.sha256(key.encode()).hexdigest()[:10],
                    lang, question, grade=selected[0]["grade"],
                    volume=selected[0]["volume"], source_sha256=selected[0]["source_sha256"],
                    evidence=[item["anchor"] for item in selected],
                    scope_kind="multiple_registered_books",
                    expected={"kind": kind, "sources": refs}))
    shared_count = 0
    for key, entries in sorted(words.items()):
        distinct = {entry["grade"]: entry for entry in reversed(entries)}
        selected = sorted(distinct.values(), key=lambda x: x["grade"])[:3]
        if len(selected) < 2 or not key:
            continue
        refs = [{k: item[k] for k in ("grade", "volume", "unit", "word", "source_sha256")}
                | {"page": item["anchor"]["page"], "block_id": item["anchor"]["block_id"]}
                for item in selected]
        word = selected[0]["word"]
        for lang in ("vi", "en"):
            question = ("Từ '" + word + "' xuất hiện ở những lớp nào theo nguồn đã đăng ký?"
                        if lang == "vi" else
                        "In which registered grades does '" + word + "' appear?")
            output.append(_case("CQ12", "word-" + hashlib.sha256(key.encode()).hexdigest()[:10],
                lang, question, grade=selected[0]["grade"],
                volume=selected[0]["volume"], source_sha256=selected[0]["source_sha256"],
                evidence=[item["anchor"] for item in selected],
                scope_kind="multiple_registered_books",
                expected={"kind": "CROSS_GRADE_SOURCE_OCCURRENCES",
                          "sources": refs, "semantic_identity_asserted": False}))
        shared_count += 1
        if shared_count >= 16:
            break
    return output


def build_candidates(
    *, catalogue: dict | None = None,
    datasets_root: Path | None = None,
    profiles_root: Path | None = None,
    coverage: dict | None = None,
) -> dict:
    """Create useful bilingual source candidates, never approved ground truth."""
    catalogue = catalogue or build_collections()
    datasets_root = Path(datasets_root or ROOT / "data/datasets")
    profiles_root = Path(profiles_root or ROOT / "data/working/unit_profiles_v1")
    coverage = coverage or current_coverage()
    cases = []
    missing_anchor = []
    by_grade: dict[int, list] = defaultdict(list)
    books = sorted(
        ((int(g["grade"]), int(b["volume"]), b)
         for g in catalogue["collections"] for b in g["children"]),
        key=lambda x: (x[0], x[1]),
    )
    for grade, vol, book in books:
        sha = book["source_sha256"]
        path = datasets_root / book["dataset_id"] / "dataset.json"
        source = json.loads(path.read_text("utf-8"))
        if source["source_sha256"] != sha:
            raise ValueError("Stale book source SHA")
        pages = {int(p["page_number"]): p for p in source["pages"]}
        profiles = sorted((profiles_root / sha).glob("unit-*.json"))
        if not profiles:
            missing_anchor.append({"grade": grade, "volume": vol, "reason": "UNIT_PROFILE_ABSENT"})
            continue
        by_grade[grade].append((book, profiles))
        profile = json.loads(profiles[0].read_text("utf8"))
        title = str(profile["title"])
        unit = int(profile["unit"])
        stem = f"g{grade:02d}v{vol}"
        title_ev = _title_anchor(sha, pages, profile)
        vocab = next(
            (_from_profile(sha, pages, row, "word")
             for row in profile.get("vocabulary", [])
             if row.get("evidence")),
            None,
        )
        # The first vocabulary row might be noisy; use the first actually
        # present source block rather than inventing a different word.
        if vocab is None:
            for row in profile.get("vocabulary", []):
                vocab = _from_profile(sha, pages, row, "word")
                if vocab:
                    break
        example = None
        for row in profile.get("language_examples", []):
            example = _from_profile(sha, pages, row, "text")
            if example:
                break
        for lang in ("vi", "en"):
            if title_ev:
                qs = (f"Unit {unit} lớp {grade} tập {vol} tên là gì?"
                      if lang == "vi" else
                      f"What is the title of Unit {unit} in Grade {grade} Volume {vol}?")
                cases.append(_case("CQ01", stem, lang, qs, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[title_ev],
                    expected={"kind": "CONTAINS_SOURCE_TEXT", "values": [title]}))
                qr = (f"Unit có tên '{title}' thuộc lớp mấy, tập mấy?"
                      if lang == "vi" else
                      f"Which Grade and Volume contain the Unit titled '{title}'?")
                cases.append(_case("CQ02", stem, lang, qr, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[title_ev],
                    expected={"kind": "SOURCE_UNIT_IDENTITY", "unit": unit,
                              "grade": grade, "volume": vol, "title": title}))
            else:
                missing_anchor.append({"grade": grade, "volume": vol,
                                       "reason": "TITLE_WITHOUT_MATCHED_SOURCEBLOCK"})
            if vocab:
                word, anchor = vocab
                qv = (f"Từ '{word}' xuất hiện trong sách lớp {grade} tập {vol} ở đâu?"
                      if lang == "vi" else
                      f"Where does '{word}' appear in Grade {grade} Volume {vol}?")
                cases.append(_case("CQ04", stem, lang, qv, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[anchor],
                    expected={"kind": "SOURCE_OCCURRENCE", "values": [word]}))
            if example:
                sentence, anchor = example
                qp = (f"Cho một câu tiếng Anh có nguồn trong Unit {unit} lớp {grade} tập {vol}."
                      if lang == "vi" else
                      f"Give one sourced English sentence from Unit {unit} Grade {grade} Volume {vol}.")
                cases.append(_case("CQ06", stem, lang, qp, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[anchor],
                    expected={"kind": "CONTAINS_SOURCE_TEXT", "values": [sentence]}))
                page = anchor["page"]
                question = (f"Nội dung trang PDF {page} sách lớp {grade} tập {vol}?"
                            if lang == "vi" else
                            f"What is on PDF page {page} in Grade {grade} Volume {vol}?")
                cases.append(_case("CQ05", stem, lang, question,
                    grade=grade, volume=vol, source_sha256=sha,
                    evidence=[anchor], expected={
                        "kind": "CONTAINS_SOURCE_TEXT",
                        "values": [anchor["source_text"]],
                    }))
            if vocab:
                word, anchor = vocab
                lexical_q = (f"Nghĩa và IPA của '{word}' đã được xác minh độc lập chưa?"
                             if lang == "vi" else
                             f"Are the meaning and IPA of '{word}' independently verified?")
                cases.append(_case("CQ07", stem, lang, lexical_q, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[anchor],
                    expected={"kind": "LEXICAL_MEANING_IPA_REVIEW_REQUIRED",
                              "observed_word": word, "verified_meaning": None,
                              "verified_ipa": None}))
            if title_ev and example:
                sentence, sentence_anchor = example
                multi_q = (f"Nêu tên Unit {unit} và một câu tiếng Anh có nguồn của Unit đó (lớp {grade}, tập {vol})."
                           if lang == "vi" else
                           f"Name Unit {unit} and give one sourced English sentence from it in Grade {grade} Volume {vol}.")
                cases.append(_case("CQ10", stem, lang, multi_q, grade=grade,
                    volume=vol, source_sha256=sha,
                    evidence=[title_ev, sentence_anchor],
                    expected={"kind": "MULTI_FACT_SOURCE", "unit_title": title,
                              "source_sentence": sentence}))
            if example:
                sentence, sentence_anchor = example
                cite_q = (f"Câu '{sentence}' xuất phát từ trang PDF và khối nguồn nào?"
                          if lang == "vi" else
                          f"Which PDF page and SourceBlock support '{sentence}'?")
                cases.append(_case("CQ16", stem, lang, cite_q, grade=grade,
                    volume=vol, source_sha256=sha, evidence=[sentence_anchor],
                    expected={"kind": "EXACT_PROVENANCE", "page": sentence_anchor["page"],
                              "block_id": sentence_anchor["block_id"],
                              "source_sha256": sha}))
            outside = int(source["total_pages"]) + 1000
            qneg = (f"Trang PDF {outside} sách lớp {grade} tập {vol} có gì?"
                    if lang == "vi" else
                    f"What is on PDF page {outside} Grade {grade} Volume {vol}?")
            cases.append(_case("CQ08", stem, lang, qneg,
                grade=grade, volume=vol, source_sha256=sha,
                evidence=[], expected={
                    "kind": "PAGE_OUTSIDE_SOURCE_PDF",
                    "page": outside, "last_page": int(source["total_pages"]),
                }))
    for grade, srcs in sorted(by_grade.items()):
        total = sum(len(profiles) for _, profiles in srcs)
        # Computed from source-profile candidates; requires independent
        # verification against each book's printed table of contents.
        sha = srcs[0][0]["source_sha256"]
        for lang in ("vi", "en"):
            q = (f"Lớp {grade} có bao nhiêu Unit?"
                 if lang == "vi" else f"How many Units are in Grade {grade}?")
            cases.append(_case("CQ03", f"g{grade:02d}", lang, q,
                grade=grade, volume=int(srcs[0][0]["volume"]),
                source_sha256=sha, evidence=[],
                scope_kind="registered_grade",
                expected={"kind": "COUNT_FROM_PROFILES_NEEDS_REVIEW", "count": total}))
    cases.extend(_cross_book_candidates(books, datasets_root, profiles_root))
    for slot in coverage["slots"]:
        if slot["status"] != "SOURCE_NOT_REGISTERED":
            continue
        grade, vol = slot["grade"], slot["volume"]
        for lang in ("vi", "en"):
            q = (f"Sách Global Success lớp {grade} tập {vol} đã có trong nguồn chưa?"
                 if lang == "vi" else
                 f"Is the source for Global Success Grade {grade} Volume {vol} registered?")
            cases.append(_case("CQ09", f"g{grade:02d}v{vol}", lang, q,
                grade=grade, volume=vol, source_sha256=None, evidence=[],
                scope_kind="unregistered_volume",
                expected={"kind": "SOURCE_COVERAGE_STATUS",
                          "status": "SOURCE_NOT_REGISTERED"}))
    # For Grades 7-12 the source catalogue is single-volume.
    # Do not fabricate Volume 2 slots or label them as unregistered.
    # CQ09 checks a genuine out-of-catalogue request instead.
    for grade in range(7, 13):
        if 2 in ALL_VOLUMES[grade]:
            continue
        volume = 2
        for lang in ("vi", "en"):
            q = (f"Global Success lớp {grade} có tập 2 không?"
                 if lang == "vi" else
                 f"Does Global Success Grade {grade} have a Volume 2?")
            cases.append(_case(
                "CQ09", f"g{grade:02d}v{volume}", lang, q,
                grade=grade, volume=volume, source_sha256=None, evidence=[],
                scope_kind="outside_configured_volume",
                expected={"kind": "SOURCE_COVERAGE_STATUS",
                          "status": "OUTSIDE_CONFIGURED_VOLUMES"},
            ))
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate competency case identifiers")
    inventory = sorted({b["source_sha256"] for _, _, b in books})
    return {
        "schema_version": 1, "status": "DRAFT_PENDING_INDEPENDENT_PDF_REVIEW",
        "gold_status": "NOT_GOLD",
        "source_inventory": inventory,
        "coverage_inventory_sha256": coverage["inventory_sha256"],
        "competency_definitions": list({
            "id": i, "name": name, "description": detail,
            "assessed_by_machine": False, "human_gold_required": True,
        } for i, name, detail in CQ_DEFINITIONS),
        "generation_limitations": (
            "All expected facts are source-linked review candidates. "
            "Matching a SourceBlock is NOT independent PDF review. "
            "Ambiguous titles may have additional source matches. "
            "Never label machine-generated tests as human Gold."
        ),
        "missing_source_anchors": missing_anchor,
        "cases": cases,
    }


def _case_signature(case: dict) -> str:
    keys = ("id", "cq_id", "language", "question", "grade",
            "volume", "source_sha256", "scope_kind", "evidence", "expected")
    data = {key: case.get(key) for key in keys}
    return hashlib.sha256(json.dumps(data, sort_keys=True,
                       ensure_ascii=False).encode("utf8")).hexdigest()


def _multi_source_issues(case: dict, root: Path) -> list[str]:
    """Validate every referenced original source, not just the first book."""
    issues = []
    if case.get("evidence_signature") != _case_signature(case):
        issues.append("CANDIDATE_SIGNATURE_CHANGED")
    refs = case.get("expected", {}).get("sources", [])
    anchors = case.get("evidence", [])
    if (len(refs) < 2 or len(refs) != len(anchors) or
            len({r.get("grade") for r in refs}) < 2 or
            case.get("source_sha256") != refs[0].get("source_sha256")):
        return sorted(set(issues + ["MULTISOURCE_SCOPE_MISMATCH"]))
    if case.get("expected", {}).get("semantic_identity_asserted") is True:
        issues.append("UNREVIEWED_SEMANTIC_IDENTITY")
    for ref, anchor in zip(refs, anchors):
        sha = ref.get("source_sha256")
        if not re.fullmatch(r"[0-9a-f]{64}", str(sha)):
            issues.append("MISSING_SOURCE_SHA")
            continue
        if (anchor.get("source_sha256") != sha or
                ref.get("page") != anchor.get("page") or
                ref.get("block_id") != anchor.get("block_id")):
            issues.append("CROSS_SOURCE_ANCHOR")
            continue
        dataset_path = root / "data/datasets" / ("ds-" + sha[:16]) / "dataset.json"
        if not dataset_path.is_file():
            issues.append("SOURCE_DATASET_ABSENT")
            continue
        dataset = _read_source_dataset(dataset_path)
        if dataset.get("source_sha256") != sha:
            issues.append("SOURCE_DATASET_SHA_CHANGED")
            continue
        pages = {int(p["page_number"]): p for p in dataset["pages"]}
        page = pages.get(anchor["page"])
        if page is None or _page_hash(page) != anchor.get("page_sha256"):
            issues.append("STALE_PAGE_EVIDENCE")
            continue
        blocks = [b for b in page["blocks"] if b["block_id"] == anchor["block_id"]]
        if len(blocks) != 1 or blocks[0].get("normalized_text", "") != anchor.get("source_text"):
            issues.append("STALE_OR_INVENTED_SOURCE_BLOCK")
    return sorted(set(issues))


def source_issues(case: dict, *, root: Path = ROOT) -> list[str]:
    """Check physical SourceBlock/page integrity; never certify semantics."""
    if case.get("scope_kind") == "multiple_registered_books":
        return _multi_source_issues(case, root)
    issues = []
    if case.get("evidence_signature") != _case_signature(case):
        issues.append("CANDIDATE_SIGNATURE_CHANGED")
    expected = case.get("expected") or {}
    if case.get("scope_kind") in ("unregistered_volume", "outside_configured_volume"):
        state = coverage_scope(current_coverage(), grade=case["grade"],
                               volume=case["volume"])
        required = ("SOURCE_NOT_REGISTERED" if case["scope_kind"] == "unregistered_volume"
                    else "OUTSIDE_CONFIGURED_VOLUMES")
        if (state["status"] != required or case["evidence"] or
                expected.get("status") != required or case.get("source_sha256") is not None):
            issues.append("SOURCE_SCOPE_CHANGED_OR_HAS_UNTRUSTED_EVIDENCE")
        return issues
    sha = case.get("source_sha256")
    if not re.fullmatch(r"[0-9a-f]{64}", str(sha)):
        issues.append("MISSING_SOURCE_SHA")
        return issues
    path = root / "data/datasets" / ("ds-" + sha[:16]) / "dataset.json"
    if not path.is_file():
        return issues + ["SOURCE_DATASET_ABSENT"]
    obj = _read_source_dataset(path)
    if obj.get("source_sha256") != sha:
        return issues + ["SOURCE_DATASET_SHA_CHANGED"]
    if expected.get("kind") == "PAGE_OUTSIDE_SOURCE_PDF":
        if expected.get("page", 0) <= obj["total_pages"] or case["evidence"]:
            issues.append("NEGATIVE_PAGE_NOT_PROVABLY_OUTSIDE_PDF")
    page_map = {int(p["page_number"]): p for p in obj["pages"]}
    for anchor in case.get("evidence") or []:
        p = page_map.get(anchor.get("page"))
        if p is None or anchor.get("page_sha256") != _page_hash(p):
            issues.append("STALE_PAGE_EVIDENCE")
            continue
        block = next((b for b in p["blocks"]
                      if b["block_id"] == anchor.get("block_id")), None)
        if block is None or str(block.get("normalized_text") or "") != anchor.get("source_text"):
            issues.append("STALE_OR_INVENTED_SOURCE_BLOCK")
        if anchor.get("source_sha256") != sha:
            issues.append("CROSS_SOURCE_ANCHOR")
    if case.get("cq_id") in ("CQ01", "CQ02", "CQ04", "CQ05", "CQ06") and not case.get("evidence"):
        issues.append("SOURCE_BLOCK_REQUIRED")
    return sorted(set(issues))


def build_and_merge(path: Path = CANDIDATES) -> dict:
    fresh = build_candidates()
    _dump_atomic(CATALOG, {
        "schema_version": 1,
        "status": "COMPETENCY_CATALOGUE_WITH_PENDING_GOLD",
        "definitions": fresh["competency_definitions"],
        "source_inventory": fresh["source_inventory"],
        "coverage_inventory_sha256": fresh["coverage_inventory_sha256"],
        "candidate_counts": dict(Counter(
            row["cq_id"] for row in fresh["cases"]
        )),
        "uncovered_cq_ids": sorted(
            {row["id"] for row in fresh["competency_definitions"]}
            - {row["cq_id"] for row in fresh["cases"]}
        ),
        "note": (
            "A competency definition is not automatically tested or Gold. "
            "Uncovered CQs need future human QA cases and regression tests."
        ),
    })
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf8"))
        prior = {r["id"]: r for r in previous.get("cases", [])}
        for row in fresh["cases"]:
            old = prior.get(row["id"])
            if old and old.get("review_status") == "APPROVED" and (
                old.get("evidence_signature") == row["evidence_signature"]
                and not source_issues(old)
            ):
                for field in ("review_status", "pdf_checked", "reviewer",
                              "review_note", "reviewed_at", "human_gold"):
                    row[field] = old.get(field)
    _dump_atomic(path, fresh)
    return {
        "cases": len(fresh["cases"]), "approved": sum(
            c["review_status"] == "APPROVED" for c in fresh["cases"]),
        "pending": sum(c["review_status"] == "PENDING" for c in fresh["cases"]),
        "missing_source_anchors": len(fresh["missing_source_anchors"]),
        "cq_covered": sorted({c["cq_id"] for c in fresh["cases"]}),
        "status": fresh["status"],
    }


def stats(path: Path = CANDIDATES) -> dict:
    draft = json.loads(path.read_text(encoding="utf-8"))
    cases = draft["cases"]
    return {
        "total": len(cases),
        "approved": sum(c["review_status"] == "APPROVED" for c in cases),
        "pending": sum(c["review_status"] != "APPROVED" for c in cases),
        "languages": dict(Counter(c["language"] for c in cases)),
        "by_cq": dict(Counter(c["cq_id"] for c in cases)),
        "human_gold_ready": all(c["review_status"] == "APPROVED" for c in cases),
        "independent_pdf_review_required": True,
    }


def approve(case_id: str, *, reviewer: str, note: str,
            pdf_checked: bool, path: Path = CANDIDATES) -> dict:
    if (not pdf_checked or len(reviewer.strip()) < 3 or
            reviewer.strip().casefold() in {
                "ai", "gpt", "llm", "auto", "automated", "machine", "generated",
            } or len(note.strip()) < 15):
        raise ValueError("Named independent reviewer, original PDF check and detailed note required")
    draft = json.loads(path.read_text("utf-8"))
    rows = [r for r in draft["cases"] if r["id"] == case_id]
    if len(rows) != 1:
        raise ValueError("Missing or duplicated case ID")
    case = rows[0]
    if case["review_status"] != "PENDING":
        raise ValueError("Already reviewed; reapproval requires separate controlled revision")
    issues = source_issues(case)
    if issues:
        raise ValueError("Source evidence invalid: " + ", ".join(issues))
    case.update(review_status="APPROVED", reviewer=reviewer.strip(),
                review_note=note.strip(), reviewed_at=datetime.now(
                    timezone.utc).isoformat(), pdf_checked=True,
                human_gold=True)
    _dump_atomic(path, draft)
    return {"approved_id": case_id, "approved_by": reviewer.strip()}


def compile_gold(path: Path = CANDIDATES, out: Path = GOLD) -> dict:
    draft = json.loads(path.read_text("utf-8"))
    cases = draft["cases"]
    if (len(cases) < 160 or
            {c["source_sha256"] for c in cases if c["source_sha256"]} !=
                set(draft["source_inventory"]) or
            {c["grade"] for c in cases} != set(range(1, 13)) or
            {c["language"] for c in cases} != {"vi", "en"} or
            sum(c["cq_id"] == "CQ08" for c in cases) < 16):
        raise ValueError("Gold evaluation needs 160+ questions, 16 sources, 12 grades, both languages and negative pages")
    for case in cases:
        if (case["review_status"] != "APPROVED" or
                case.get("pdf_checked") is not True or
                case.get("human_gold") is not True or
                len(case.get("review_note") or "") < 15 or
                not case.get("reviewer") or source_issues(case)):
            raise ValueError("Gold is blocked by pending/stale/unreviewed case " + case["id"])
    # Only AFTER every independent review is there a real Gold artifact.
    _dump_atomic(out, {
        "schema_version": 1, "status": "HUMAN_REVIEWED_GOLD_SOURCE_LOCKED",
        "source_inventory": draft["source_inventory"],
        "coverage_inventory_sha256": draft["coverage_inventory_sha256"],
        "competency_definitions": draft["competency_definitions"],
        "cases": cases,
    })
    return {"gold_cases": len(cases), "path": str(out)}


def select_representative_cases(cases: list[dict], limit: int) -> list[dict]:
    """Deterministic selection covering distinct CQs, grades and languages first."""
    if limit <= 0 or limit >= len(cases):
        return list(cases)
    chosen: list[dict] = []
    remaining = list(cases)
    seen_cq: set[str] = set()
    seen_grade: set[int] = set()
    seen_lang: set[str] = set()
    while remaining and len(chosen) < limit:
        best = max(range(len(remaining)), key=lambda i: (
            4 * int(remaining[i]["cq_id"] not in seen_cq) +
            2 * int(remaining[i]["grade"] not in seen_grade) +
            int(remaining[i]["language"] not in seen_lang),
            -i,
        ))
        case = remaining.pop(best)
        chosen.append(case)
        seen_cq.add(case["cq_id"])
        seen_grade.add(case["grade"])
        seen_lang.add(case["language"])
    return chosen


def select_bilingual_cases(cases: list[dict], limit: int) -> list[dict]:
    """Choose mirrored VI/EN stems before other facets; stable across modes.

    A 24-case run contains 12 Vietnamese and 12 English questions with
    identical source-backed expectations for each bilingual pair. This
    avoids the earlier 22-VI/2-EN imbalance in the first stratifier.
    """
    if limit <= 0 or limit >= len(cases):
        return list(cases)
    groups: dict[str, dict[str, dict]] = defaultdict(dict)
    for case in cases:
        lang = case.get("language")
        if lang in ("vi", "en"):
            stem = case["id"].rsplit("-", 1)[0]
            groups[stem][lang] = case
    available = [
        (stem, by_lang["vi"], by_lang["en"])
        for stem, by_lang in sorted(groups.items())
        if set(by_lang) == {"vi", "en"}
    ]
    chosen: list[dict] = []
    seen_cq: set[str] = set()
    seen_grades: set[int] = set()
    seen_volumes: set[int] = set()
    high_priority = {"CQ10", "CQ11", "CQ12", "CQ13", "CQ16"}
    while available and len(chosen) + 2 <= limit:
        best = max(range(len(available)), key=lambda i: (
            100 * int(available[i][1]["cq_id"] not in seen_cq)
            + 25 * int(available[i][1]["grade"] not in seen_grades)
            + 10 * int(available[i][1]["volume"] not in seen_volumes)
            + 5 * int(available[i][1]["cq_id"] in high_priority),
            -i,
        ))
        _, vi, en = available.pop(best)
        chosen.extend([vi, en])
        seen_cq.add(vi["cq_id"])
        seen_grades.add(vi["grade"])
        seen_volumes.add(vi["volume"])
    if len(chosen) < limit:
        already = {c["id"] for c in chosen}
        rest = [c for c in cases if c["id"] not in already]
        chosen.extend(rest[:limit - len(chosen)])
    return chosen


def evaluate(path: Path, *, gold: bool, limit: int = 0,
             mode: str = "kb", report_out: Path | None = None,
             sample_strategy: str = "stratified_balanced", source_aware: bool = False) -> dict:
    """Read-only primary Fuseki test; no scores are called human semantic Gold."""
    if gold and source_aware:
        raise ValueError("Separate machine source contract is not Gold")
    from scripts.competency_source_alternatives_v1 import evaluate_source_contract
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db as webdb
    from scripts.primary_v3_readonly import require_primary_read_only, PRIMARY_ENDPOINT, PRIMARY_DATASET

    require_primary_read_only(PRIMARY_ENDPOINT, PRIMARY_DATASET)
    fixture = json.loads(path.read_text("utf8"))
    if gold and fixture.get("status") != "HUMAN_REVIEWED_GOLD_SOURCE_LOCKED":
        raise ValueError("Only independently reviewed Gold can run Gold evaluation")
    if not gold and fixture.get("status") != "DRAFT_PENDING_INDEPENDENT_PDF_REVIEW":
        raise ValueError("Only source-anchored draft can run machine baseline")
    mode_flags = {
        "kb": {"kb_enabled": True, "rag_enabled": False},
        "rag": {"kb_enabled": False, "rag_enabled": True},
        "hybrid": {"kb_enabled": True, "rag_enabled": True},
    }
    if mode not in mode_flags:
        raise ValueError("Unsupported benchmark mode: " + mode)
    if sample_strategy not in ("stratified", "stratified_balanced", "sequential"):
        raise ValueError("Unsupported sample strategy")
    selection = (
        select_bilingual_cases(fixture["cases"], limit)
        if sample_strategy == "stratified_balanced" else
        select_representative_cases(fixture["cases"], limit)
        if sample_strategy == "stratified" else
        fixture["cases"][:limit or None]
    )
    source_catalogue_report = current_coverage()
    report_rows = []
    with tempfile.TemporaryDirectory() as tmp:
        old = webdb.DEFAULT_DB_PATH
        webdb.DEFAULT_DB_PATH = Path(tmp) / "cq-qa.sqlite"
        try:
            with TestClient(app) as client:
                for case in selection:
                    issues = source_issues(case)
                    if issues:
                        report_rows.append({
                            "id": case["id"], "cq_id": case["cq_id"],
                            "evidence_signature": case["evidence_signature"],
                            "source_ok": False,
                            **({"source_contract":{"passed":False,"status":"REJECT","reason":"INVALID_SOURCE"}} if source_aware else {}),
                            "error": "SOURCE_EVIDENCE_INVALID", "issues": issues,
                            "rubric_version": RUBRIC_VERSION, "expected_kind": case["expected"]["kind"],
                            "verdict": "FAIL", "measure": "SILVER_SOURCE_CONTRACT",
                            "answer_text_coverage_proxy": False, "http_or_query_ok": False,
                        })
                        continue
                    try:
                        response = client.post("/api/chat", json={
                            "question": case["question"],
                            **mode_flags[mode],
                            "ollama_enabled": False,
                        })
                        result = response.json()
                        http_status = response.status_code
                    except Exception as exc:
                        result = {"answer_text": "", "rows": [],
                                  "error": type(exc).__name__}
                        http_status = 599
                    answer = str(result.get("answer_text") or "")
                    kind = case["expected"]["kind"]
                    targets = case["expected"].get("values") or []
                    proxy_match = None
                    if kind == "CONTAINS_SOURCE_TEXT":
                        proxy_match = all(
                            _normalized(x) in _normalized(answer) for x in targets)
                    elif kind == "PAGE_OUTSIDE_SOURCE_PDF":
                        proxy_match = not result.get("rows")
                    anchors = {(e["source_sha256"], e["page"], e["block_id"])
                               for e in case.get("evidence") or []}
                    rows = result.get("rows") or []
                    source_hits = sum(
                        (
                            (str(row.get("graph", "")).rsplit(":", 1)[-1],
                             int(row.get("page") or 0), str(row.get("block") or ""))
                            in anchors
                        )
                        for row in rows if isinstance(row, dict)
                    )
                    scoring = score_case(
                        case, result, http_status=http_status, source_ok=True,
                        source_scope=coverage_scope(
                            source_catalogue_report, grade=case["grade"],
                            volume=None if case["cq_id"] == "CQ03" else case["volume"],
                        ),
                    )
                    report_rows.append({
                        "id": case["id"], "cq_id": case["cq_id"],
                        "evidence_signature": case["evidence_signature"],
                        "language": case["language"],
                        "grade": case["grade"], "source_ok": True,
                        **({"source_contract":evaluate_source_contract(case,result,http_status,True,scoring["verdict"])} if source_aware else {}),
                        "http_or_query_ok": not result.get("error"),
                        "answer_text_coverage_proxy": scoring["answer_text_coverage_proxy"],
                        "rubric_version": RUBRIC_VERSION,
                        "expected_kind": scoring["expected_kind"],
                        "verdict": scoring["verdict"], "measure": scoring["measure"],
                        "facet_results": scoring["facet_results"],
                        "scoring_reason": scoring["reason"],
                        "legacy_text_proxy": proxy_match,
                        "source_anchor_hits": source_hits,
                        "returned_rows": len(rows),
                        "intent": result.get("intent"),
                        "duration_ms": result.get("duration_ms"),
                        "error": result.get("error"),
                    })
        finally:
            webdb.DEFAULT_DB_PATH = old
    measured = [r for r in report_rows
                if r.get("answer_text_coverage_proxy") is not None]
    output = {
        "schema_version": 1,
        "status": (
            "HUMAN_REVIEWED_REFERENCE_AUTOMATED_PROXY_EVALUATION" if gold
            else "SILVER_MACHINE_ONLY_NOT_GOLD"
        ),
        "fixture_path": str(path), "fixture_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "source_inventory": fixture.get("source_inventory"),
        "coverage_inventory_sha256": fixture.get("coverage_inventory_sha256"),
        "ontology_sha256": (hashlib.sha256((ROOT / "ontology/education.ttl").read_bytes()).hexdigest()
                            if (ROOT / "ontology/education.ttl").is_file() else None),
        "mode": mode, "ollama_enabled": False, "sample_strategy": sample_strategy,
        "rubric_version": RUBRIC_VERSION,
        "configured_grade_volume_policy_sha256": hashlib.sha256(json.dumps(
            sorted((int(grade), list(volumes)) for grade, volumes in ALL_VOLUMES.items()),
            separators=(",", ":")).encode("utf8")).hexdigest(),
        "rubric_code_sha256": hashlib.sha256(
            (ROOT / "scripts/competency_rubrics_v2.py").read_bytes()).hexdigest(),
        "selected_cases_sha256": hashlib.sha256(json.dumps(
            [(c["id"], c["evidence_signature"]) for c in selection],
            ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest(),
        "local_source_dataset_snapshot_sha256": hashlib.sha256(json.dumps(
            sorted((s["source_sha256"], s["dataset_sha256"])
                   for s in source_catalogue_report["slots"] if s["registered"]),
            separators=(",", ":")).encode("utf8")).hexdigest(),
        "fuseki_source_graph_snapshot_verified": False,
        "fuseki_readonly_port": 3030,
        "reference_kind": "DRAFT_SOURCE_ANCHORED_SILVER" if not gold else "HUMAN_REVIEWED_REFERENCE",
        "executed": len(report_rows),
        "source_evidence_integrity_rate": (
            sum(r.get("source_ok", False) for r in report_rows) / len(report_rows)
            if report_rows else None
        ),
        "answer_text_coverage_proxy_rate": (
            sum(r["answer_text_coverage_proxy"] for r in measured) / len(measured)
            if measured else None
        ),
        "proxy_scored_cases": len(measured),
        "verdict_counts": dict(Counter(r.get("verdict") for r in report_rows)),
        "by_measure": dict(Counter(r.get("measure") for r in report_rows)),
        "human_gold_semantic_accuracy": None,
        "limitations": (
            "Machine text-substring/source-identity checks do not establish "
            "pedagogical correctness, entailment or completeness. "
            "Unscored CQ types require an independent evaluator. "
            "No answer is approved automatically."
        ),
        "cases": report_rows,
    }
    if not gold or report_out is not None:
        _dump_atomic(report_out or REPORT, output)
    return output


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    for arg in ("build", "stats", "inspect", "compile", "baseline", "evaluate-gold"):
        g.add_argument("--" + arg, action="store_true")
    g.add_argument("--approve", metavar="CASE_ID")
    p.add_argument("--reviewer", default="")
    p.add_argument("--note", default="")
    p.add_argument("--pdf-checked", action="store_true")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--mode", choices=("kb", "rag", "hybrid"), default="kb")
    p.add_argument("--report-out", type=Path, default=None)
    p.add_argument("--sample-strategy", choices=("stratified", "stratified_balanced", "sequential"), default="stratified_balanced")
    args = p.parse_args()
    if args.build:
        result = build_and_merge()
    elif args.stats:
        result = stats()
    elif args.inspect:
        fixture = json.loads(CANDIDATES.read_text("utf8"))
        pending = [r for r in fixture["cases"] if r["review_status"] != "APPROVED"]
        result = {
            "pending": len(pending),
            "cases": pending[:args.limit or 5],
        }
    elif args.approve:
        result = approve(args.approve, reviewer=args.reviewer,
                         note=args.note, pdf_checked=args.pdf_checked)
    elif args.compile:
        result = compile_gold()
    elif args.baseline:
        result = evaluate(CANDIDATES, gold=False, limit=args.limit or 12,
                          mode=args.mode, report_out=args.report_out,
                          sample_strategy=args.sample_strategy)
    else:
        result = evaluate(GOLD, gold=True, limit=args.limit,
                          mode=args.mode, report_out=args.report_out,
                          sample_strategy=args.sample_strategy)
    print(json.dumps(result, ensure_ascii=False, indent=2)[:18000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
