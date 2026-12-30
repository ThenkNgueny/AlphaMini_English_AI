"""Silver-gold retrieval benchmark from explicitly checked KB textbook passages.

No synthetic facts, PDF/OCR calls or live Fuseki writes. For each query,
the expected PDF page AND an exact anchor phrase are fixed beforehand.
The test validates that anchor exists in the scoped physical KB chunks.
These 8 probes measure source-page retrieval, NOT human-approved answer
accuracy, IPA correctness or cross-lingual semantic generalization.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path

from src.rag.e5_embedder import configured_embedder
from src.rag.embedding_config import active_embedder_name
from src.rag.kb_service import KBBackedRagService
from src.rag.kb_adapter import KBDataReader


@dataclass(frozen=True)
class RetrievalProbe:
    grade: int
    volume: int
    unit: int
    question: str
    expected_pdf_page: int
    anchor_text: str


PROBES = [
    RetrievalProbe(3, 1, 1, "Hello I'm Ben and Mai", 10, "Hello"),
    RetrievalProbe(3, 1, 1, "How are you? Fine thank you", 12, "How are you?"),
    RetrievalProbe(3, 2, 11, "How old is your brother?", 8, "How old is your brother?"),
    RetrievalProbe(4, 1, 1, "Where are you from? Viet Nam Britain", 12, "Where are you from"),
    RetrievalProbe(6, 2, 11, "The three Rs stand for Reduce Reuse Recycle", 52, "The three Rs"),
    RetrievalProbe(6, 2, 11, "Finding creative ways to reuse old items", 56, "Finding creative ways"),
    RetrievalProbe(7, 1, 1, "benefits of hobbies", 10, "benefits of hobbies"),
    RetrievalProbe(7, 1, 1, "building dollhouses glue cardboard", 11, "building dollhouses"),
]


def run_benchmark(
    *,
    embedder_name: str | None = None,
    sync: bool = True,
    rag_root: Path | None = None,
) -> dict:
    embedder_name = embedder_name or active_embedder_name()
    reader = KBDataReader()
    service = KBBackedRagService(
        reader=reader, rag_root=rag_root,
        embedder=configured_embedder(embedder_name),
    )
    targets = sorted({(p.grade, p.volume, p.unit) for p in PROBES})
    for grade, volume, unit in targets:
        source, chunks = reader.chunks(grade, volume, unit=unit)
        for probe in (p for p in PROBES if (p.grade, p.volume, p.unit) == (grade, volume, unit)):
            matches = [
                chunk for chunk in chunks
                if chunk.page == probe.expected_pdf_page
                and probe.anchor_text.casefold() in chunk.text.casefold()
            ]
            if not matches:
                raise ValueError(
                    f"Silver reference absent from actual KB: {grade}/{volume}/"
                    f"{unit} page {probe.expected_pdf_page}: {probe.anchor_text}"
                )
    if sync:
        # Index each book once instead of duplicating embeddings per Unit.
        for grade, volume in sorted({(p.grade, p.volume) for p in PROBES}):
            service.sync_from_kb(grade, volume, unit=None)

    observations: list[dict] = []
    for probe in PROBES:
        hits = service.search(
            probe.question, grade=probe.grade,
            volume=probe.volume, unit=probe.unit, top_k=5,
        )
        pages = [hit.page for hit in hits]
        rank = next((i for i, hit in enumerate(hits, 1)
                     if hit.page == probe.expected_pdf_page
                     and probe.anchor_text.casefold() in hit.text.casefold()), None)
        scoped = all((hit.grade, hit.volume, hit.unit)
                     == (probe.grade, probe.volume, probe.unit) for hit in hits)
        observations.append({
            **asdict(probe),
            "rank_of_exact_source": rank,
            "top_5_pages": pages,
            "top_1_lexical": bool(hits and hits[0].lexical_match),
            "scope_valid": scoped,
        })

    size = len(observations)
    metrics = {
        "probes": size,
        "hit_at_1": round(sum(x["rank_of_exact_source"] == 1 for x in observations) / size, 3),
        "hit_at_3": round(sum(bool(x["rank_of_exact_source"] and x["rank_of_exact_source"] <= 3)
                              for x in observations) / size, 3),
        "hit_at_5": round(sum(x["rank_of_exact_source"] is not None for x in observations) / size, 3),
        "mrr_at_5": round(sum(1 / x["rank_of_exact_source"] if x["rank_of_exact_source"] else 0
                              for x in observations) / size, 3),
        "scope_violations": sum(not x["scope_valid"] for x in observations),
    }
    return {
        "source": "physical_kb_dataset",
        "gold_status": "silver_manual_anchor_based_not_human_approved",
        "retriever": "sqlite_fts5_bm25_plus_cosine_rrf_k50",
        "reranker": "query_token_coverage_ordered_bigrams_v1",
        "embedder": embedder_name,
        "metrics": metrics,
        "cases": observations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Đánh giá RAG trên nguồn KB thật")
    parser.add_argument("--embedder", default=active_embedder_name(), choices=("hash", "e5"))
    parser.add_argument("--no-sync", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("data/reports/kb_rag_eval_v1.json"))
    args = parser.parse_args()
    result = run_benchmark(embedder_name=args.embedder, sync=not args.no_sync)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",encoding="utf8")
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))
    for case in result["cases"]:
        print(f"Grade {case['grade']} Vol {case['volume']} Unit {case['unit']} "
              f"page {case['expected_pdf_page']} -> rank {case['rank_of_exact_source']}")
    print("SAVED", args.output)


if __name__ == "__main__":
    main()
