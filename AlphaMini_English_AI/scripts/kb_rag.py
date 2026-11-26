"""Build and search RAG from existing physical KB JSON. NO PDF ingest/OCR.

Usage:
  python -m scripts.kb_rag --grade 6 --volume 2 --unit 11 --sync
  python -m scripts.kb_rag --grade 6 --volume 2 --unit 11 --query "recycle rubbish"
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json

from src.rag.kb_service import KBBackedRagService
from src.rag.e5_embedder import configured_embedder
from src.rag.embedding_config import active_embedder_name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG đọc Dataset JSON có sẵn của KB")
    parser.add_argument("--grade", type=int, required=True, help="Lớp 1–12")
    parser.add_argument("--volume", type=int, required=True, help="Tập 1 hoặc 2")
    parser.add_argument("--unit", type=int, default=None, help="Unit; bỏ trống để lấy các Unit")
    parser.add_argument("--sync", action="store_true", help="Đồng bộ index từ KB JSON")
    parser.add_argument("--query", default=None, help="Tìm trong index đã đồng bộ")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--embedder", choices=("hash", "e5"), default=active_embedder_name(),
                        help="e5: primary offline; hash: legacy rollback/test only")
    args = parser.parse_args(argv)
    if not args.sync and not args.query:
        parser.error("Cần --sync hoặc --query")
    try:
        service = KBBackedRagService(embedder=configured_embedder(args.embedder))
        if args.sync:
            index = service.sync_from_kb(args.grade, args.volume, unit=args.unit)
            print(json.dumps({
                "action": "kb_to_rag_sync",
                "dataset_id": index.dataset_id,
                "grade": index.grade,
                "volume": index.volume,
                "unit": index.unit,
                "chunks": index.chunks,
                "new_embeddings": index.embedded,
                "reused_embeddings": index.reused,
                "deleted_stale_vectors": index.stale_removed,
                "index_dir": str(index.index_dir),
                "retrieval": "sqlite_fts5_bm25_plus_cosine_rrf_k50",
                "embedding_backend": args.embedder,
            }, ensure_ascii=False, indent=2))
        if args.query:
            matches = service.search(
                args.query, grade=args.grade, volume=args.volume,
                unit=args.unit, top_k=args.top_k,
            )
            print(json.dumps({
                "action": "kb_backed_rag_query",
                "query": args.query,
                "results": [asdict(hit) for hit in matches],
            }, ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(2, "Lỗi KB→RAG: " + str(err) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
