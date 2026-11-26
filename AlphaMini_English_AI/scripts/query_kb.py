"""CLI cho KB query — natural-language → SPARQL → text answer.

Phase 7.1 (2026-09-13). Dùng cùng engine với ``GET /api/query`` web endpoint.
KHÔNG LLM/RAG — pure keyword/template matching.

Usage:
    python -m scripts.query_kb "list grades"
    python -m scripts.query_kb "vocabulary grade 3"
    python -m scripts.query_kb "unit 5 grade 3"
    python -m scripts.query_kb "topic My family"
    python -m scripts.query_kb --interactive   # REPL mode

Patterns hỗ trợ:
    list grades | danh sách lớp
    book grade N | sách lớp N
    list units grade N | danh sách unit lớp N
    unit N grade M | bài N lớp M
    vocabulary grade N | từ vựng lớp N
    topic X | chủ đề X
    raw sparql: SELECT ...   (escape hatch)
"""
from __future__ import annotations

import argparse
import sys

from src.kb.fuseki_client import FusekiClient
from src.kb.query_engine import format_result_table, parse_and_query


def main() -> None:
    p = argparse.ArgumentParser(description="CLI KB query — natural language → SPARQL → text")
    p.add_argument("question", nargs="*", help="Câu hỏi (nếu không có → interactive mode)")
    p.add_argument("--interactive", "-i", action="store_true", help="REPL mode")
    p.add_argument("--dataset", default="AlphaminiEnglishAi", help="Fuseki dataset (default: AlphaminiEnglishAi)")
    args = p.parse_args()

    fc = FusekiClient(dataset=args.dataset)

    if args.interactive or not args.question:
        _repl(fc)
        return

    question = " ".join(args.question)
    result = parse_and_query(question, fc)
    print(format_result_table(result))


def _repl(fc: FusekiClient) -> None:
    """Interactive REPL — gõ câu hỏi, nhận text answer."""
    print("AlphaMini KB Query REPL")
    print("Gõ 'help' để xem patterns, 'quit' để thoát.")
    print()

    while True:
        try:
            q = input("KB> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            return
        if not q:
            continue
        if q.lower() in ("quit", "exit", "q"):
            return
        if q.lower() in ("help", "?"):
            print(
                "Patterns:\n"
                '  list grades | danh sách lớp\n'
                '  book grade N | sách lớp N\n'
                '  list units grade N | danh sách unit lớp N\n'
                '  unit N grade M | bài N lớp M\n'
                '  vocabulary grade N | từ vựng lớp N\n'
                '  topic X | chủ đề X\n'
                '  raw sparql: SELECT ...   (escape hatch)\n'
            )
            continue

        result = parse_and_query(q, fc)
        print(format_result_table(result))
        print()


if __name__ == "__main__":
    main()
