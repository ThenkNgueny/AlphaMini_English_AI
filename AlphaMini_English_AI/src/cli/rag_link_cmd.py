"""CLI subcommand: rag-link — Phase 7.

Build RAG chunk <-> KB entity links.
Output: data/rag/<book_id>/rag_kb_links.jsonl

Usage:
    AL rag-link GS-3bb55f06f7ffa20fa17ccfa2990aed3f
    AL rag-link --all
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# UTF-8 stdout (Windows cp1258 issue)
try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

PROJECT_ROOT = Path(__file__).resolve().parents[2]
NLP_DIR = PROJECT_ROOT / "data" / "nlp"
RAG_DIR = PROJECT_ROOT / "data" / "rag"


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "book_id",
        nargs="?",
        default=None,
        help="Book ID. Mac dinh --all neu khong truyen.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Build links cho tat ca book co RAG index.",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from src.mapping.rag_linker import (
        load_kb_entities, load_rag_chunks, link_rag_to_kb, write_links,
    )

    if args.all or not args.book_id:
        book_ids = sorted(
            p.parent.name for p in RAG_DIR.glob("*/chunks.jsonl")
        ) if RAG_DIR.exists() else []
    else:
        book_ids = [args.book_id]

    if not book_ids:
        print("[!] Khong co RAG index nao. Chay 'rag build' truoc.", file=sys.stderr)
        return 1

    total_chunks = 0
    total_links = 0
    for bid in book_ids:
        chunks = load_rag_chunks(RAG_DIR, bid)
        ents = load_kb_entities(NLP_DIR, bid)
        if not chunks:
            print(f"[--] {bid}: khong co chunks (rag index chua build?)")
            continue
        if not ents:
            print(f"[--] {bid}: khong co entities (nlp chua chay?)")
            continue
        links = link_rag_to_kb(chunks, ents)
        out = RAG_DIR / bid / "rag_kb_links.jsonl"
        write_links(links, out)
        # Dem theo match_type
        by_type: dict[str, int] = {}
        for l in links:
            by_type[l.match_type] = by_type.get(l.match_type, 0) + 1
        print(
            f"[OK] {bid}: chunks={len(chunks)}, ents={len(ents)}, "
            f"links={len(links)} by_type={by_type}"
        )
        total_chunks += len(chunks)
        total_links += len(links)
    print(f"\nTotal: {total_links}/{total_chunks} chunks linked.")
    return 0 if total_links > 0 else 1


if __name__ == "__main__":
    raise SystemExit(run(_parse()))  # type: ignore[name-defined]
