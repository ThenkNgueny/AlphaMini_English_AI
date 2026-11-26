"""Probe the three generations of Dataset 2 data (read-only).

Dataset 2 stores its records in three places that disagree:

* ``data/datasets/ds-16c56ba97ee9c2a2/dataset.json`` — legacy v1.0 records
  (four keys, no ``content_type``), 12 scattered pages, 123 records;
* ``data/canonical/s-16c56.../canonical.json`` — v2.0 records with full
  provenance, 4 pages (10, 11, 60, 61), 89 records;
* ``data/working/<run>/blocks.json`` — v2.0 records of *interrupted* runs,
  several of which hold pages that never reached the canonical store.

This probe compares them record by record so the merge decision is made on
evidence rather than on the file dates.  Never writes, never uploads.

Usage:
    .venv/Scripts/python.exe tools/probe_ds2_generations.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DS_DIR = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2"
CAN_DIR = ROOT / "data" / "canonical" / "s-16c56ba97ee9c2a2602a50f793865a0e"
WORK_DIR = ROOT / "data" / "working"

#: characters that only survive when UTF-8 was decoded as a legacy codepage
MOJIBAKE = set("\ufffd\u00c3\u00c2\u00e2\u00b0\u00b9\u0093\u0094\u0080")
#: Vietnamese diacritics that a correct OCR pass keeps
DIACRITICS = set("ăâđêôơưĂÂĐÊÔƠƯáàảãạảắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ")


def mojibake_hits(text: str) -> int:
    return sum(1 for ch in text if ch in MOJIBAKE)


def diacritic_hits(text: str) -> int:
    return sum(1 for ch in text if ch in DIACRITICS)


def text_of(rec: dict) -> str:
    return str(rec.get("normalized_text") or rec.get("text") or rec.get("raw_text") or "")


def legacy_records() -> dict[str, dict]:
    payload = json.loads((DS_DIR / "dataset.json").read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for page in payload.get("pages") or []:
        for b in page.get("blocks") or []:
            out[str(b.get("block_id"))] = b
    return out


def canonical_records() -> dict[str, dict]:
    payload = json.loads((CAN_DIR / "canonical.json").read_text(encoding="utf-8"))
    return {str(b.get("block_id")): b for b in (payload.get("blocks") or [])}


def working_records() -> dict[str, dict]:
    """All records of every working run, with the run that produced them."""
    out: dict[str, dict] = {}
    for run in sorted(WORK_DIR.iterdir()):
        if not run.is_dir():
            continue
        state_path = run / "run_state.json"
        blocks_path = run / "blocks.json"
        if not (state_path.is_file() and blocks_path.is_file()):
            continue
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not str(state.get("source_sha256", "")).startswith("16c56ba97ee9c2"):
            continue
        raw = json.loads(blocks_path.read_text(encoding="utf-8"))
        records = raw if isinstance(raw, list) else (raw.get("blocks") or [])
        for rec in records:
            bid = str(rec.get("block_id"))
            rec = dict(rec)
            rec["_run"] = run.name
            rec["_run_status"] = state.get("status")
            out[bid] = rec
    return out


legacy = legacy_records()
canon = canonical_records()
work = working_records()

print(f"legacy dataset.json records : {len(legacy)}")
print(f"canonical.json records      : {len(canon)}")
print(f"working-run records (ds-2)  : {len(work)}")
print()

print("=== record overlap ===")
print(f"  legacy ∩ canonical        : {len(set(legacy) & set(canon))}")
print(f"  legacy ∩ working          : {len(set(legacy) & set(work))}")
print(f"  canonical ∩ working       : {len(set(canon) & set(work))}")
print(f"  only in legacy            : {len(set(legacy) - set(canon) - set(work))}")
print(f"  only in canonical         : {len(set(canon) - set(legacy) - set(work))}")
print(f"  only in working           : {len(set(work) - set(legacy) - set(canon))}")
print()

print("=== text quality per generation ===")


def quality(name: str, recs: dict[str, dict]) -> None:
    texts = [text_of(r) for r in recs.values()]
    empty = sum(1 for t in texts if not t.strip())
    print(f"  {name:<24} n={len(texts):>4}  mojibake_chars={sum(mojibake_hits(t) for t in texts):>4}  "
          f"diacritics={sum(diacritic_hits(t) for t in texts):>5}  empty={empty}")


quality("legacy dataset.json", legacy)
quality("canonical.json", canon)
quality("working runs", work)
print()

print("=== same block_id, different text? (legacy vs working) ===")
common = sorted(set(legacy) & set(work))
diff = 0
for bid in common:
    lt = text_of(legacy[bid]).strip()
    wt = text_of(work[bid]).strip()
    if lt != wt:
        diff += 1
        if diff <= 5:
            print(f"  {bid}")
            print(f"      legacy: {lt[:90]!r}")
            print(f"      work  : {wt[:90]!r}")
print(f"  differing text for {diff}/{len(common)} shared ids")
print()

print("=== working-run records NOT in canonical (unique OCR data) ===")
only_work = sorted(set(work) - set(canon))
by_run: dict[str, int] = {}
pages: dict[int, int] = {}
for bid in only_work:
    rec = work[bid]
    by_run[rec["_run"]] = by_run.get(rec["_run"], 0) + 1
    p = rec.get("page_number")
    pages[p] = pages.get(p, 0) + 1
for run, n in sorted(by_run.items(), key=lambda kv: -kv[1]):
    print(f"  run {run}  records={n}")
print(f"  pages covered: {sorted(p for p in pages if p is not None)}")
print(f"  total unique records: {len(only_work)}")
