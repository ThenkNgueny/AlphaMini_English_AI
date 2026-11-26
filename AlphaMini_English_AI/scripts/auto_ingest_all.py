"""Auto-ingest loop — nạp tất cả PDF trong TaiLieu/ chưa có named graph.

Phase 7.4 (2026-09-13). Idempotent: skip PDFs đã ingest (kiểm tra qua
named graph ``urn:alphamini:source:<book_id>``).

Usage:
    python -m scripts.auto_ingest_all           # full loop
    python -m scripts.auto_ingest_all --dry-run  # chỉ list, không chạy
    python -m scripts.auto_ingest_all --force   # ingest lại cả PDFs đã có

Convention: book_id derive từ filename:
    Tieng-anh-3-Global-Success-Tap-1.pdf → gs-g3-b1
    Tieng-anh-5-Global-Success-Tap-2.pdf → gs-g5-b2
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from src.kb.fuseki_client import FusekiClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TAILIEU_DIR = PROJECT_ROOT / "TaiLieu"


def filename_to_book_id(filename: str) -> str | None:
    """Map filename PDF → book_id (vd ``Tieng-anh-3-Global-Success-Tap-1.pdf`` → ``gs-g3-b1``).

    Returns None nếu không match pattern (vd TongHop md, test fixture).
    """
    name = filename.lower()
    if not name.endswith(".pdf"):
        return None
    # Tieng-anh-{N}-Global-Success-Tap-{M}.pdf
    m = re.search(r"tieng[-_\s]?anh[-_\s]?(\d)[-_\s]?global[-_\s]?success[-_\s]?tap[-_\s]?(\d)", name)
    if m:
        grade = int(m.group(1))
        book = int(m.group(2))
        return f"gs-g{grade}-b{book}"
    # Tieng-Anh-{N}-Global-Success-fix.pdf (đã fix, 1 book)
    m = re.search(r"tieng[-_\s]?anh[-_\s]?(\d)[-_\s]?global[-_\s]?success[-_\s]?fix", name)
    if m:
        grade = int(m.group(1))
        return f"gs-g{grade}-b1"
    return None


def is_already_ingested(fc: FusekiClient, book_id: str) -> bool:
    """Check named graph ``urn:alphamini:source:<book_id>`` đã có trong Fuseki chưa."""
    graph_uri = f"urn:alphamini:source:{book_id}"
    q = f"ASK {{ GRAPH <{graph_uri}> {{ ?s ?p ?o }} }}"
    try:
        return fc.query(q).get("boolean", False)
    except Exception:
        return False


def run_ingest(pdf_path: Path, book_id: str, dry_run: bool) -> tuple[int, str]:
    """Chạy ``scripts.ingest_book.py`` cho 1 PDF. Trả (returncode, log_summary)."""
    if dry_run:
        return 0, f"[DRY-RUN] would ingest {pdf_path.name} as {book_id}"

    cmd = [
        sys.executable, "-m", "scripts.ingest_book",
        "--pdf", str(pdf_path),
        "--book-id", book_id,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        # Lấy dòng INGEST_RESULT
        log_lines = [
            l for l in result.stdout.splitlines() if "INGEST_RESULT" in l
            or "triples_uploaded" in l
            or "entities_created" in l
            or "cross_links" in l
        ]
        return result.returncode, "\n".join(log_lines[:6]) or f"(no INGEST_RESULT, rc={result.returncode})"
    except subprocess.TimeoutExpired:
        return -1, "TIMEOUT (>30 min)"
    except Exception as e:
        return -1, f"ERROR: {e}"


def main() -> None:
    p = argparse.ArgumentParser(description="Auto-ingest loop cho TaiLieu/")
    p.add_argument("--dry-run", action="store_true", help="Chỉ list, không ingest")
    p.add_argument("--force", action="store_true", help="Ingest lại cả PDFs đã có named graph")
    p.add_argument("--tailieu-dir", default=str(TAILIEU_DIR), help="Thư mục PDF (default: TaiLieu/)")
    args = p.parse_args()

    tailieu = Path(args.tailieu_dir)
    if not tailieu.is_dir():
        print(f"❌ Không tìm thấy thư mục: {tailieu}")
        sys.exit(1)

    pdfs = sorted(tailieu.glob("*.pdf"))
    if not pdfs:
        print(f"❌ Không có PDF nào trong {tailieu}")
        sys.exit(1)

    print(f"📂 Tìm thấy {len(pdfs)} PDF trong {tailieu}")
    print(f"{'='*60}")

    fc = FusekiClient(dataset="AlphaminiEnglishAi")
    todo: list[tuple[Path, str]] = []  # (pdf, book_id) cần ingest
    skipped: list[tuple[Path, str]] = []  # đã ingest rồi

    for pdf in pdfs:
        book_id = filename_to_book_id(pdf.name)
        if not book_id:
            print(f"⏭  SKIP (no pattern): {pdf.name}")
            continue

        if not args.force and is_already_ingested(fc, book_id):
            skipped.append((pdf, book_id))
            print(f"⏭  SKIP (đã ingest): {pdf.name} → {book_id}")
            continue

        todo.append((pdf, book_id))
        print(f"📋 QUEUE: {pdf.name} → {book_id}")

    print(f"{'='*60}")
    print(f"Tổng: {len(todo)} cần ingest, {len(skipped)} đã có sẵn")

    if not todo:
        print("✅ Không có gì để làm.")
        return

    if args.dry_run:
        print("(DRY-RUN — không chạy)")
        return

    # Run tuần tự
    results: list[tuple[str, int, str]] = []
    for i, (pdf, book_id) in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] 🚀 Ingesting: {pdf.name} ({book_id})")
        rc, log = run_ingest(pdf, book_id, dry_run=False)
        print(log)
        results.append((book_id, rc, log))

    # Summary
    print(f"\n{'='*60}")
    print(f"📊 Tổng kết:")
    ok = sum(1 for _, rc, _ in results if rc == 0)
    fail = len(results) - ok
    print(f"  ✅ OK: {ok}")
    print(f"  ❌ FAIL: {fail}")
    if fail:
        for book_id, rc, log in results:
            if rc != 0:
                print(f"    - {book_id}: rc={rc}")


if __name__ == "__main__":
    main()
