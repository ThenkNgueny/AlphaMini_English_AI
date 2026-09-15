"""``python -m src.cli.main ingest ...`` — wrap ``src.ingestion.service`` with HTML/JSON report output."""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from src.ingestion.service import IngestOptions, run_ingest


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", type=Path, help="PDF, TXT, MD, PNG/JPG/TIFF/BMP/WEBP input")
    parser.add_argument(
        "--canonical-root", type=Path, default=Path("data/canonical"),
        help="Canonical store root (default: data/canonical)",
    )
    parser.add_argument("--pages", help="Optional 1-based page list, e.g. 1,2,10")
    parser.add_argument("--force", action="store_true", help="Re-process even if cache matches")
    parser.add_argument("--render-scale", type=float, default=2.0)
    parser.add_argument(
        "--watermark", action="append", default=[],
        help="Exact watermark line approved for removal (repeatable)",
    )
    parser.add_argument("--det-model", default="PP-OCRv5_mobile_det")
    parser.add_argument("--rec-model", default="latin_PP-OCRv5_mobile_rec")
    parser.add_argument(
        "--model-cache", type=Path, default=None,
        help="PaddleX official_models directory; missing models fail instead of auto-downloading",
    )
    parser.add_argument(
        "--working-root", type=Path, default=None,
        help="Stop/resume checkpoint directory",
    )
    parser.add_argument(
        "--json", dest="json_out", type=Path, default=None,
        help="Write structured result to this JSON file",
    )
    parser.add_argument(
        "--html", dest="html_out", type=Path, default=None,
        help="Write self-contained HTML report (no fetch, data embedded inline)",
    )


def _parse_pages(value: str | None) -> list[int] | None:
    if not value:
        return None
    try:
        return [int(part.strip()) for part in value.split(",") if part.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--pages must look like 1,2,5") from exc


def _render_html(result, source: Path) -> str:
    """Render a static, self-contained HTML report. No fetch() — data is inline."""
    data = result.to_dict()
    json_blob = json.dumps(data, ensure_ascii=False, indent=2)
    progress_rows = "".join(
        f"<tr><td><code>{ev.get('event','')}</code></td>"
        f"<td><code>{json.dumps({k: v for k, v in ev.items() if k != 'event'}, ensure_ascii=False)}</code></td></tr>"
        for ev in data["progress_events"]
    )
    return f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<title>Ingest report — {source.name}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;color:#1f2933}}
h1{{margin:0 0 8px}}
.meta{{background:#f4f6f8;padding:12px 16px;border-radius:6px;margin-bottom:24px}}
.meta div{{margin:2px 0;font-size:14px}}
.badge{{display:inline-block;padding:2px 8px;border-radius:4px;font-size:12px;font-weight:600}}
.badge-success{{background:#d1fae5;color:#065f46}}
.badge-partial{{background:#fef3c7;color:#92400e}}
.badge-failed{{background:#fee2e2;color:#991b1b}}
.badge-cache{{background:#dbeafe;color:#1e40af}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
th,td{{text-align:left;padding:6px 10px;border-bottom:1px solid #e5e7eb;font-size:13px}}
th{{background:#f9fafb;font-weight:600}}
code{{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:12px}}
details{{margin-top:8px}}
summary{{cursor:pointer;font-weight:600;padding:4px 0}}
</style>
</head>
<body>
<h1>Ingest report — {source.name}</h1>
<div class="meta">
<div><span class="badge badge-{data['status'].lower()}">{data['status']}</span>
{' <span class="badge badge-cache">CACHE HIT</span>' if data['cache_hit'] else ''}</div>
<div><b>source_sha256:</b> <code>{data['source_sha256']}</code></div>
<div><b>pipeline_fingerprint:</b> <code>{data['fingerprint']}</code></div>
<div><b>selected_pages:</b> <code>{data['selected_pages']}</code></div>
<div><b>counts:</b> pages={data['page_count']} blocks={data['block_count']} images={data['image_count']}</div>
<div><b>canonical_path:</b> <code>{data['canonical_path'] or '(none)'}</code></div>
<div><b>review_items:</b> {len(data['review_items'])}</div>
</div>
<h2>Progress log ({len(data['progress_events'])} events)</h2>
<table>
<thead><tr><th>event</th><th>payload</th></tr></thead>
<tbody>{progress_rows or '<tr><td colspan="2"><i>no events</i></td></tr>'}</tbody>
</table>
<details>
<summary>Embedded data (JSON)</summary>
<pre><code>{json_blob}</code></pre>
</details>
<script type="application/json" id="ingest-data">{json_blob}</script>
</body>
</html>
"""


def run(args: argparse.Namespace) -> int:
    opts = IngestOptions(
        canonical_root=args.canonical_root,
        pages=_parse_pages(args.pages),
        force=args.force,
        det_model=args.det_model,
        rec_model=args.rec_model,
        model_cache=args.model_cache,
        render_scale=args.render_scale,
        watermarks=tuple(args.watermark),
    )

    progress_cb: Callable[[dict], None] | None = None
    if args.json_out is None and args.html_out is None:
        # Default to a small live printer so the user sees progress in the terminal.
        def _echo(event: dict) -> None:
            print(f"[progress] {event.get('event', '?')}: "
                  f"{json.dumps({k: v for k, v in event.items() if k != 'event'}, ensure_ascii=False)}",
                  file=sys.stderr)

        progress_cb = _echo

    result = run_ingest(args.source, opts, working_root=args.working_root, progress=progress_cb)

    mode = "CACHE HIT" if result.cache_hit else "PROCESSED"
    print(f"[{mode}] status={result.status}")
    print(f"source_sha256={result.source_sha256}")
    print(f"pipeline_fingerprint={result.fingerprint}")
    print(f"pages={result.selected_pages} "
          f"blocks={result.block_count} images={result.image_count}")
    if result.canonical_path is not None:
        print(f"canonical={result.canonical_path}")
    if result.review_items:
        print(f"review_items={len(result.review_items)}")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(result.to_json(), encoding="utf-8")
        print(f"json_report={args.json_out}")
    if args.html_out is not None:
        args.html_out.parent.mkdir(parents=True, exist_ok=True)
        args.html_out.write_text(_render_html(result, args.source), encoding="utf-8")
        print(f"html_report={args.html_out}")

    return 0 if result.status == "SUCCESS" else 2
