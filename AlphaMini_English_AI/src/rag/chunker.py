"""RAG text chunker (rule-based, deterministic) — Phase 6.

Chia van ban thanh cac chunks theo:
- sentence boundaries (., ?, !, \n)
- max_tokens (default 200 tokens, tinh theo whitespace split)
- overlap_tokens (default 40 tokens overlap giua chunks)

Layer: src/rag/chunker.py
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

_SENT_SPLIT = re.compile(r"(?<=[\.\?\!\n])\s+")
_TOKEN_SPLIT = re.compile(r"\s+")


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_SPLIT.split(text.strip()) if t]


def _detok(tokens: Iterable[str]) -> str:
    return " ".join(tokens)


@dataclass
class Chunk:
    chunk_id: str
    book_id: str
    page: int
    section_id: str
    text: str
    token_start: int
    token_end: int
    n_tokens: int

    def to_dict(self) -> dict:
        return asdict(self)


def chunk_text(
    book_id: str,
    page: int,
    section_id: str,
    text: str,
    *,
    max_tokens: int = 200,
    overlap_tokens: int = 40,
) -> list[Chunk]:
    """Chunk 1 page text theo sentence boundary, max_tokens, overlap.

    Args:
        book_id: SHA-prefix id (vi du "GS-3bb...").
        page: page number (1-indexed).
        section_id: section_id/lesson_id (co the empty).
        text: text can chunk.
        max_tokens: so token toi da moi chunk.
        overlap_tokens: so token overlap giua 2 chunk lien tiep.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be > 0")
    if overlap_tokens < 0 or overlap_tokens >= max_tokens:
        raise ValueError("overlap_tokens must be in [0, max_tokens)")

    text = (text or "").strip()
    if not text:
        return []

    # Tach sentence
    sents = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    if not sents:
        return []

    # Gom tokens theo sentence
    sent_tokens: list[list[str]] = [_tokens(s) for s in sents]

    chunks: list[Chunk] = []
    buf: list[str] = []
    sent_idx_start = 0
    n = 0

    for i, st in enumerate(sent_tokens):
        # Neu buf rong va st dai hon max_tokens: cat theo token
        if not buf and len(st) > max_tokens:
            for j in range(0, len(st), max_tokens):
                sub = st[j : j + max_tokens]
                chunks.append(
                    Chunk(
                        chunk_id=_make_chunk_id(book_id, page, len(chunks)),
                        book_id=book_id,
                        page=page,
                        section_id=section_id,
                        text=_detok(sub),
                        token_start=j,
                        token_end=j + len(sub),
                        n_tokens=len(sub),
                    )
                )
            continue
        # Neu them st nay vuot max_tokens: dong buf
        if buf and n + len(st) > max_tokens:
            chunks.append(_build_chunk(book_id, page, section_id, buf, len(chunks)))
            # overlap: giu cuoi buf
            keep = _take_tail_tokens(buf, overlap_tokens)
            buf = keep
            n = len(keep)
            sent_idx_start = i  # tiep theo bat dau tu i
        buf.extend(st)
        n += len(st)

    # flush remainder
    if buf:
        chunks.append(_build_chunk(book_id, page, section_id, buf, len(chunks)))

    return chunks


def _take_tail_tokens(tokens: list[str], k: int) -> list[str]:
    if k <= 0 or not tokens:
        return []
    # lay cum sentence cuoi cho den khi tong tokens >= k
    out: list[str] = []
    total = 0
    for t in reversed(tokens):
        out.append(t)
        total += 1
        if total >= k:
            break
    out.reverse()
    return out


def _build_chunk(
    book_id: str,
    page: int,
    section_id: str,
    tokens: list[str],
    seq: int,
) -> Chunk:
    text = _detok(tokens)
    return Chunk(
        chunk_id=_make_chunk_id(book_id, page, seq),
        book_id=book_id,
        page=page,
        section_id=section_id,
        text=text,
        token_start=0,
        token_end=len(tokens),
        n_tokens=len(tokens),
    )


def _make_chunk_id(book_id: str, page: int, seq: int) -> str:
    return f"{book_id}-p{page:03d}-c{seq:03d}"


def write_chunks_jsonl(chunks: list[Chunk], path: Path) -> None:
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")


__all__ = ["Chunk", "chunk_text", "write_chunks_jsonl"]
