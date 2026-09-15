"""``python -m src.cli.main rag`` — RAG stub (Phase 2+, không implement trong Phase 1)."""
from __future__ import annotations

import argparse
import sys


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("query", nargs="?", default=None,
                        help="Câu truy vấn (Phase 2+: vector search + LLM).")
    parser.add_argument("--top-k", type=int, default=5)


def run(args: argparse.Namespace) -> int:
    print("RAG chưa được implement trong Phase 1 (cần Phase 2+ — embeddings + LLM).",
          file=sys.stderr)
    print("User constraint: KHÔNG dùng RAG/LLM/chatbot UI mặc định cho Phase 10.",
          file=sys.stderr)
    if args.query:
        print(f"Query đã nhận: {args.query!r} (top_k={args.top_k})", file=sys.stderr)
    return 5
