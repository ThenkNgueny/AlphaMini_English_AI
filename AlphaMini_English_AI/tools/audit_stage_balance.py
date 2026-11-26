"""Measure the per-stage balance of the KB pipeline on the real corpus.

Every stage reports input / output / skipped.  The interesting number is
the *balance*: ``input - extracted - skipped`` must be zero, otherwise a
content block vanished between two counters and the loss is invisible.

Read-only: builds the graphs in memory, publishes nothing.
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    targets = [
        p
        for p in sorted(datasets_root.iterdir())
        if (p / "dataset.json").is_file()
    ]
    total_bad = 0
    for d in targets:
        dj, blocks, _ = load_dataset(d)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            r = run_pipeline(
                blocks,
                pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        sc = r["stage_counts"]
        m = sc["mapping"]
        nlp, owl, link, prov = sc["nlp"], sc["owl"], sc["linking"], sc["provenance"]
        bal = m["input"] - m["extracted"] - m["skipped"]
        # The owl stage speaks two units: a *node* is a heading
        # occurrence, an *instance* is the resource in the graph.  The
        # balance is only meaningful in instances.
        owl_bal = owl.get("instance_balance")
        if owl_bal is None:
            owl_bal = (
                owl["input"] - owl["output"] - owl.get("dropped_orphans", 0)
            )
        prov_bal = prov["input"] - prov["output"] - prov["skipped"]
        print(f"=== {d.name}  blocks={len(blocks)}")
        print(
            f"    nlp       : in={nlp['input']} out={nlp['output']} "
            f"skipped={nlp['skipped']} headings={nlp['heading_events']}"
        )
        print(
            f"    owl       : in={owl['input']} out={owl['output']} "
            f"skipped={owl['skipped']} dropped_orphans={owl['dropped_orphans']} "
            f"instances={owl.get('instance_count')} "
            f"kept={owl.get('kept_instance_count')} "
            f"merged_occurrences={owl.get('merged_occurrences')} "
            f"balance={owl_bal}"
        )
        print(
            f"    mapping   : in={m['input']} extracted={m['extracted']} "
            f"out={m['output']} skipped={m['skipped']} dedup={m['deduplicated']} "
            f"unplaced={m['unplaced_entity_count']} balance={bal}"
        )
        print(
            f"    linking   : in={link['input']} out={link['output']} "
            f"skipped={link['skipped']}"
        )
        print(
            f"    provenance: in={prov['input']} out={prov['output']} "
            f"skipped={prov['skipped']} pages={prov['pages']} balance={prov_bal}"
        )
        print(f"    by_kind   : {m['by_kind']}")
        print(f"    skip_reasons: {m['skip_reasons']}")
        print(f"    parent_status: {owl.get('parent_status')}")
        print()
        for name, val in (
            ("mapping balance", bal),
            ("owl balance", owl_bal),
            ("provenance balance", prov_bal),
        ):
            if val != 0:
                print(f"    !! {name} != 0")
                total_bad += 1
    print(f"datasets={len(targets)} unbalanced_stages={total_bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
