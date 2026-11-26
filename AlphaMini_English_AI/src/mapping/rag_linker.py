"""RAG <-> KB mapping (Phase 7, Spec §19).

Ket noi moi RAG chunk voi KB resource(s) bang 3 heuristic:
  1. exact: chunk.section_id match KB entity_id/node_canonical_key.
  2. page : chunk.page == entity.page_number.
  3. text : token overlap giua chunk.text va entity.label_en.

Source of truth:
  - KB entities: data/nlp/<book_id>/entities.jsonl  (Phase 3 output)
  - RAG chunks : data/rag/<book_id>/chunks.jsonl   (Phase 6 output)

Layer: src/mapping/rag_linker.py
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class RagKbLink:
    chunk_id: str
    book_id: str
    chunk_page: int
    resource_uri: str
    resource_label: str | None
    match_type: str  # exact | page | text
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


_TOKEN_RE = re.compile(r"[A-Za-zÀ-ỹ]+", re.UNICODE)


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def load_kb_entities(nlp_dir: Path, book_id: str) -> list[dict]:
    """Load entities tu data/nlp/<book_id>/entities.jsonl."""
    p = nlp_dir / book_id / "entities.jsonl"
    if not p.exists():
        return []
    out = []
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def load_rag_chunks(rag_dir: Path, book_id: str) -> list[dict]:
    p = rag_dir / book_id / "chunks.jsonl"
    if not p.exists():
        return []
    out = []
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            out.append(json.loads(line))
    return out


def link_rag_to_kb(
    chunks: list[dict],
    entities: list[dict],
    *,
    text_threshold: float = 0.5,
) -> list[RagKbLink]:
    """Tra ve 1 RagKbLink cho moi chunk (best match).

    Match priority: exact > page > text. Score cao hon thang.
    """
    # Index theo key
    by_entity_id: dict[str, dict] = {e.get("entity_id", ""): e for e in entities if e.get("entity_id")}
    by_canonical_key: dict[str, dict] = {}
    for e in entities:
        ck = (e.get("provenance") or {}).get("node_canonical_key")
        if ck:
            by_canonical_key[ck] = e

    # Pre-tokenize labels
    tokenized: list[tuple[dict, set[str]]] = []
    for e in entities:
        label = (e.get("label_en") or e.get("label_vi") or "").strip()
        if label:
            tokenized.append((e, _tokens(label)))

    links: list[RagKbLink] = []
    for c in chunks:
        chunk_key = c.get("section_id", "")
        chunk_page = int(c.get("page", 0))
        chunk_tokens = _tokens(c.get("text", ""))

        best: RagKbLink | None = None

        # 1) exact match
        ent = by_entity_id.get(chunk_key) or by_canonical_key.get(chunk_key)
        if ent:
            best = _mk_link(c, ent, "exact", 1.0)

        # 2) page fallback
        if best is None:
            pm = [e for e in entities if int(e.get("page_number") or 0) == chunk_page]
            if pm:
                best = _mk_link(c, pm[0], "page", 0.6)

        # 3) text overlap
        if chunk_tokens:
            for e, etoks in tokenized:
                if not etoks:
                    continue
                inter = len(chunk_tokens & etoks)
                ratio = inter / len(etoks)
                if ratio >= text_threshold:
                    score = round(0.5 + 0.4 * ratio, 4)
                    if best is None or score > best.score:
                        best = _mk_link(c, e, "text", score)

        if best is not None:
            links.append(best)

    return links


def _mk_link(chunk: dict, ent: dict, match_type: str, score: float) -> RagKbLink:
    return RagKbLink(
        chunk_id=chunk["chunk_id"],
        book_id=chunk.get("book_id", ""),
        chunk_page=int(chunk.get("page", 0)),
        resource_uri=ent.get("source_node_id") or "",
        resource_label=ent.get("label_en") or ent.get("label_vi"),
        match_type=match_type,
        score=score,
    )


def write_links(links: list[RagKbLink], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for ln in links:
            f.write(json.dumps(ln.to_dict(), ensure_ascii=False) + "\n")


__all__ = [
    "RagKbLink",
    "link_rag_to_kb",
    "load_kb_entities",
    "load_rag_chunks",
    "write_links",
]
