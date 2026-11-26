"""Measure the impact of the candidate vocabulary-quality rules.

Five rules are candidates; each is measured on the real corpus so the
choice of rules (and their order) is evidence-based and the cost is
visible:

  R1 toc_page      - the block sits on an index / table-of-contents page
                     (the same geometric signal the heading detector
                     already uses)
  R2 heading_block - the block was consumed by a heading event, so its
                     text is already represented as a structure node
  R3 option_label  - the text is an exercise option ("a.blue", "b. brown")
  R4 not_a_word    - the text carries an underscore (a fill-in-the-blank
                     letter) or a digit glued to letters ("19S5002")
  R5 non_ascii     - the text carries a non-ASCII letter

The script prints, for every published label, which rules fire, and
the remaining labels after each rule is applied.  A rule that removes
a genuine headword is visible as a survivor that looks wrong.
"""
from __future__ import annotations

import collections
import contextlib
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402
from src.structure.layout_index import index_page_numbers  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

RE_OPTION = re.compile(r"^\s*\(?[a-dA-D1-9][.)]\s*\S")
RE_UNDERSCORE = re.compile(r"_")
RE_DIGIT_GLUE = re.compile(r"[A-Za-z]\d|\d[A-Za-z]")


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    # label -> list of (rule that fires)
    fired: dict[str, list[str]] = collections.defaultdict(list)
    all_labels: list[str] = []
    for d in sorted(datasets_root.iterdir()):
        if not (d / "dataset.json").is_file():
            continue
        dj, blocks, _ = load_dataset(d)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        g = result["graph"]
        index_pages = index_page_numbers(blocks)
        heading_ids = {e.block_id for e in detect_headings(blocks) if e.block_id}

        for inst, cls in g.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            ls = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            label = ls[0] if ls else ""
            all_labels.append(label)
            src = [
                b
                for b in blocks
                if (b.get("normalized_text") or "").strip() == label
            ]
            rules = []
            if any(int(b.get("page_number") or 0) in index_pages for b in src):
                rules.append("R1_toc_page")
            if any(b.get("block_id") in heading_ids for b in src):
                rules.append("R2_heading_block")
            if RE_OPTION.match(label):
                rules.append("R3_option_label")
            if RE_UNDERSCORE.search(label) or RE_DIGIT_GLUE.search(label):
                rules.append("R4_not_a_word")
            if any(ord(c) > 127 for c in label):
                rules.append("R5_non_ascii")
            fired[label].extend(rules)

    print("=" * 92)
    print("CANDIDATE RULE IMPACT — published vocabulary labels")
    print("=" * 92)
    print(f"labels: {len(all_labels)}  distinct: {len(set(all_labels))}")
    print()
    c = collections.Counter()
    for rules in fired.values():
        for r in set(rules):
            c[r] += 1
    print("=== how many labels each rule fires on ===")
    for r, n in sorted(c.items()):
        print(f"  {r:20} {n:4}")
    print()

    # apply the rules cumulatively
    order = ["R1_toc_page", "R2_heading_block", "R3_option_label", "R4_not_a_word", "R5_non_ascii"]
    survivors = collections.Counter()
    for label in all_labels:
        rules = set(fired.get(label, []))
        if not rules & set(order):
            survivors[label] += 1
    print(f"=== survivors after ALL rules: {sum(survivors.values())} "
          f"({len(survivors)} distinct) ===")
    for label, n in survivors.most_common(40):
        print(f"  {n:3}  {label!r}")
    print()

    print("=== labels removed by each rule alone ===")
    for rule in order:
        removed = [
            lbl for lbl in all_labels if rule in fired.get(lbl, [])
        ]
        uniq = sorted(set(removed))
        print(f"  {rule}: {len(removed)} instances, {len(uniq)} distinct")
        for lbl in uniq[:16]:
            print(f"        {lbl!r}")
    print()

    print("=== removed only if rules are combined (rule overlap) ===")
    any_rule = [
        lbl for lbl in all_labels if fired.get(lbl)
    ]
    print(f"  removed by >=1 rule : {len(any_rule)}")
    print(f"  removed by no rule  : {len(all_labels) - len(any_rule)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
