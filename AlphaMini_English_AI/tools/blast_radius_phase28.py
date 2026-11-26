#!/usr/bin/env python
"""Blast radius of the PHASE 28 changes on every Dataset of the corpus.

The comparison runs the **real writer path**
(:func:`src.ingestion.dataset_writer._serialize_page_blocks`) on the
canonical blocks of every source and compares the content types it
produces with the ones the Dataset on disk carries (written by the
previous code).

Read-only: nothing is written, nothing is published.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_writer import _serialize_page_blocks  # noqa: E402


def _canonical_for(sha: str) -> Path | None:
    """The canonical directory of a source SHA.

    The canonical directory is named ``s-<sha16><hash>``, so the SHA
    prefix identifies it.
    """
    prefix = sha[:16]
    for directory in sorted((ROOT / "data" / "canonical").iterdir()):
        if directory.name.startswith(f"s-{prefix}"):
            return directory
    return None


def main() -> int:
    changed = collections.Counter()
    per_ds = collections.Counter()
    to_vocab: list[str] = []
    from_vocab: list[str] = []
    total = 0
    compared_ds = 0
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        payload = directory / "dataset.json"
        if not payload.is_file():
            continue
        doc = json.loads(payload.read_text(encoding="utf-8"))
        sha = str(doc.get("source_sha256") or "")
        canonical = _canonical_for(sha)
        if canonical is None:
            continue
        cdoc = json.loads((canonical / "canonical.json").read_text(encoding="utf-8"))
        filename = str(doc.get("source_filename") or "")
        canonical_pages = {
            int(page.get("page_number") or 0): list(page.get("blocks") or [])
            for page in cdoc.get("pages", [])
        }
        compared_ds += 1
        for page in doc.get("pages", []):
            page_no = int(page.get("page_number") or 0)
            blocks = canonical_pages.get(page_no)
            if not blocks:
                continue
            stored = {
                str(b.get("block_id") or ""): str(b.get("content_type") or "")
                for b in page.get("blocks", [])
            }
            produced = _serialize_page_blocks(
                page_no, blocks, source_filename=filename or None
            )
            for record in produced:
                bid = str(record.get("block_id") or "")
                old = stored.get(bid)
                if old is None:
                    continue
                new = str(record.get("content_type") or "")
                total += 1
                if old != new:
                    changed[(old, new)] += 1
                    per_ds[directory.name] += 1
                    text = (record.get("text") or "")[:36]
                    line = f"{directory.name} p{page_no} {old} -> {new} {text!r}"
                    if new == "vocabulary" and old != "vocabulary":
                        to_vocab.append(line)
                    elif old == "vocabulary" and new != "vocabulary":
                        from_vocab.append(line)
    print(f"datasets compared : {compared_ds}")
    print(f"records compared  : {total}")
    print(f"records changed   : {sum(changed.values())}")
    print()
    print("=== transitions (old -> new) ===")
    for (old, new), count in changed.most_common(40):
        print(f"  {old:>18} -> {new:<18} {count}")
    print()
    print(f"became vocabulary : {len(to_vocab)}")
    for line in to_vocab[:40]:
        print(f"    {line}")
    print()
    print(f"left vocabulary   : {len(from_vocab)}")
    for line in from_vocab[:40]:
        print(f"    {line}")
    print()
    print("=== per dataset ===")
    for name, count in per_ds.most_common():
        print(f"  {name}: {count}")
    print()
    print("=== left vocabulary, grouped by transition ===")
    grouped: dict[str, list[str]] = collections.defaultdict(list)
    for line in from_vocab:
        key = line.split(" ", 2)[2].split(" ", 1)[0]
        grouped[key].append(line)
    for key, lines in grouped.items():
        print(f"  {key}: {len(lines)}")
        for line in lines[:8]:
            print(f"    {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
