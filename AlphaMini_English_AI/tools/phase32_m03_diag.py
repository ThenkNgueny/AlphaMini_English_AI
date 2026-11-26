#!/usr/bin/env python
"""PHASE 32 — chẩn đoán M03.4: vì sao 96/101 block không giải quyết được?

Tally mã bằng chứng (evidence) của các ca KHÔNG resolve + mẫu thật,
để tìm quy tắc thiếu mà không đoán.
"""
from __future__ import annotations

import collections
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.mapping.coreference import (  # noqa: E402
    resolve_coreference_in_block,
    resolve_coreference_in_dialogue,
)


def main() -> int:
    out: list[str] = []
    block_codes: collections.Counter[str] = collections.Counter()
    dlg_codes: collections.Counter[str] = collections.Counter()
    samples: dict[str, list[str]] = collections.defaultdict(list)

    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        _meta, blocks, _ = load_dataset(directory)
        out.append(f"##### {directory.name}")

        turns_by_parent: dict[str, list[str]] = collections.defaultdict(list)
        for block in blocks:
            if str(block.get("content_type") or "") != "dialogue":
                continue
            parent = str(
                block.get("parent_block_id") or block.get("assembled_block_id") or ""
            )
            turns_by_parent[parent].append(str(block.get("text") or ""))

        for parent, turns in turns_by_parent.items():
            res = resolve_coreference_in_dialogue(list(turns))
            if res is None:
                continue
            key = f"dlg:{res.evidence}"
            dlg_codes[key] += 1
            if len(samples[key]) < 4:
                samples[key].append(
                    f"    turns={turns[:4]} | pronoun={res.pronoun} "
                    f"antecedent={res.antecedent!r}"
                )

        for block in blocks:
            if str(block.get("content_type") or "") == "dialogue":
                continue
            text = str(block.get("text") or "")
            if not text.strip():
                continue
            res = resolve_coreference_in_block(text)
            if res is None:
                continue
            key = f"blk:{res.evidence}"
            block_codes[key] += 1
            if len(samples[key]) < 4:
                samples[key].append(
                    f"    text={text[:90]!r} | pronoun={res.pronoun} "
                    f"antecedent={res.antecedent!r}"
                )

    out.append("=== BLOCK evidence tally ===")
    for code, n in block_codes.most_common():
        out.append(f"  {code:34s} {n}")
        out.extend(samples.get(code, []))
    out.append("=== DIALOGUE evidence tally ===")
    for code, n in dlg_codes.most_common():
        out.append(f"  {code:34s} {n}")
        out.extend(samples.get(code, []))

    target = ROOT / "Test" / "phase32" / "evidence" / "m03_diag.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"written {target}")
    print("BLOCK:", dict(block_codes.most_common()))
    print("DLG  :", dict(dlg_codes.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
