from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Force UTF-8 on Windows so Vietnamese help text does not blow up the default
# cp1258 stdout codec when users run ``--help`` from cmd.exe / PowerShell.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from .service import IngestOptions, run_ingest


def _parse_pages(value: str | None) -> list[int] | None:
    if not value:
        return None
    try:
        return [int(part.strip()) for part in value.split(",") if part.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--pages must look like 1,2,5") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest PDF/text/image -> cleaned canonical data. A verified canonical "
            "snapshot is reused before extraction/OCR when identity matches."
        )
    )
    parser.add_argument("source", type=Path, help="PDF, TXT, MD, PNG/JPG/TIFF/BMP/WEBP input")
    parser.add_argument(
        "--canonical-root",
        type=Path,
        default=Path("data/canonical"),
        help="Immutable canonical cache root (default: data/canonical)",
    )
    parser.add_argument("--pages", help="Optional 1-based page list for pilot runs, e.g. 1,2,10")
    parser.add_argument(
        "--force", action="store_true", help="Ignore reusable canonical cache and process again"
    )
    parser.add_argument("--render-scale", type=float, default=2.0)
    parser.add_argument(
        "--watermark",
        action="append",
        default=[],
        help="Exact repeated line explicitly approved for removal",
    )
    parser.add_argument("--det-model", default="PP-OCRv5_mobile_det")
    parser.add_argument("--rec-model", default="latin_PP-OCRv5_mobile_rec")
    parser.add_argument(
        "--model-cache",
        type=Path,
        default=None,
        help="PaddleX official_models directory; missing models fail instead of auto-downloading",
    )
    parser.add_argument(
        "--working-root",
        type=Path,
        default=None,
        help="Optional working-run directory for stop/resume checkpoints",
    )
    return parser


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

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

    result = run_ingest(args.source, opts, working_root=args.working_root)

    mode = "CACHE HIT" if result.cache_hit else "PROCESSED"
    print(f"[{mode}] status={result.status}")
    print(f"source_sha256={result.source_sha256}")
    print(f"pipeline_fingerprint={result.fingerprint}")
    print(
        f"pages={result.selected_pages} "
        f"blocks={result.block_count} images={result.image_count}"
    )
    if result.canonical_path is not None:
        print(f"canonical={result.canonical_path}")
    if result.review_items:
        print(f"review_items={len(result.review_items)}")
    return 0 if result.status == "SUCCESS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
