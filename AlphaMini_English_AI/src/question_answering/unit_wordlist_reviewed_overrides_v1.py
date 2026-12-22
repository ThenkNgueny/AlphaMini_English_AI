"""Strict, human-approved Wordlist corrections for the Fuseki publisher.

Never accept machine suggestions as reviewed. Source identifiers and a
human reviewer, review time and evidence are mandatory. Full provenance
matching is enforced by the publisher, which refuses orphan edits.
"""
from __future__ import annotations
import csv
from datetime import datetime, timezone
from pathlib import Path
from .unit_vocab_display_v1 import valid_ipa

ROOT = Path(__file__).resolve().parents[2]
APPROVED = ROOT / "data/reviewed/wordlist_human_approved_v1.csv"
FIELDS = (
    "grade","volume","unit","word","source_sha256","source_page",
    "source_block","meaning_vi","ipa","reviewer","reviewed_at_utc",
    "evidence_type","evidence_ref","approval",
)
EVIDENCE = {"pdf_visual_checked","licensed_pronunciation_dictionary",
            "qualified_teacher_review"}


def row_identity(row: dict) -> tuple:
    return (
        str(row["source_sha256"]).lower(),
        int(row["grade"]),int(row["volume"]),int(row["unit"]),
        int(row["source_page"]),str(row["source_block"]),
        " ".join(str(row["word"]).casefold().split()),
    )


def read_approved(path: Path = APPROVED) -> dict:
    if not path.is_file():
        return {}
    reviewed={}
    with path.open(encoding="utf-8-sig",newline="") as handle:
        reader=csv.DictReader(handle)
        if not set(FIELDS).issubset(reader.fieldnames or []):
            raise ValueError("Reviewed corrections file does not have all required columns")
        for line_number,row in enumerate(reader,start=2):
            if not any(str(x or "").strip() for x in row.values()):
                continue
            if str(row.get("approval") or "").strip().upper() != "APPROVED":
                raise ValueError(f"Approval missing at CSV line {line_number}")
            if (not str(row.get("reviewer") or "").strip()
                    or not str(row.get("evidence_ref") or "").strip()
                    or row.get("evidence_type") not in EVIDENCE):
                raise ValueError(f"Missing human reviewer and actual source evidence at line {line_number}")
            try:
                timestamp=datetime.fromisoformat(row["reviewed_at_utc"].replace("Z","+00:00"))
                if timestamp.tzinfo is None or timestamp > datetime.now(timezone.utc):
                    raise ValueError("missing/invalid review time")
                key=row_identity(row)
            except (TypeError,KeyError,ValueError) as exc:
                raise ValueError(f"Invalid provenance at line {line_number}") from exc
            if len(key[0])!=64 or not all(c in "0123456789abcdef" for c in key[0]):
                raise ValueError(f"Invalid PDF SHA at line {line_number}")
            meaning=str(row.get("meaning_vi") or "").strip()
            raw_ipa=str(row.get("ipa") or "").strip()
            if not meaning and not raw_ipa:
                raise ValueError(f"No correction fields at line {line_number}")
            if raw_ipa and valid_ipa(raw_ipa)!=raw_ipa:
                raise ValueError(f"Malformed IPA at line {line_number}")
            if key in reviewed:
                raise ValueError(f"Duplicate reviewed source identity at line {line_number}")
            reviewed[key]={
                "meaning_vi":meaning or None,
                "ipa":raw_ipa or None,
                "reviewer":row["reviewer"].strip(),
                "reviewed_at_utc":row["reviewed_at_utc"].strip(),
                "evidence_type":row["evidence_type"].strip(),
                "evidence_ref":row["evidence_ref"].strip(),
            }
    return reviewed
