"""Approval-only lexical assertions (independent human PDF-check required).

This is an extension of the existing Canonical/Dataset schema, NOT an OCR
replacement. Does not use model confidence as review approval.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD
from src.ontology.shacl_validator import validate_graph

ROOT = Path(__file__).resolve().parents[2]
REVIEW_SOURCE = Path("data/reports/qa/vi_vocab_774_review_v4.csv")
APPROVAL_CSV = Path("data/reviewed/vocabulary_meanings_approval_v1.csv")
EX = Namespace("https://alphamini.edu.vn/ontology#")
SHAPE = Path("config/ontology_extensions/reviewed_vocabulary_shapes_v1.ttl")
STATUS = "APPROVED_INDEPENDENT_PDF_CHECK"
SHA = re.compile(r"^[a-f0-9]{64}$")
SOURCE_GRAPH = "urn:alphamini:kb-v3:source:"
REVIEWED_GRAPH = "urn:alphamini:kb-v3:reviewed-vocabulary:"
BAD_REVIEWERS = re.compile(r"(?i)^(?:ai|ollama|qwen|chatgpt|gpt[- ]?\d.*|model|automated|bot)$")
WORD = re.compile(r"^[A-Za-zÀ-ỹđĐ'’ -]{2,95}$")
MEANING = re.compile(r"^[A-Za-zÀ-ỹđĐ0-9 ,.;:/()'’!?+-]{2,180}$")
REQUIRED_IDENTITY = (
    "grade", "volume", "unit", "word_en", "original_pdf_sha256",
    "unit_source_page", "unit_source_block", "wordlist_page", "wordlist_block",
    "printed_ocr_vi",
)
REVIEW_FIELDS = REQUIRED_IDENTITY + (
    "context_sentence", "model_draft_vi", "machine_output_decision",
    "approved_meaning_vi", "reviewer", "reviewed_at_utc", "pdf_checked",
    "independent_human_confirmation", "decision", "review_note",
)


class PromotionGateError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for part in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def canonical_row(record: dict) -> dict:
    return {field: str(record.get(field) or "").strip() for field in REQUIRED_IDENTITY}


def row_identity(row: dict) -> str:
    return hashlib.sha256(json.dumps(canonical_row(row), ensure_ascii=False,
                                  sort_keys=True).encode("utf8")).hexdigest()


def prepare_review_template(*, root: Path = ROOT,
                            source: Path = REVIEW_SOURCE,
                            output: Path = APPROVAL_CSV) -> dict:
    target = root / output
    if target.exists():
        return {"status": "TEMPLATE_EXISTS_UNCHANGED", "path": str(target)}
    with (root / source).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise PromotionGateError("Review source CSV is empty")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(REVIEW_FIELDS))
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") if field not in
                             ("approved_meaning_vi", "reviewer", "reviewed_at_utc",
                              "pdf_checked", "independent_human_confirmation",
                              "decision", "review_note") else ""
                             for field in REVIEW_FIELDS})
    return {"status": "TEMPLATE_CREATED_ALL_PENDING", "path": str(target),
            "rows": len(rows)}


def _approved_rows(root: Path, approval_file: Path) -> tuple[list[dict], int]:
    with (root / approval_file).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not set(REVIEW_FIELDS).issubset(reader.fieldnames):
            raise PromotionGateError("Approval template columns missing")
        rows = list(reader)
    if not rows:
        raise PromotionGateError("Approval file has no review rows")
    valid = []
    for row in rows:
        decision = str(row.get("decision") or "").strip()
        # Unknown/partial statuses are never approvals; an attempt using the
        # target status with missing attestations FAILS rather than gets skipped.
        if decision != STATUS:
            continue
        reviewer = str(row.get("reviewer") or "").strip()
        meaning = str(row.get("approved_meaning_vi") or "").strip()
        note = str(row.get("review_note") or "").strip()
        if (len(reviewer) < 3 or BAD_REVIEWERS.fullmatch(reviewer)
                or row.get("pdf_checked", "").strip() != "YES"
                or row.get("independent_human_confirmation", "").strip() != "YES"
                or len(note) < 10 or not WORD.fullmatch(row.get("word_en", ""))
                or not MEANING.fullmatch(meaning)):
            raise PromotionGateError("Incomplete independent reviewer attestation: "
                                     + row.get("word_en", "")[:80])
        timestamp = str(row.get("reviewed_at_utc") or "")
        try:
            instant = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if instant.tzinfo is None or instant.utcoffset().total_seconds() != 0:
                raise ValueError()
            if instant > datetime.now(timezone.utc):
                raise ValueError()
        except (ValueError, TypeError):
            raise PromotionGateError("Invalid UTC reviewer timestamp") from None
        valid.append(row)
    return valid, len(rows)


def _original_rows(root: Path) -> dict:
    with (root / REVIEW_SOURCE).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    source = {}
    for row in rows:
        key = row_identity(row)
        if key in source:
            raise PromotionGateError("Duplicate original review identity")
        source[key] = row
    return source


def _dataset_block(dataset: dict, page: int, block_id: str) -> dict | None:
    for item in dataset["pages"]:
        if int(item["page_number"]) == page:
            return next((b for b in item.get("blocks", [])
                         if b.get("block_id") == block_id), None)
    return None


def assertion_id(row: dict) -> str:
    identity = {**canonical_row(row),
                "approved_meaning_vi": row["approved_meaning_vi"].strip()}
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False,
                                      sort_keys=True).encode("utf8")).hexdigest()
    return "urn:alphamini:reviewed-vocabulary:" + digest


def validate_approvals(*, root: Path = ROOT,
                       approval_file: Path = APPROVAL_CSV,
                       source_rows: dict | None = None) -> tuple[list[dict], int]:
    approved, total = _approved_rows(root, approval_file)
    if not approved:
        return [], total
    originals = source_rows if source_rows is not None else _original_rows(root)
    book_cache = {}
    accepted = []
    seen = set()
    for row in approved:
        key = row_identity(row)
        source = originals.get(key)
        if source is None:
            raise PromotionGateError("Review row does not match frozen source inventory")
        sha = row["original_pdf_sha256"]
        if not SHA.fullmatch(sha):
            raise PromotionGateError("Invalid PDF SHA")
        book = book_cache.get(sha)
        if book is None:
            source_pdf = (root / "data/canonical" / ("s-" + sha[:32])
                          / "sources/original.pdf")
            dsfile = root / "data/datasets" / ("ds-" + sha[:16]) / "dataset.json"
            canonicalfile = root / "data/canonical" / ("s-" + sha[:32]) / "canonical.json"
            if not all(p.is_file() for p in (source_pdf, dsfile, canonicalfile)):
                raise PromotionGateError("Original PDF/Canonical/Dataset missing")
            if sha256_file(source_pdf) != sha:
                raise PromotionGateError("Original PDF SHA changed")
            ds = json.loads(dsfile.read_text("utf8"))
            ca = json.loads(canonicalfile.read_text("utf8"))
            if (ds.get("source_sha256") != sha or
                    str(ca.get("book", {}).get("source_sha256") or
                        ca.get("book", {}).get("document_id")) != sha):
                raise PromotionGateError("Canonical/Dataset identity mismatch")
            book = (ds, ca)
            book_cache[sha] = book
        ds, _ca = book
        page = int(row["unit_source_page"])
        block = row["unit_source_block"]
        source_block = _dataset_block(ds, page, block)
        word = row["word_en"].strip()
        if (source_block is None
                or not re.search(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])",
                                 str(source_block.get("normalized_text") or ""), re.I)):
            raise PromotionGateError("Unit source block does not contain the headword")
        wpage = str(row.get("wordlist_page") or "").strip()
        wblock = str(row.get("wordlist_block") or "").strip()
        if bool(wpage) != bool(wblock):
            raise PromotionGateError("Wordlist page and block incomplete")
        if wpage:
            wb = _dataset_block(ds, int(wpage), wblock)
            printed = str((wb or {}).get("normalized_text") or "")
            forms = (word, word[:-1]) if word.lower().endswith("s") else (word,)
            if not any(re.search(
                    r"(?<![A-Za-z])" + re.escape(form) + r"(?![A-Za-z])",
                    printed, re.I) for form in forms):
                raise PromotionGateError("Printed Wordlist headword source mismatch")
            page_rows = next((p.get("blocks", []) for p in ds["pages"]
                              if int(p["page_number"]) == int(wpage)), [])
            raw = row.get("printed_ocr_vi") or ""
            if not raw or not any(str(b.get("normalized_text") or "").strip()
                                  == raw.strip() for b in page_rows):
                raise PromotionGateError("Printed Wordlist OCR meaning not in original Dataset")
        # Check actual Unit membership and fingerprint, no title/grade map.
        grade,volume,unit = (int(row[f]) for f in ("grade","volume","unit"))
        profile_path = (root / "data/working/unit_profiles_v1" / sha
                        / f"unit-{unit:02d}.json")
        if not profile_path.is_file():
            raise PromotionGateError("Unit profile not found")
        profile = json.loads(profile_path.read_text("utf8"))
        if (profile.get("grade") != grade or profile.get("volume") != volume
                or profile.get("source_graph") != SOURCE_GRAPH + sha
                or not int(profile["pdf_pages"]["start"]) <= page <
                       int(profile["pdf_pages"]["exclusive_end"])):
            raise PromotionGateError("PDF Unit scope mismatch")
        identifier = assertion_id(row)
        if identifier in seen:
            raise PromotionGateError("Duplicate independent approval")
        seen.add(identifier)
        accepted.append({
            "assertion_id": identifier, "source_sha256": sha,
            "source_graph": SOURCE_GRAPH + sha,
            "graph": REVIEWED_GRAPH + sha, "grade": grade, "volume": volume,
            "unit": unit, "unit_content_sha256": profile.get("content_sha256"),
            "word": word,
            "meaning_vi": row["approved_meaning_vi"].strip(),
            "source_page": page, "source_block": block,
            "wordlist_page": int(wpage) if wpage else None,
            "wordlist_block": wblock or None,
            "raw_meaning_ocr": row.get("printed_ocr_vi") or "",
            "reviewed_by": row["reviewer"].strip(),
            "reviewed_at": row["reviewed_at_utc"].strip(),
            "review_note": row["review_note"].strip(),
            "source_row_sha256": key,
            "approval_status": STATUS, "independent_human_gold": True,
        })
    return accepted, total


def graph_from_assertions(records: list[dict]) -> Graph:
    graph = Graph()
    for row in records:
        item = URIRef(row["assertion_id"])
        sha = row["source_sha256"]
        graph.add((item, RDF.type, EX.ReviewedVocabularyAssertion))
        for predicate, value in [
            (EX.labelEn, Literal(row["word"], lang="en")),
            (EX.translationVi, Literal(row["meaning_vi"], lang="vi")),
            (EX.sourcePdfSha256, Literal(sha)),
            (EX.sourceGraph, URIRef(row["source_graph"])),
            (EX.sourceBlock, URIRef(
                f"urn:alphamini:source:{sha[:16]}:block:{row['source_block']}")),
            # ex:sourceBlockId is reserved for physical SourceBlock nodes;
            # using it on an assertion triggers SourceBlockIdentityShapeV3.
            (EX.reviewedSourceBlockId, Literal(row["source_block"])),
            (EX.sourcePageNumber, Literal(row["source_page"], datatype=XSD.integer)),
            (EX.gradeNumber, Literal(row["grade"], datatype=XSD.integer)),
            (EX.bookNumber, Literal(row["volume"], datatype=XSD.integer)),
            (EX.unitNumber, Literal(row["unit"], datatype=XSD.integer)),
            (EX.reviewedBy, Literal(row["reviewed_by"])),
            (EX.reviewedAt, Literal(row["reviewed_at"], datatype=XSD.dateTime)),
            (EX.approvalStatus, Literal(row["approval_status"])),
            (EX.reviewSourceRowSha256, Literal(row["source_row_sha256"])),
        ]:
            graph.add((item, predicate, value))
        if row["wordlist_block"]:
            graph.add((item, EX.wordlistSourceBlock, URIRef(
                f"urn:alphamini:source:{sha[:16]}:block:{row['wordlist_block']}")))
            graph.add((item, EX.wordlistPageNumber,
                       Literal(row["wordlist_page"], datatype=XSD.integer)))
    return graph


def validate_rdf(records: list[dict], *, root: Path = ROOT) -> dict:
    graph = graph_from_assertions(records)
    shapes = Graph().parse(str(root / SHAPE), format="turtle")
    # Existing unified ontology SHACL remains unchanged and is included here.
    standard = Graph().parse(str(root / "ontology/education_shapes.ttl"),
                             format="turtle")
    shapes += standard
    report = validate_graph(graph, shapes_graph=shapes)
    return {"conforms": report.conforms, "violations": report.violations_text,
            "triple_count": len(graph)}
