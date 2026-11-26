#!/usr/bin/env python
"""M09.5 — chạy bộ đánh giá có nhãn của tầng QA.

Script này **không** cần Fuseki: nó dựng graph trong bộ nhớ từ canonical
Dataset (đúng như pipeline thật làm), rồi hỏi câu hỏi của bộ đánh giá
và so câu trả lời với nhãn.

Dùng:
    python tools/eval_qa.py                 # toàn bộ bộ
    python tools/eval_qa.py --kind direct   # chỉ một loại câu hỏi
    python tools/eval_qa.py --json out.json # xuất kết quả

Exit code: 0 khi mọi case đạt, 1 khi có case fail.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rdflib import Dataset, URIRef  # noqa: E402

from src.evaluation.qa_evaluation import (  # noqa: E402
    load_cases,
    run_evaluation,
)
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.question_answering.service import QAService  # noqa: E402

KB_PREFIX = "urn:alphamini:kb:"
CATALOGUE = "urn:alphamini:tonghop:global-success"


class OfflineFuseki:
    """Fuseki-shaped client trên rdflib Dataset trong bộ nhớ.

    ``query`` trả về đúng shape mà server trả về, nên tầng QA không
    phân biệt được — đó là điều kiện để phép đo là trung thực.
    """

    def __init__(self, dataset: Dataset) -> None:
        self.dataset = dataset

    def query(self, sparql: str) -> dict:
        result = self.dataset.query(sparql)
        bindings = []
        for row in result:
            binding = {}
            for var in result.vars:
                if var is None:
                    continue
                value = row[var]
                if value is None:
                    continue
                binding[str(var)] = {"value": str(value), "type": "literal"}
            bindings.append(binding)
        return {"results": {"bindings": bindings}}

    def ping(self) -> bool:
        return True


def build_dataset(datasets_root: Path) -> Dataset:
    """Dựng graph trong bộ nhớ từ các Dataset trên đĩa."""
    dataset = Dataset()
    dataset.graph(URIRef(CATALOGUE))
    for directory in sorted(datasets_root.iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        meta, blocks, _ = load_dataset(directory)
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer), contextlib.redirect_stdout(buffer):
            result = run_pipeline(
                blocks,
                pdf_filename=meta.get("source_filename"),
                total_pages=int(meta.get("total_pages") or 0) or None,
            )
        context = dataset.graph(URIRef(KB_PREFIX + meta["dataset_id"]))
        for triple in result["graph"]:
            context.add(triple)
    return dataset


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", default="", help="chỉ chạy một loại câu hỏi")
    parser.add_argument(
        "--golden-set",
        default="tests/data/m09_5_golden_set.json",
        help="đường dẫn bộ case có nhãn",
    )
    parser.add_argument("--json", default="", help="ghi kết quả ra file JSON")
    parser.add_argument(
        "--datasets-root", default="data/datasets", help="thư mục Dataset"
    )
    args = parser.parse_args()

    cases = load_cases(ROOT / args.golden_set)
    if args.kind:
        cases = [case for case in cases if case.kind == args.kind]
    if not cases:
        print("khong co case nao khop")
        return 1

    print(f"=== building the graph from {args.datasets_root} ===")
    dataset = build_dataset(ROOT / args.datasets_root)
    service = QAService(fuseki_client=OfflineFuseki(dataset))

    report = run_evaluation(
        cases,
        answer_for=lambda case: (
            lambda result: (result.answer_text, result.rows)
        )(service.ask(case.question)),
    )

    print()
    print(f"=== M09.5 evaluation: {report.passed}/{report.total} correct "
          f"({report.accuracy * 100:.1f}%) ===")
    for kind, scores in sorted(report.by_kind.items()):
        rate = scores["passed"] / scores["total"] * 100 if scores["total"] else 0.0
        print(f"  {kind:<16} {scores['passed']:>3}/{scores['total']:<3} ({rate:5.1f}%)")

    failures = [r for r in report.results if not r.correct]
    if failures:
        print()
        print(f"=== {len(failures)} failing case(s) ===")
        for failure in failures:
            print(f"  [{failure.case.kind}] {failure.case.id}: {failure.case.question}")
            if failure.missing:
                print(f"      missing:    {failure.missing}")
            if failure.unexpected:
                print(f"      unexpected: {failure.unexpected}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"wrote {args.json}")

    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
