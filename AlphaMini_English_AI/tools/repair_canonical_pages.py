"""Repair a canonical whose page records contradict the block array.

What this tool fixes
--------------------
An incremental re-ingest can leave a canonical in a self-contradicting
state: a page record still says ``status="FAILED"`` with an empty
``block_ids`` while the top-level block array already holds the real
content of that page.  The contradiction is created in
:mod:`src.ingestion.storage` (the merge) and used to be discovered much
later — as a *failed ingest of a different file* that happened to share
the source, because the state machine read ``status`` and the dataset
writer read the block count.

The repair is driven by the physical truth:

* a page that owns at least one block cannot be FAILED → it is
  recovered to ``SUCCESS``;
* ``block_ids`` is rewritten from the block array;
* the page's embedded ``blocks`` list is rebuilt from the array, so the
  record and the array agree;
* the *summary* (``book.block_count`` and ``validation_report``) is
  recomputed from the merged content, so the counters and the verdict
  describe the canonical that is on disk and not the run that happened
  to write it first.

The tool is generic: it never looks at a page number, a file name or
a document.  It repairs whatever contradicts itself.

Usage
-----
    python tools/repair_canonical_pages.py            # dry run (report)
    python tools/repair_canonical_pages.py --apply     # write the repair
    python tools/repair_canonical_pages.py --apply --root data/canonical

A backup of the original file is kept next to it (``<name>.bak``) so
the repair is reversible.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ingestion.storage import (  # noqa: E402
    _json_bytes,
    _reconcile_page_records,
    _recompute_merged_summary,
)


def _blocks_by_page(payload: dict) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for block in payload.get("blocks", []) or []:
        pn = block.get("page_number")
        if isinstance(pn, int):
            out.setdefault(pn, []).append(block)
    return out


def repair_payload(payload: dict) -> tuple[dict, list[str]]:
    """Return ``(repaired_payload, notes)`` for one canonical payload."""
    notes: list[str] = []
    owned = _blocks_by_page(payload)
    block_ids_by_page = {pn: [b["block_id"] for b in blocks] for pn, blocks in owned.items()}

    pages = _reconcile_page_records(payload.get("pages", []), block_ids_by_page)

    # Rebuild the embedded block list of every page from the array so
    # the page record and the block array carry the same content.
    repaired_pages = []
    for page in pages:
        pn = page.get("page_number")
        record = dict(page)
        blocks = owned.get(pn, [])
        if blocks:
            if len(record.get("blocks") or []) != len(blocks):
                notes.append(
                    f"page {pn}: embedded blocks {len(record.get('blocks') or [])}"
                    f" -> {len(blocks)}"
                )
            record["blocks"] = blocks
            record["block_count"] = len(blocks)
        else:
            if record.get("blocks"):
                notes.append(
                    f"page {pn}: dropped {len(record['blocks'])} embedded block(s) "
                    f"with no counterpart in the block array"
                )
            record["blocks"] = []
            record["block_count"] = 0
        repaired_pages.append(record)

    repaired = dict(payload)
    repaired["pages"] = repaired_pages

    # The recovery is reported only when this run actually performs it.
    # A page that was already recovered in an earlier run carries the
    # marker in its warnings; reporting it again would make the tool
    # look like it still has work to do on every invocation.
    for before, after in zip(payload.get("pages", []), repaired_pages):
        if before.get("status") == "FAILED" and after.get("status") == "SUCCESS":
            notes.append(
                f"page {after.get('page_number')}: recovered FAILED -> SUCCESS "
                f"(blocks present)"
            )

    # The *summary* is recomputed too.  ``book.block_count`` and
    # ``validation_report`` are copied verbatim from the run that wrote
    # the canonical first, so after an incremental re-ingest they
    # describe a run that no longer exists: the counters are stale and
    # the verdict still says ``COMPLETE`` while the merged content
    # holds a FAILED page.  A canonical that contradicts itself must be
    # repaired as a whole, not only in its page records.
    #
    # ``_recompute_merged_summary`` is the *same* rule the store uses
    # (:func:`src.ingestion.storage.CanonicalStore.save`), so the repair
    # cannot drift from the write path.
    before_report = dict(payload.get("validation_report") or {})
    before_book_count = (payload.get("book") or {}).get("block_count")
    _recompute_merged_summary(repaired, repaired)
    after_report = repaired.get("validation_report") or {}
    after_book_count = (repaired.get("book") or {}).get("block_count")

    for key in ("status", "page_count", "block_count", "failed_pages", "reusable"):
        if before_report.get(key) != after_report.get(key):
            notes.append(
                f"validation_report.{key}: {before_report.get(key)!r} "
                f"-> {after_report.get(key)!r}"
            )
    if before_book_count != after_book_count:
        notes.append(
            f"book.block_count: {before_book_count!r} -> {after_book_count!r}"
        )
    return repaired, notes


def repair_file(path: Path, apply: bool) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    repaired, notes = repair_payload(payload)
    if not notes:
        return []
    if apply:
        backup = path.with_suffix(path.suffix + ".bak")
        backup.write_bytes(path.read_bytes())
        # The canonical is written by ``CanonicalStore._atomic_write`` with
        # ``_json_bytes`` — the *same* serializer.  Writing it differently
        # (pretty-printed, no trailing newline) would make the repaired
        # file differ byte-wise from what the store produces, and the
        # next ingest would rewrite it anyway.
        path.write_bytes(_json_bytes(repaired))
        notes.append(f"backup written to {backup.name}")
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default="data/canonical",
        help="canonical root directory (default: data/canonical)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the repair (default: report only)",
    )
    args = parser.parse_args(argv)

    root = Path(args.root)
    if not root.is_dir():
        print(f"canonical root not found: {root}")
        return 1

    total_notes = 0
    for canonical in sorted(root.glob("*/canonical.json")):
        notes = repair_file(canonical, args.apply)
        if notes:
            total_notes += len(notes)
            print(f"{canonical}")
            for note in notes:
                print(f"  - {note}")
    if not total_notes:
        print("nothing to repair — every canonical is self-consistent")
    else:
        mode = "REPAIRED" if args.apply else "WOULD REPAIR"
        print(f"{mode}: {total_notes} change(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
