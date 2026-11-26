#!/usr/bin/env python
"""PHASE 31 — đo graph diff BEFORE/AFTER của M03.3 (multi-page provenance).

Cách đo (cùng MỘT process, chỉ khác hành vi đang đo):
  * AFTER  : code trên đĩa (dedup giữ union `page_numbers` ⇒ publish
             `ex:appearsOnPage` cho các trang còn lại).
  * BEFORE : vô hiệu hoá đúng phần M03.3 bằng cách bỏ `page_numbers`
             khỏi entity sau khi `link()` trả về.  Đây là **counterfactual
             tương đương** code cũ: code cũ không có `page_numbers` nên
             `triple_builder` không có gì để publish thêm.

Metric = **UNION** của 5 graph (triple trùng giữa các Dataset đếm 1 lần),
không phải SUM.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, URIRef  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping import linking as linking_mod  # noqa: E402

DATASETS = [
    "ds-0d20233d637d6d93",
    "ds-16c56ba97ee9c2a2",
    "ds-1d6dbee9a76bcd48",
    "ds-8181c9225c20091d",
    "ds-9d116addc2d7f578",
]

APPEARS_ON_PAGE = URIRef("https://alphamini.edu.vn/ontology#appearsOnPage")
LABEL_EN = URIRef("https://alphamini.edu.vn/ontology#labelEn")


def build_all() -> list[Graph]:
    graphs = []
    for ds_id in DATASETS:
        directory = ROOT / "data" / "datasets" / ds_id
        meta, blocks, _ = load_dataset(directory)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=meta.get("source_filename"),
                total_pages=int(meta.get("total_pages") or 0) or None,
            )
        graphs.append(result["graph"])
    return graphs


def union_stats(graphs: list[Graph]) -> dict:
    union = set()
    per_ds: dict[str, int] = {}
    for index, g in enumerate(graphs):
        per_ds[f"ds_{index}"] = len(g)
        for triple in g:
            union.add(triple)
    label_subjects = {s for s, p, o in union if p == LABEL_EN}
    appears = [t for t in union if t[1] == APPEARS_ON_PAGE]
    return {
        "triples_union": len(union),
        "labelEn_subject_union": len(label_subjects),
        "appearsOnPage_triples": len(appears),
        "appearsOnPage_subjects": len({s for s, _, _ in appears}),
        "triples_sum": sum(per_ds.values()),
        "per_dataset": per_ds,
    }


def main() -> int:
    # ---------- AFTER ----------
    after_graphs = build_all()
    after = union_stats(after_graphs)

    # ---------- BEFORE (counterfactual) ----------
    original_link = linking_mod.link

    def link_before(nodes, entities, *args, **kwargs):
        nodes_out, entities_out = original_link(nodes, entities, *args, **kwargs)
        stripped = [
            e.__class__(**{**e.__dict__, "page_numbers": ()}) for e in entities_out
        ]
        return nodes_out, stripped

    linking_mod.link = link_before
    # triple_builder imported `link` by name?  patch that reference too.
    import src.kb.pipeline as pipeline_mod

    for mod_name in ("src.kb.pipeline", "src.mapping.triple_builder"):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "link"):
            setattr(mod, "link", link_before)
    try:
        before_graphs = build_all()
    finally:
        linking_mod.link = original_link
        for mod_name in ("src.kb.pipeline", "src.mapping.triple_builder"):
            mod = sys.modules.get(mod_name)
            if mod is not None and hasattr(mod, "link"):
                setattr(mod, "link", original_link)
    before = union_stats(before_graphs)

    report = {"before": before, "after": after}
    report["delta"] = {
        "triples_union": after["triples_union"] - before["triples_union"],
        "labelEn_subject_union": after["labelEn_subject_union"]
        - before["labelEn_subject_union"],
        "appearsOnPage_triples": after["appearsOnPage_triples"]
        - before["appearsOnPage_triples"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
