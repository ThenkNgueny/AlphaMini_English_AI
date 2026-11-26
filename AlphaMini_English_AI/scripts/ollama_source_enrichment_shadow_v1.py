"""Ollama-assisted *unverified* vocabulary supplementation, NEVER OCR Gold.

Reads frozen QA Silver candidates, finds source-anchored unit headwords in a
verified original PDF's Dataset, and asks an existing text Ollama model for
tentative Vietnamese meaning/IPA notes. Human validation is mandatory.
No modifications to source PDFs, canonical, Dataset, RDF, Fuseki, Gold or QA.
This is NOT image OCR; text-only Ollama cannot read an image-only PDF page.

Usage:
  python -m scripts.ollama_source_enrichment_shadow_v1 --limit 6
  python -m scripts.ollama_source_enrichment_shadow_v1 --dry-run --limit 12
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
SILVER = ROOT / "data/qa_eval/grade1_12_source_silver_v1.json"
OUTPUT = ROOT / "data/reports/qa/ollama_source_enrichment_shadow_v1.json"
REVIEW = ROOT / "data/reports/qa/ollama_source_enrichment_review_v1.csv"
API = "http://127.0.0.1:11434"
SOURCE = "urn:alphamini:kb-v3:source:"
SAFE_WORD = re.compile(r"^[a-zA-Z][a-zA-Z'’ -]{1,70}$")
SHA = re.compile(r"^[0-9a-f]{64}$")

MEANING_PROMPT = """Bạn là trợ lý dịch Anh - Việt. Chỉ dịch từ hoặc cụm từ được đưa vào, không trả lời bằng tiếng Anh, không trình bày giải thích.
Nếu từ OCR bị lỗi hoặc không nhận dạng được, chỉ viết UNKNOWN.
Từ tiếng Anh: {word}
Tên Unit trong sách: {unit_title}
Dòng OCR gốc: {evidence_text}
Bản dịch tiếng Việt ngắn gọn:"""

IPA_PROMPT = """Provide an IPA pronunciation for the supplied English word or phrase.
Respond ONLY with slash-wrapped IPA, e.g. /.../, or UNKNOWN if you are uncertain.
No English gloss or transcription of the input spelling. This is NOT verification against the PDF.
English term: {word}
IPA:"""



def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def candidate_cases() -> list[dict]:
    fixture = json.loads(SILVER.read_text(encoding="utf8"))
    unique: dict[tuple[str, int, str], dict] = {}
    for c in fixture["cases"]:
        if c.get("kind") not in {"meaning", "ipa"}:
            continue
        expected = c.get("expected") or {}
        word = str(expected.get("word") or "").strip()
        sha = c.get("source_sha256", "")
        unit = expected.get("unit")
        if not SHA.fullmatch(sha) or not word or not SAFE_WORD.fullmatch(word):
            continue
        try:
            unit = int(unit)
        except (TypeError, ValueError):
            continue
        if not 1 <= unit <= 30:
            continue
        key = (sha, unit, word.casefold())
        if key not in unique:
            unique[key] = {
                "source_sha256": sha, "grade": int(c["grade"]),
                "volume": int(c["volume"]), "unit": unit,
                "word": word, "case_ids": [c["id"]],
            }
        else:
            unique[key]["case_ids"].append(c["id"])
    return list(unique.values())


def _source_detail(candidate: dict) -> dict | None:
    """Fail closed unless original PDF SHA, exact Unit & live Dataset match."""
    sha = candidate["source_sha256"]
    if not SHA.fullmatch(sha):
        return None
    pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
    profile_path = (
        ROOT / "data/working/unit_profiles_v1" / sha
        / f"unit-{candidate['unit']:02d}.json"
    )
    dataset_path = ROOT / "data/datasets" / ("ds-" + sha[:16]) / "dataset.json"
    if not all(p.is_file() for p in (pdf, profile_path, dataset_path)):
        return None
    if file_sha256(pdf) != sha:
        return None
    profile = json.loads(profile_path.read_text(encoding="utf8"))
    dataset = json.loads(dataset_path.read_text(encoding="utf8"))
    if (profile.get("source_graph") != SOURCE + sha
            or profile.get("grade") != candidate["grade"]
            or profile.get("volume") != candidate["volume"]
            or profile.get("unit") != candidate["unit"]
            or dataset.get("source_sha256") != sha):
        return None
    matches = [
        w for w in profile.get("vocabulary", [])
        if str(w.get("word") or "").casefold() == candidate["word"].casefold()
    ]
    if not matches:
        return None
    start = int(profile["pdf_pages"]["start"])
    stop = int(profile["pdf_pages"]["exclusive_end"])
    matched_proofs = {
        (e.get("block"), int(e.get("page", -1)))
        for w in matches for e in w.get("evidence", [])
        if e.get("graph") == SOURCE + sha
        and isinstance(e.get("page"), int)
        and start <= e["page"] < stop
    }
    if not matched_proofs:
        return None
    for page in dataset.get("pages", []):
        page_num = int(page.get("page_number") or 0)
        if not start <= page_num < stop:
            continue
        for b in page.get("blocks", []):
            if (b.get("block_id"), page_num) not in matched_proofs:
                continue
            txt = str(b.get("normalized_text") or b.get("text") or "")
            word = candidate["word"]
            if not re.search(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])",
                             txt, flags=re.I):
                continue
            return {
                "source_block_id": b["block_id"],
                "source_page": page_num,
                "source_block_text": txt,
                "source_graph": SOURCE + sha,
                "unit_title": str(profile.get("title") or ""),
                "original_pdf_sha256_verified": True,
                "data_status": "OCR_SOURCE_VERIFIED_NOT_TEXT_GOLD",
            }
    return None


def parse_model_draft(body: str) -> dict:
    """Reject malformed response; sanitization is NOT fact verification."""
    try:
        value = json.loads(body)
    except (ValueError, TypeError):
        return {"meaning_vi": "", "ipa": "", "uncertain": True,
                "note": "model_response_not_json"}
    if not isinstance(value, dict):
        return {"meaning_vi": "", "ipa": "", "uncertain": True,
                "note": "model_response_not_object"}
    result = {}
    for field, maximum in [("meaning_vi", 130), ("ipa", 100), ("note", 180)]:
        content = str(value.get(field) or "").strip()
        # No HTML, markup or multi-line payload in unreviewed annotations.
        if ("<" in content or ">" in content or
                any(ord(ch) < 32 for ch in content) or len(content) > maximum):
            content = ""
        result[field] = content
    result["uncertain"] = True  # ALWAYS, despite model's self-assessment.
    return result


def get_model() -> str | None:
    response = requests.get(API + "/api/tags", timeout=5)
    response.raise_for_status()
    for model in response.json().get("models", []):
        capabilities = model.get("capabilities") or []
        if ("completion" in capabilities and "vision" not in capabilities
                and str(model.get("name") or "").startswith("qwen3")):
            return str(model["name"])
    return None


def run(*, limit: int = 6, dry_run: bool = False, timeout: float = 90.0) -> dict:
    model = None if dry_run else get_model()
    rows = []
    for item in candidate_cases():
        evidence = _source_detail(item)
        if evidence is None:
            continue
        record = {
            **item, **evidence,
            "model": model,
            "proposal_type": "UNVERIFIED_MODEL_SEMANTIC_NOTE_NOT_OCR_GOLD",
            "review_status": "PENDING_INDEPENDENT_HUMAN_REVIEW",
            "independent_ground_truth": False,
            "candidate_meaning_vi": "",
            "candidate_ipa": "",
            "model_note": "",
        }
        if model is not None:
            try:
                def generate(prompt: str, maximum: int = 100) -> str:
                    r = requests.post(API + "/api/generate", json={
                        "model": model,
                        "prompt": "/no_think\n" + prompt,
                        "stream": False, "think": False,
                        "options": {"temperature": 0, "num_predict": maximum,
                                    "num_ctx": 2048},
                    }, timeout=timeout)
                    r.raise_for_status()
                    return str(r.json().get("response") or "").strip()

                word = item["word"]
                raw_meaning = generate(MEANING_PROMPT.format(
                    word=word, unit_title=evidence["unit_title"],
                    evidence_text=evidence["source_block_text"][:180],
                ), 75)
                raw_ipa = generate(IPA_PROMPT.format(word=word), 70)
                record["raw_model_meaning"] = raw_meaning[:250]
                record["raw_model_ipa"] = raw_ipa[:250]
                # Mechanical QUALITY FILTER ONLY; cannot certify correctness.
                meaning = raw_meaning.strip().strip(chr(34) + chr(39))
                if (not meaning or meaning.casefold() == word.casefold()
                        or meaning.upper() == "UNKNOWN"
                        or "<" in meaning or ">" in meaning
                        or len(meaning) > 120 or "\n" in meaning
                        or any(0x250 <= ord(ch) <= 0x2AF for ch in meaning)):
                    meaning = ""
                ipa = raw_ipa.strip()
                if (not ipa.startswith("/") or not ipa.endswith("/")
                        or len(ipa) > 95 or "\n" in ipa
                        or re.search(r"[A-Za-z]{4,}",ipa)):
                    ipa = ""
                record.update(candidate_meaning_vi=meaning,candidate_ipa=ipa)
                record["model_note"] = (
                    "Đề xuất máy chưa kiểm duyệt; cần kiểm tra nghĩa/IPA "
                    "độc lập; không coi là bản chép OCR hay Gold."
                )
                record["model_response_status"] = (
                    "DRAFT_ONLY_NEEDS_LINGUISTIC_REVIEW" if meaning or ipa else
                    "MODEL_ABSTAIN_OR_QC_REJECTED"
                )
            except (requests.RequestException, ValueError) as exc:
                record["model_response_status"] = "OLLAMA_UNAVAILABLE_OR_INVALID"
                record["model_note"] = type(exc).__name__
        else:
            record["model_response_status"] = (
                "DRY_RUN_NOT_INFERRED" if dry_run else "NO_TEXT_MODEL"
            )
        rows.append(record)
        print("OLLAMA_SHADOW", len(rows), item["grade"], repr(item["word"]),
              record["model_response_status"], flush=True)
        if limit and len(rows) >= limit:
            break
    summary = {
        "schema_version": 1,
        "status": "SHADOW_ONLY_NEVER_GOLD",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": model, "text_only_model_cannot_read_pdf_images": True,
        "source_grounded_candidates": len(rows),
        "model_proposals": sum(str(r.get("model_response_status") or "").startswith("DRAFT_ONLY")
                               for r in rows),
        "machine_drafts_fit_for_production": 0,
        "ipa_independently_verified": 0,
        "model_generated_meanings": sum(bool(r.get("candidate_meaning_vi")) for r in rows),
        "model_generated_ipa": sum(bool(r.get("candidate_ipa")) for r in rows),
        "all_require_independent_pdf_and_linguistic_review": True,
        "ocr_CER_WER_not_measurable_from_model_suggestions": True,
        "human_Gold_approval_created": 0,
        "production_pdf_canonical_dataset_rdf_fuseki_edited": False,
        "notes": (
            "English headwords and SourceBlock text are verified as existing "
            "OCR data from SHA-matched PDFs. Candidate Vietnamese meaning and "
            "IPA are language-model inventions, NOT printed-source evidence. "
            "Do not promote to KB/Gold or use to compute CER/WER without review."
        ),
        "rows": rows,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf8")
    with REVIEW.open("w", encoding="utf-8-sig", newline="") as f:
        fields = [
            "grade", "volume", "unit", "word", "source_sha256",
            "source_page", "source_block_id", "source_block_text",
            "candidate_meaning_vi", "candidate_ipa", "model_note",
            "review_status", "pdf_checked", "reviewer", "approved_meaning_vi",
            "approved_ipa", "review_note",
        ]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print("OLLAMA_SHADOW_REPORT", OUTPUT, "ROWS", len(rows), flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args()
    run(limit=max(0, args.limit), dry_run=args.dry_run,
        timeout=max(5.0, args.timeout))


if __name__ == "__main__":
    main()
