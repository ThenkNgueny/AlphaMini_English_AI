"""P2-P4 reproducible, fail-closed OCR quality audit over SHA-pinned original PDFs.

Reads only official source registry, canonical PDF/JSON and Dataset/Gold draft.
Writes audit artifacts under data/reports/ocr_acceptance_v1 and review CSVs.
Never alters canonical Dataset, Gold approvals, RDF/Fuseki or original PDF.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data/collections/official_sources.json"
QUEUE = ROOT / "data/qa_eval/gold_ocr_review_queue_v2.json"
CANDIDATES = ROOT / "data/qa_eval/competency_gold_candidates_v1.json"
OUTPUT = ROOT / "data/reports/ocr_acceptance_v1"
MANUAL_FIELDS = ("reference_text", "reviewer", "pdf_checked", "review_decision", "review_note")
P2_COLUMNS = (
    "priority", "grade", "volume", "source_filename", "source_sha256",
    "pdf_sha256_verified", "dataset_id", "page", "block_id", "source_text",
    "dataset_canonical_text_exact", "dataset_canonical_page_exact",
    "source_page_matches", "document_sha_matches", "queue_text_matches",
    "unit_title_candidates", "reading_order", "reading_order_conflict",
    "coordinate_space", "native_pdf_text_characters", "ocr_raw_contains_block_text",
    "content_reason", "ocr_quality_confidence", "ocr_quality_reasons",
    "original_pdf_render", "candidate_ids", "review_status", "unit_title_verified", "unit_number_verified", "reading_order_verified",
    "reference_text", "reviewer", "pdf_checked", "review_decision", "review_note",
)
P3_COLUMNS = (
    "grade", "volume", "source_sha256", "page", "block_id", "normalized_text",
    "primary_reason", "review_reasons", "diagnostic_layer", "diagnostic_priority",
    "ocr_confidence", "ocr_quality_needs_review", "ocr_quality_reasons",
    "content_confidence", "reading_order", "sequence", "reading_order_conflict",
    "source_in_gold_evidence", "remediation_route", "original_pdf", "original_pdf_page",
    "decision", "corrected_text", "reviewer", "review_note",
)
P4_COLUMNS = (
    "grade", "volume", "source_sha256", "page", "block_id",
    "dataset_text", "source_block_sha256", "needs_review",
    "review_reasons", "ocr_confidence", "sample_stratum", "original_pdf_render",
    "reference_text", "reviewer", "pdf_checked", "review_decision", "review_note",
)

def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()

def sha_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

REVIEW_METADATA_FIELDS = frozenset({
    "review_status", "pdf_checked", "reviewer", "review_note",
    "reviewed_at", "human_gold",
})


def candidate_semantic_sha256(fixture: dict) -> str:
    """Pin every source/question/expected field; exclude only review metadata.

    The release gate separately validates named independent attestations.
    A semantic edit requires a newly validated source audit, not this bypass.
    """
    if not isinstance(fixture.get("cases"), list):
        raise ValueError("INVALID_CANDIDATE_CASES")
    projected = {**fixture, "cases": [
        {k:v for k,v in case.items() if k not in REVIEW_METADATA_FIELDS}
        for case in fixture["cases"]
    ]}
    return hashlib.sha256(json.dumps(projected, ensure_ascii=False,
        sort_keys=True, separators=(",", ":")).encode("utf8")).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8"))

def atomic_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".pending")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    tmp.replace(path)

def manual_preserving_csv(path: Path, rows: list[dict], columns, key_fields=("source_sha256", "page", "block_id")) -> None:
    """Preserve independent review only when stable source text and identity match."""
    previous = {}
    if path.exists():
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for item in csv.DictReader(handle):
                previous[tuple(str(item.get(k, "")) for k in key_fields)] = item
    for row in rows:
        prev = previous.get(tuple(str(row.get(k, "")) for k in key_fields))
        if prev and (prev.get("dataset_text", prev.get("source_text", prev.get("normalized_text"))) ==
                     row.get("dataset_text", row.get("source_text", row.get("normalized_text")))):
            for key in MANUAL_FIELDS:
                if key in row:
                    row[key] = prev.get(key, row.get(key, ""))
            for key in ("unit_title_verified", "unit_number_verified", "reading_order_verified", "corrected_text"):
                if key in row:
                    row[key] = prev.get(key, row[key])
            if "review_status" in row:
                row["review_status"] = prev.get("review_status", row["review_status"])
            if "decision" in row:
                row["decision"] = prev.get("decision", row["decision"])
            if "reviewer" in row:
                row["reviewer"] = prev.get("reviewer", row["reviewer"])
            if "review_note" in row:
                row["review_note"] = prev.get("review_note", row["review_note"])
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(".csv.pending")
    with stage.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    stage.replace(path)

def truth_is_reviewed(row: dict) -> bool:
    reviewer = (row.get("reviewer") or "").strip()
    if reviewer.casefold() in {"ai", "llm", "gpt", "auto", "test human", "automated", "machine"}:
        return False
    return (
        row.get("pdf_checked", "").strip().lower() in {"true", "1", "yes"} and
        row.get("review_decision") in {"APPROVED_MATCH", "APPROVED_CORRECTION", "APPROVED_NON_TEXT_FALSE_POSITIVE"} and
        len(reviewer) >= 3 and len((row.get("review_note") or "").strip()) >= 15 and
        (bool((row.get("reference_text") or "").strip())
         if row.get("review_decision") != "APPROVED_NON_TEXT_FALSE_POSITIVE"
         else (not (row.get("reference_text") or "").strip()
               and bool(normalized_for_metric(row.get("dataset_text") or ""))))
    )

def levenshtein(a, b) -> int:
    """Memory-bounded exact edit distance, used only with independently approved text."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]

def normalized_for_metric(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())

def reviewed_cer_wer(rows: list[dict]) -> dict:
    """No synthetic ground truth; denominator is independently reviewed characters/words."""
    character_edits = character_count = word_edits = word_count = approved = 0
    by_source = defaultdict(lambda: [0, 0, 0, 0, 0])
    for row in rows:
        if not truth_is_reviewed(row):
            continue
        truth = normalized_for_metric(row["reference_text"])
        result = normalized_for_metric(row["dataset_text"])
        chars, words = list(truth), truth.split()
        ce, we = levenshtein(chars, list(result)), levenshtein(words, result.split())
        approved += 1
        character_edits += ce
        character_count += len(chars)
        word_edits += we
        word_count += len(words)
        a = by_source[row["source_sha256"]]
        a[0] += 1
        a[1] += ce
        a[2] += len(chars)
        a[3] += we
        a[4] += len(words)
    return {
        "status": "HUMAN_GROUND_TRUTH_AVAILABLE" if approved else "NOT_MEASURABLE_NO_INDEPENDENT_GROUND_TRUTH",
        "reviewed_samples": approved, "total_samples": len(rows),
        "reviewed_non_text_false_positives": sum(
            truth_is_reviewed(row) and row.get("review_decision") == "APPROVED_NON_TEXT_FALSE_POSITIVE"
            for row in rows),
        "character_errors": character_edits if approved else None,
        "reference_characters": character_count if approved else None,
        "word_errors": word_edits if approved else None,
        "reference_words": word_count if approved else None,
        "CER": character_edits / character_count if character_count else None,
        "WER": word_edits / word_count if word_count else None,
        "by_source": {
            k: {"reviewed_samples": v[0], "CER": v[1]/v[2] if v[2] else None,
                "WER": v[3]/v[4] if v[4] else None}
            for k, v in sorted(by_source.items())
        },
        "metric_rules": "NFC text, collapse whitespace, case-sensitive exact Levenshtein; pooled character/word denominators.",
    }

def original_sources() -> tuple[list[dict], list[dict]]:
    import pymupdf
    reg = load(OFFICIAL)
    registered = []
    for official in reg["sources"]:
        sha = official["source_sha256"]
        directory = ROOT / "data/canonical" / ("s-" + sha[:32])
        original = directory / "sources/original.pdf"
        manifest = directory / "manifest.json"
        canonical_file = directory / "canonical.json"
        dataset_file = ROOT / "data/datasets" / official["dataset_id"] / "dataset.json"
        if not all(x.is_file() for x in (original, manifest, canonical_file, dataset_file)):
            raise ValueError(f"MISSING_CANONICAL_SOURCE: {official['grade']} {official['volume']}")
        pdf_hash = sha_file(original)
        metadata = load(manifest)
        if pdf_hash != sha or metadata.get("source_sha256") != sha:
            raise ValueError("SHA_MISMATCH: " + str(original))
        if metadata.get("source_copy") != "sources/original.pdf":
            raise ValueError("CANONICAL_COPY_PATH_CHANGED: " + str(original))
        with pymupdf.open(original) as pdf:
            count = len(pdf)
        registered.append({**official, "pdf_path": original, "canonical_path": canonical_file,
                           "dataset_path": dataset_file, "pdf_pages": count,
                           "source_pdf_verified": True,
                           "canonical_sha256": sha_file(canonical_file),
                           "dataset_sha256": sha_file(dataset_file)})
    pdfs = list((ROOT / "data/canonical").glob("s-*/sources/*.pdf"))
    registered_sha = {row["source_sha256"] for row in registered}
    extras = [{"source_sha256": sha_file(p), "path": str(p.relative_to(ROOT))}
              for p in pdfs if sha_file(p) not in registered_sha]
    if len(registered) != 16 or len({r["source_sha256"] for r in registered}) != 16:
        raise ValueError("OFFICIAL_EXPECTED_16_UNIQUE_PDF_SOURCES")
    return registered, extras

def diagnostic_layer(block: dict) -> str:
    reasons = block.get("review_reasons") or []
    if "NO_CONTENT_EVIDENCE" in reasons:
        return "CONTENT_CLASSIFICATION_UNGROUNDED"
    if "AMBIGUOUS_TOKEN_OR_SENTENCE" in reasons:
        return "LINGUISTIC_SEGMENTATION_AMBIGUOUS"
    if "VOCABULARY_GATE_AMBIGUOUS" in reasons:
        return "VOCABULARY_SEMANTIC_CLASSIFICATION_AMBIGUOUS"
    if (block.get("quality") or {}).get("needs_review"):
        return "OCR_RECOGNITION_LOW_CONFIDENCE"
    return "OTHER_UNCERTAIN_CLASSIFICATION"

def render_pdf_page(pdf, pnum: int, destination: Path, *, dpi=112) -> None:
    if destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    pix = pdf[pnum - 1].get_pixmap(matrix=__import__("pymupdf").Matrix(dpi / 72, dpi / 72),
                                 alpha=False)
    # Temporary + rename avoids falsely treating interrupted renders as complete.
    pending = destination.with_suffix(".pending.png")
    pix.save(str(pending))
    pending.replace(destination)

def build_audit(*, render: bool = True, sample_per_source: int = 12) -> dict:
    import pymupdf
    registered, extras = original_sources()
    qq = load(QUEUE)
    candidate_map = {x["id"]: x for x in load(CANDIDATES)["cases"]}
    targets = qq["top_priority"]
    direct = [a for a in targets if a["needs_review"]]
    if len(targets) != 95 or len(direct) != 11:
        raise ValueError(f"GOLD_QUEUE_CHANGED: expected 95/11, found {len(targets)}/{len(direct)}")
    by_sha = {x["source_sha256"]: x for x in registered}
    lookup = {(a["source_sha256"], int(a["page"]), a["block_id"]): a for a in targets}
    if len(lookup) != 95:
        raise ValueError("DUPLICATED_GOLD_EVIDENCE_IDS")
    P2 = []
    P3 = []
    P3_QUALITY = []
    P4 = []
    diag = Counter()
    quality_reasons = Counter()
    overlap_quality_and_content = 0
    low_ocr = high_ocr = 0
    machine_errors = []
    book_counts = []
    native_pages = {}
    sample_seeds = random.Random(20261123)

    for item in sorted(registered, key=lambda x: (x["grade"], x["volume"])):
        sha = item["source_sha256"]
        dataset = load(item["dataset_path"])
        canonical = load(item["canonical_path"])
        if (dataset.get("source_sha256") != sha or canonical.get("book", {}).get("source_sha256", sha) != sha or
                int(dataset["total_pages"]) != item["pdf_pages"]):
            raise ValueError(f"ORIGINAL_CANONICAL_DATASET_INCONSISTENT: {sha}")
        canonical_blocks = {b["block_id"]: b for b in canonical["blocks"]}
        canonical_pages = {int(p["page_number"]): p for p in canonical["pages"]}
        if len(canonical_pages) != item["pdf_pages"]:
            raise ValueError(f"CANONICAL_PAGES_MISMATCH: {sha}")
        perbook_strata = defaultdict(list)
        perbook_counter = Counter()
        with pymupdf.open(item["pdf_path"]) as pdf:
            for dpage in dataset["pages"]:
                page_num = int(dpage["page_number"])
                source_page = canonical_pages.get(page_num)
                if not source_page:
                    raise ValueError(f"MISSING_CANONICAL_PAGE: {sha}:{page_num}")
                page_blocks = dpage["blocks"]
                seen_ids = set()
                order_counts = Counter(b.get("reading_order") for b in page_blocks
                                       if b.get("reading_order") is not None)
                for block in page_blocks:
                    bid = block["block_id"]
                    if bid in seen_ids:
                        machine_errors.append({"source_sha256": sha, "page": page_num,
                                               "block_id": bid, "type": "DUPLICATE_BLOCK_ID"})
                    seen_ids.add(bid)
                    flag = bool(block.get("needs_review"))
                    key = (sha, page_num, bid)
                    target = lookup.get(key)
                    orig = canonical_blocks.get(bid)
                    text = str(block.get("normalized_text") or "")
                    qual = block.get("quality") or {}
                    qc = qual.get("confidence")
                    conflict = bool(block.get("reading_order") is not None and
                                    order_counts[block["reading_order"]] > 1)
                    if qual.get("needs_review"):
                        quality_reasons.update(qual.get("review_reasons") or ["UNKNOWN_OCR_QUALITY"])
                        if flag:
                            overlap_quality_and_content += 1
                        P3_QUALITY.append({
                            "grade": item["grade"], "volume": item["volume"], "source_sha256": sha,
                            "page": page_num, "block_id": bid, "normalized_text": text,
                            "primary_reason": (qual.get("review_reasons") or ["UNKNOWN_QUALITY"])[0],
                            "review_reasons": "|".join(block.get("review_reasons") or []),
                            "diagnostic_layer": "OCR_QUALITY_RISK_UNVERIFIED",
                            "diagnostic_priority": "P0_GOLD" if target else "P1_OCR_RECOGNITION",
                            "ocr_confidence": qc, "ocr_quality_needs_review": True,
                            "ocr_quality_reasons": "|".join(qual.get("review_reasons") or []),
                            "content_confidence": block.get("confidence"),
                            "reading_order": block.get("reading_order"), "sequence": block.get("sequence"),
                            "reading_order_conflict": conflict, "source_in_gold_evidence": bool(target),
                            "remediation_route": "Visually verify original printed characters; do not assume low OCR confidence means error",
                            "decision": "PENDING_ORIGINAL_PDF_REVIEW", "corrected_text": "",
                            "reviewer": "", "review_note": "",
                            "original_pdf": str(item["pdf_path"].relative_to(ROOT)),
                            "original_pdf_page": page_num,
                        })
                    if flag:
                        layer = diagnostic_layer(block)
                        diag[layer] += 1
                        perbook_counter[layer] += 1
                        if isinstance(qc, (int, float)) and qc < .5:
                            low_ocr += 1
                        if isinstance(qc, (int, float)) and qc >= .9:
                            high_ocr += 1
                        suggested = {
                            "CONTENT_CLASSIFICATION_UNGROUNDED": "Review printed context/region; do not auto-relabel semantic type",
                            "LINGUISTIC_SEGMENTATION_AMBIGUOUS": "Check token/sentence boundary against rendered printed page",
                            "VOCABULARY_SEMANTIC_CLASSIFICATION_AMBIGUOUS": "Check glossary/lesson context; do not create WordSense",
                            "OCR_RECOGNITION_LOW_CONFIDENCE": "Compare individual characters against the original page",
                        }.get(layer, "Manual source comparison required")
                        P3.append({
                            "grade": item["grade"], "volume": item["volume"], "source_sha256": sha,
                            "page": page_num, "block_id": bid, "normalized_text": text,
                            "primary_reason": (block.get("review_reasons") or ["UNKNOWN"])[0],
                            "review_reasons": "|".join(block.get("review_reasons") or []),
                            "diagnostic_layer": layer,
                            "diagnostic_priority": "P0_GOLD" if target else
                                                   "P1_OCR_CONFIDENCE" if qual.get("needs_review") else "P2_CONTENT",
                            "ocr_confidence": qc, "ocr_quality_needs_review": bool(qual.get("needs_review")),
                            "ocr_quality_reasons": "|".join(qual.get("review_reasons") or []),
                            "content_confidence": block.get("confidence"),
                            "reading_order": block.get("reading_order"), "sequence": block.get("sequence"),
                            "reading_order_conflict": conflict, "source_in_gold_evidence": bool(target),
                            "remediation_route": suggested, "decision": "PENDING_ORIGINAL_PDF_REVIEW",
                            "corrected_text": "", "reviewer": "", "review_note": "",
                            "original_pdf": str(item["pdf_path"].relative_to(ROOT)),
                            "original_pdf_page": page_num,
                        })
                    if page_num > 5 and text.strip():
                        # Deliberately include OCR quality-only warnings, which the
                        # 7,562 semantic-classification warnings do not cover.
                        ocr_flag = bool(qual.get("needs_review"))
                        stratum = ("BOTH_WARNINGS" if flag and ocr_flag else
                                   "OCR_QUALITY_ONLY" if ocr_flag else
                                   "CONTENT_ONLY" if flag else "CLEAN_CONTROL")
                        perbook_strata[stratum].append(block)
                    if not target:
                        continue
                    if not orig:
                        machine_errors.append({"source_sha256": sha, "page": page_num,
                                               "block_id": bid, "type": "NO_CANONICAL_BLOCK"})
                    native_key = (sha, page_num)
                    if native_key not in native_pages:
                        native_pages[native_key] = len(pdf[page_num - 1].get_text().strip())
                    ocr_raw = ((source_page.get("raw_sources") or {}).get("ocr") or {}).get("raw_text") or ""
                    page_image = OUTPUT / "pdf_pages" / f"g{item['grade']:02d}v{item['volume']}_p{page_num:04d}.png"
                    if render:
                        render_pdf_page(pdf, page_num, page_image)
                    proposed_titles = set()
                    for c_id in target["candidate_ids"]:
                        c = candidate_map.get(c_id)
                        if not c:
                            machine_errors.append({"type": "UNKNOWN_CANDIDATE_ID", "id": c_id})
                            continue
                        exp = c.get("expected") or {}
                        for name in ("title", "unit_title", "printed_title"):
                            if exp.get(name):
                                proposed_titles.add(str(exp[name]))
                    P2.append({
                        "priority": ("P0_CONTENT_FLAGGED" if flag else
                                     "P0_OCR_QUALITY_FLAGGED" if qual.get("needs_review") else
                                     "P1_OTHER_GOLD"),
                        "grade": item["grade"], "volume": item["volume"],
                        "source_filename": item["source_filename"], "source_sha256": sha,
                        "pdf_sha256_verified": True, "dataset_id": item["dataset_id"],
                        "page": page_num, "block_id": bid, "source_text": text,
                        "dataset_canonical_text_exact": bool(orig and orig.get("normalized_text") == text),
                        "dataset_canonical_page_exact": bool(orig and orig.get("page_number") == page_num),
                        "source_page_matches": block.get("page_number") == page_num,
                        "document_sha_matches": block.get("document_id") == sha,
                        "queue_text_matches": text == target["source_block_text_excerpt"],
                        "unit_title_candidates": "|".join(sorted(proposed_titles)),
                        "reading_order": block.get("reading_order"),
                        "reading_order_conflict": conflict,
                        "coordinate_space": (block.get("layout") or {}).get("coordinate_space"),
                        "native_pdf_text_characters": native_pages[native_key],
                        "ocr_raw_contains_block_text": text.casefold() in ocr_raw.casefold(),
                        "content_reason": "|".join(block.get("review_reasons") or []),
                        "ocr_quality_confidence": qc,
                        "ocr_quality_reasons": "|".join(qual.get("review_reasons") or []),
                        "original_pdf_render": str(page_image.relative_to(ROOT)),
                        "candidate_ids": "|".join(target["candidate_ids"]),
                        "review_status": "PENDING_INDEPENDENT_ORIGINAL_PDF_REVIEW",
                        "unit_title_verified": "", "unit_number_verified": "", "reading_order_verified": "",
                        "reference_text": "", "reviewer": "", "pdf_checked": "",
                        "review_decision": "", "review_note": "",
                    })
            target_counts = {
                "OCR_QUALITY_ONLY": sample_per_source // 3,
                "CONTENT_ONLY": sample_per_source // 4,
                "BOTH_WARNINGS": sample_per_source // 6,
                "CLEAN_CONTROL": sample_per_source -
                                 (sample_per_source // 3 + sample_per_source // 4 + sample_per_source // 6),
            }
            sampled = {}
            sampled_ids = set()
            for stratum, count in target_counts.items():
                candidates = perbook_strata[stratum]
                sampled[stratum] = sample_seeds.sample(candidates, min(count, len(candidates)))
                sampled_ids.update(x["block_id"] for x in sampled[stratum])
            missing = sample_per_source - sum(len(v) for v in sampled.values())
            if missing:
                for stratum in ("OCR_QUALITY_ONLY", "CONTENT_ONLY", "BOTH_WARNINGS", "CLEAN_CONTROL"):
                    remaining = [b for b in perbook_strata[stratum] if b["block_id"] not in sampled_ids]
                    extra = sample_seeds.sample(remaining, min(missing, len(remaining)))
                    sampled[stratum].extend(extra)
                    sampled_ids.update(b["block_id"] for b in extra)
                    missing -= len(extra)
                    if not missing:
                        break
            if missing:
                raise ValueError(f"NOT_ENOUGH_STRATIFIED_OCR_SAMPLES: {sha}")
            for stratum, blocks in sampled.items():
                for b in blocks:
                    pnum = int(b["page_number"])
                    image = OUTPUT / "pdf_pages" / f"g{item['grade']:02d}v{item['volume']}_p{pnum:04d}.png"
                    if render:
                        render_pdf_page(pdf, pnum, image)
                    text = b.get("normalized_text") or ""
                    P4.append({
                        "grade": item["grade"], "volume": item["volume"],
                        "source_sha256": sha, "page": pnum, "block_id": b["block_id"],
                        "dataset_text": text, "source_block_sha256": sha_text(text),
                        "needs_review": bool(b.get("needs_review")),
                        "review_reasons": "|".join(b.get("review_reasons") or []),
                        "ocr_confidence": (b.get("quality") or {}).get("confidence"),
                        "sample_stratum": stratum,
                        "original_pdf_render": str(image.relative_to(ROOT)),
                        "reference_text": "", "reviewer": "", "pdf_checked": "",
                        "review_decision": "", "review_note": "",
                    })
        book_counts.append({
            "grade": item["grade"], "volume": item["volume"], "sha256": sha,
            "source_filename": item["source_filename"], "pdf_pages": item["pdf_pages"],
            "canonical_pdf_sha_verified": True,
            "canonical_sha256": item["canonical_sha256"], "dataset_sha256": item["dataset_sha256"],
            "flagged_blocks": sum(perbook_counter.values()),
            "flagged_breakdown": dict(perbook_counter),
        })
    P2.sort(key=lambda x: (0 if x["priority"]=="P0_CONTENT_FLAGGED" else
                           1 if x["priority"]=="P0_OCR_QUALITY_FLAGGED" else 2,
                           int(x["grade"]), int(x["volume"]), int(x["page"]), str(x["block_id"])))
    P3.sort(key=lambda x: (0 if x["source_in_gold_evidence"] else 1,
                           0 if x["ocr_quality_needs_review"] else 1,
                           int(x["grade"]), int(x["volume"]), int(x["page"]), str(x["block_id"])))
    P3_QUALITY.sort(key=lambda x: (0 if x["source_in_gold_evidence"] else 1,
                                   int(x["grade"]), int(x["volume"]), int(x["page"]), str(x["block_id"])))
    P4.sort(key=lambda x: (x["grade"], x["volume"], x["sample_stratum"], x["page"], x["block_id"]))
    if (len(P2) != 95 or
            sum(x["priority"]=="P0_CONTENT_FLAGGED" for x in P2)!=11 or
            sum(x["priority"]=="P0_OCR_QUALITY_FLAGGED" for x in P2)!=24):
        raise ValueError(f"P2_TARGET_MATCH_FAILURE {len(P2)}")
    if len(P3) != 7562:
        raise ValueError(f"P3_OFFICIAL_FLAG_COUNT_CHANGED {len(P3)} != 7562")
    if len(P3_QUALITY) != 20724:
        raise ValueError(f"P3_OCR_QUALITY_FLAG_COUNT_CHANGED {len(P3_QUALITY)} != 20724")
    if machine_errors:
        raise ValueError("SOURCE_INTEGRITY_ERRORS: " + json.dumps(machine_errors[:5]))
    manual_preserving_csv(OUTPUT / "p2_gold_95_review.csv", P2, P2_COLUMNS)
    manual_preserving_csv(OUTPUT / "p3_ocr_7562_triage.csv", P3, P3_COLUMNS)
    manual_preserving_csv(OUTPUT / "p3_ocr_quality_20724_triage.csv", P3_QUALITY, P3_COLUMNS)
    manual_preserving_csv(OUTPUT / "p4_stratified_ground_truth.csv", P4, P4_COLUMNS)
    # Read the completed CSV to ensure preserved human decisions—not empty in-memory defaults—control metrics.
    with (OUTPUT / "p4_stratified_ground_truth.csv").open("r", encoding="utf-8-sig", newline="") as handle:
        checked_sample = list(csv.DictReader(handle))
    metrics = reviewed_cer_wer(checked_sample)
    report = {
        "schema_version": 1,
        "scope": "16_SHA_PINNED_GLOBAL_SUCCESS_SOURCES_ONLY",
        "extra_canonical_pdfs_excluded": extras,
        "pdf_source_verified": len(registered),
        "p2": {
            "status": "PDF_RENDERED_SOURCE_METADATA_AUDITED_HUMAN_TEXT_CHECK_PENDING",
            "direct_flagged_blocks": len(direct), "all_unique_gold_blocks": len(P2),
            "ocr_quality_only_flagged_gold_blocks": 24,
            "total_high_priority_gold_blocks": 35,
            "metadata_consistent": sum(all(x[k] for k in (
                "dataset_canonical_text_exact", "dataset_canonical_page_exact",
                "source_page_matches", "document_sha_matches", "queue_text_matches",
                "pdf_sha256_verified",
            )) for x in P2),
            "source_text_in_raw_ocr": sum(bool(x["ocr_raw_contains_block_text"]) for x in P2),
            "native_pdf_text_available_pages": sum(x["native_pdf_text_characters"] > 0 for x in P2),
            "original_pdf_pages_rendered": len({x["original_pdf_render"] for x in P2
                                               if (ROOT / x["original_pdf_render"]).is_file()}),
            "human_text_reviewed": 0, "human_gold_approved": 0,
            "review_file": "data/reports/ocr_acceptance_v1/p2_gold_95_review.csv",
        },
        "p3": {
            "status": "CLASSIFIED_NONDESTRUCTIVELY_HUMAN_RESOLUTION_PENDING",
            "flagged_blocks": len(P3), "by_diagnostic_layer": dict(diag),
            "ocr_quality_flagged_blocks": len(P3_QUALITY),
            "ocr_quality_reason_counts": dict(quality_reasons),
            "overlap_content_and_ocr_quality": overlap_quality_and_content,
            "unique_flagged_blocks": len(P3) + len(P3_QUALITY) - overlap_quality_and_content,
            "ocr_quality_only_flagged_blocks": len(P3_QUALITY) - overlap_quality_and_content,
            "flagged_with_high_quality_ocr_confidence_ge_0_9": high_ocr,
            "flagged_with_ocr_confidence_lt_0_5": low_ocr,
            "all_marked_decision_pending": True,
            "review_file": "data/reports/ocr_acceptance_v1/p3_ocr_7562_triage.csv",
            "ocr_quality_review_file": "data/reports/ocr_acceptance_v1/p3_ocr_quality_20724_triage.csv",
        },
        "p4": {
            **metrics,
            "status": "P4_BLOCKED_NO_INDEPENDENT_TRANSCRIPTION" if not metrics["reviewed_samples"]
                      else "PARTIAL_GROUND_TRUTH_NOT_FULL_ACCEPTANCE",
            "sampling": "deterministic seed=20261123; 12 blocks/book split OCR_QUALITY_ONLY 4, CONTENT_ONLY 3, BOTH_WARNINGS 2, CLEAN_CONTROL 3; exclude PDF pages 1-5",
            "target_CER": 0.01, "target_WER": 0.02,
            "acceptance_allowed": False,
            "review_file": "data/reports/ocr_acceptance_v1/p4_stratified_ground_truth.csv",
        },
        "source_books": book_counts,
        "immutable_inputs": {
            "official_sources_sha256": sha_file(OFFICIAL),
            "gold_ocr_queue_sha256": sha_file(QUEUE),
            "gold_candidates_sha256": sha_file(CANDIDATES),
            "gold_candidates_semantic_sha256": candidate_semantic_sha256(load(CANDIDATES)),
            "source_pdf_sha256s": sorted(item["source_sha256"] for item in registered),
        },
        "invariants": {
            "canonical_or_dataset_modified": False, "gold_status_changed": False,
            "fuseki_written": False, "auto_approved_human_review": False,
        },
    }
    atomic_json(OUTPUT / "summary.json", report)
    return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--sample-per-source", type=int, default=12)
    args = parser.parse_args()
    if args.sample_per_source < 2 or args.sample_per_source > 30:
        parser.error("--sample-per-source must be 2..30")
    result = build_audit(render=not args.no_render, sample_per_source=args.sample_per_source)
    print(json.dumps({
        "status": "MACHINE_TRIAGE_COMPLETE_MANUAL_GOLD_AND_GROUND_TRUTH_PENDING",
        "source_pdf_sha_verified": result["pdf_source_verified"],
        "extra_canonical_pdfs_excluded": len(result["extra_canonical_pdfs_excluded"]),
        "p2": result["p2"], "p3": result["p3"],
        "p4": {k: result["p4"][k] for k in (
            "status", "total_samples", "reviewed_samples", "CER", "WER", "acceptance_allowed")},
        "report": str(OUTPUT / "summary.json"),
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
