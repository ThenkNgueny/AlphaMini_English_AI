"""Unified CLI entrypoint for the AlphaMini English AI workspace.

This package replaces the Phase 10 FastAPI server. Every domain (ingest, kb,
chat, rag, mapping, status) lives in its own ``*_cmd.py`` module so that the
ingestion CLI (``src.ingestion.cli``) stays a thin one-shot wrapper.

Usage::

    python -m src.cli.main ingest <pdf> [--pages 1,2,3] [--json report.json] [--html report.html]
    python -m src.cli.main kb query <sparql>
    python -m src.cli.main kb list-graphs
    python -m src.cli.main chat "G1 có bao nhiêu unit?"
    python -m src.cli.main rag <query>           # Phase 2+ stub
    python -m src.cli.main mapping <graph>       # Phase 2+ stub
    python -m src.cli.main status
    python -m src.cli.main serve --port 8765    # Local FastAPI mini-server (UI + ingest + chat NLP)
"""
from __future__ import annotations

import argparse
import sys

# Force UTF-8 on Windows so Vietnamese help text does not blow up the default
# cp1258 stdout codec when users run ``--help`` from cmd.exe / PowerShell.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # Python < 3.7 or already closed

from . import chat_cmd, ingest_cmd, kb_cmd, mapping_cmd, rag_cmd, rag_link_cmd, serve_cmd, status_cmd


def _add_ingest(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("ingest", help="Ingest PDF/text/image into canonical store")
    ingest_cmd.register(p)


def _add_kb(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("kb", help="Knowledge-base operations on Fuseki")
    sub_kb = p.add_subparsers(dest="kb_action", required=True)
    kb_cmd.register_query(sub_kb.add_parser("query", help="Run a SPARQL query"))
    kb_cmd.register_list_graphs(sub_kb.add_parser("list-graphs", help="List named graphs in Fuseki"))


def _add_chat(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("chat", help="Ask the rule-based chatbot (NL Vi)")
    chat_cmd.register(p)


def _add_rag(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("rag", help="[stub] Retrieval-augmented generation — Phase 2+")
    rag_cmd.register(p)


def _add_rag_link(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "rag-link",
        help="Build RAG chunk <-> KB entity links (writes data/rag/<book>/rag_kb_links.jsonl)",
    )
    rag_link_cmd.register(p)


def _add_mapping(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("mapping", help="[stub] Mapping operations — Phase 2+")
    mapping_cmd.register(p)


def _add_status(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("status", help="Inspect Fuseki + working/canonical dirs")
    status_cmd.register(p)


def _add_serve(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "serve",
        help="Run local FastAPI mini-server (UI + ingest + chat NLP)",
    )
    serve_cmd.register(p)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli.main",
        description="AlphaMini English AI — unified local CLI.",
    )
    parser.add_argument("--fuseki-url", default="http://localhost:3030",
                        help="Fuseki base URL (default: http://localhost:3030)")
    parser.add_argument("--fuseki-dataset", default="AlphaminiEnglishAi",
                        help="Fuseki dataset name (default: AlphaminiEnglishAi)")

    sub = parser.add_subparsers(dest="command", required=True)
    _add_ingest(sub)
    _add_kb(sub)
    _add_chat(sub)
    _add_rag(sub)
    _add_rag_link(sub)
    _add_mapping(sub)
    _add_status(sub)
    _add_serve(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    common = {
        "fuseki_url": getattr(args, "fuseki_url", None),
        "fuseki_dataset": getattr(args, "fuseki_dataset", None),
    }

    if args.command == "ingest":
        return ingest_cmd.run(args)
    if args.command == "kb":
        if args.kb_action == "query":
            return kb_cmd.run_query(args)
        if args.kb_action == "list-graphs":
            return kb_cmd.run_list_graphs(args)
    if args.command == "chat":
        return chat_cmd.run(args)
    if args.command == "rag":
        return rag_cmd.run(args)
    if args.command == "rag-link":
        return rag_link_cmd.run(args)
    if args.command == "mapping":
        return mapping_cmd.run(args)
    if args.command == "status":
        return status_cmd.run(args, **common)
    if args.command == "serve":
        return serve_cmd.run(args, **common)

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
