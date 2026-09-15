"""``python -m src.cli.main chat "<question>"`` — rule-based NL Vi chatbot over Fuseki."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.kb.fuseki_client import FusekiClient
from src.kb.query_engine import parse_and_query
from src.kb.response_builder import build_response, examples, suggest_next_questions


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("question", help="Câu hỏi tiếng Việt (regex rule-based)")
    parser.add_argument(
        "--show-sparql", action="store_true",
        help="In SPARQL đã chạy + rows sau câu trả lời NL",
    )
    parser.add_argument(
        "--html", dest="html_out", type=Path, default=None,
        help="Ghi báo cáo HTML tĩnh (data embed inline, không fetch)",
    )
    parser.add_argument(
        "--json", dest="json_out", type=Path, default=None,
        help="Ghi raw QueryResult ra file JSON",
    )


def _render_html(question: str, reply: str, pattern: str, rows: list[dict],
                 suggestions: list[str]) -> str:
    data = {
        "question": question,
        "reply": reply,
        "pattern": pattern,
        "rows": rows,
        "suggestions": suggestions,
    }
    blob = json.dumps(data, ensure_ascii=False, indent=2)
    rows_html = "".join(
        "<tr>" + "".join(f"<td><code>{r.get(k,'')}</code></td>" for k in rows[0]) + "</tr>"
        for r in rows
    ) if rows else "<tr><td><i>(không có rows)</i></td></tr>"
    suggest_html = "".join(f"<li><code>{s}</code></li>" for s in suggestions)
    return f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<title>Chat — {question[:60]}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:24px;color:#1f2933;max-width:920px}}
h1{{margin:0 0 16px}}
.chat{{background:#f4f6f8;padding:16px;border-radius:8px;margin-bottom:16px}}
.q{{color:#1e3a8a;font-weight:600}}
.a{{margin-top:8px;white-space:pre-wrap}}
.meta{{font-size:13px;color:#4b5563;margin-top:8px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:4px;font-size:12px;background:#dbeafe;color:#1e40af}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
th,td{{text-align:left;padding:6px 10px;border-bottom:1px solid #e5e7eb;font-size:13px}}
th{{background:#f9fafb;font-weight:600}}
code{{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:12px}}
</style>
</head>
<body>
<h1>Chat report</h1>
<div class="chat">
  <div class="q">Câu hỏi: {question}</div>
  <div class="a">{reply}</div>
  <div class="meta"><span class="badge">pattern={pattern}</span> · {len(rows)} rows</div>
</div>
<h2>Gợi ý câu hỏi tiếp theo</h2>
<ul>{suggest_html or '<li><i>(không có)</i></li>'}</ul>
<h2>Rows</h2>
<table><tbody>{rows_html}</tbody></table>
<script type="application/json" id="chat-data">{blob}</script>
</body>
</html>
"""


def run(args: argparse.Namespace) -> int:
    fc = FusekiClient(endpoint=args.fuseki_url, dataset=args.fuseki_dataset)
    if not fc.ping():
        print(f"Fuseki chưa sẵn sàng tại {fc.base}", file=sys.stderr)
        return 3
    try:
        result = parse_and_query(args.question, fc=fc)
        reply = build_response(result)
        suggestions = suggest_next_questions(result)
    except Exception as exc:
        print(f"CHAT FAILED: {exc}", file=sys.stderr)
        return 4

    print(reply)
    if args.show_sparql:
        print()
        print(f"[pattern={result.pattern}]")
        if result.query:
            print("--- SPARQL ---")
            print(result.query)
        if result.rows:
            print("--- rows ---")
            print(json.dumps(result.rows, ensure_ascii=False, indent=2))

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        print(f"json_report={args.json_out}")
    if args.html_out is not None:
        args.html_out.parent.mkdir(parents=True, exist_ok=True)
        args.html_out.write_text(
            _render_html(args.question, reply, result.pattern, result.rows, suggestions),
            encoding="utf-8",
        )
        print(f"html_report={args.html_out}")
    return 0


def list_examples() -> list[str]:
    """Helper for help text."""
    return examples()
