"""Read-only bridge from AlphaMini's physical KB datasets to RAG chunks.

This module NEVER reads PDFs, performs OCR, alters RDF/Fuseki, or duplicates the
KB ingestion pipeline. The physical dataset is the only text authority.
Verified Unit ranges come from the KB-derived unit profiles for the same SHA.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass
from threading import RLock
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any, Iterator

from .chunker import chunk_text

_SHA = re.compile(r"^[0-9a-f]{64}$")
_BLOCK_MIN = 3
_GRAPH = "urn:alphamini:kb-v3:source:"


@dataclass(frozen=True)
class KBSource:
    dataset_id: str
    source_sha256: str
    grade: int
    volume: int
    dataset_path: Path


@dataclass(frozen=True)
class KBChunk:
    chunk_id: str
    dataset_id: str
    source_sha256: str
    source_graph: str
    grade: int
    volume: int
    unit: int
    page: int
    source_block_ids: tuple[str, ...]
    text: str
    content_hash: str
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class KBDataReader:
    """Resolve official registered KB datasets and source-backed Unit chunks.

    Paths are derived from the trusted KB registration, not supplied by user
    input. Optional registry injection exists for isolated contract tests.
    """

    def __init__(
        self,
        datasets_root: Path | None = None,
        profiles_root: Path = Path("data/working/unit_profiles_v1"),
        registry: dict | None = None,
    ):
        if datasets_root is None:
            from src.data_source import datasets_root as resolve_root
            datasets_root = resolve_root()
        self.datasets_root = Path(datasets_root)
        self.profiles_root = Path(profiles_root)
        self._registry = registry
        # Request/reader-local only: repeated source proofs reuse parsed data.
        # No global corpus cache: the laptop also needs RAM for the local LLM.
        self._dataset_cache = OrderedDict()
        self._dataset_cache_lock = RLock()

    def registered_source(self, grade: int, volume: int) -> KBSource:
        if not 1 <= grade <= 12 or not 1 <= volume <= 2:
            raise ValueError("Lớp hoặc tập không hợp lệ")
        if self._registry is None:
            from src.ingestion.grade_collections import runtime_collections
            self._registry = runtime_collections()
        registry = self._registry
        for group in registry.get("collections", []):
            if group.get("grade") != grade:
                continue
            for child in group.get("children", []):
                if child.get("volume") != volume or child.get("status") != "COMPLETE":
                    continue
                sha = child.get("source_sha256", "")
                did = child.get("dataset_id", "")
                if not _SHA.fullmatch(str(sha)) or did != "ds-" + sha[:16]:
                    raise ValueError("Định danh Dataset trong KB không hợp lệ")
                return KBSource(
                    dataset_id=did,
                    source_sha256=sha,
                    grade=grade,
                    volume=volume,
                    dataset_path=self.datasets_root / did / "dataset.json",
                )
        raise ValueError(f"Chưa có Dataset KB hoàn chỉnh: lớp {grade}, tập {volume}")

    def _dataset(self, source: KBSource) -> dict:
        """Return read-only dataset data scoped to this reader.

        Cache at most two parsed books. Identity and file metadata are checked
        before reuse so a source edit or registered SHA change invalidates it.
        Callers must not modify the returned read-only source data.
        """
        path = source.dataset_path.resolve()
        def fingerprint():
            st = path.stat()
            return (str(path), source.dataset_id, source.source_sha256,
                    st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        with self._dataset_cache_lock:
            for _ in range(2):
                key = fingerprint()
                cached = self._dataset_cache.get(key)
                if cached is not None:
                    self._dataset_cache.move_to_end(key)
                    return cached
                dataset = json.loads(path.read_text(encoding="utf-8"))
                if key != fingerprint():
                    continue
                if (dataset.get("dataset_id") != source.dataset_id
                        or dataset.get("source_sha256") != source.source_sha256):
                    raise ValueError("Dataset JSON không trùng định danh đăng ký trong KB")
                if not isinstance(dataset.get("pages"), list):
                    raise ValueError("KB Dataset không có danh sách trang")
                # Discard older generations of this same file.
                for old in list(self._dataset_cache):
                    if old[0] == key[0]:
                        self._dataset_cache.pop(old)
                self._dataset_cache[key] = dataset
                while len(self._dataset_cache) > 2:
                    self._dataset_cache.popitem(last=False)
                return dataset
        raise ValueError("Dataset KB đang thay đổi; vui lòng thử lại")

    def _unit_pages(self, source: KBSource) -> dict[int, int]:
        """Verified KB unit boundaries only. Never infer a Unit from keywords."""
        folder = self.profiles_root / source.source_sha256
        scopes: dict[int, int] = {}
        for path in sorted(folder.glob("unit-*.json")):
            profile = json.loads(path.read_text(encoding="utf-8"))
            if (profile.get("source_graph") != _GRAPH + source.source_sha256
                    or profile.get("grade") != source.grade
                    or profile.get("volume") != source.volume):
                continue
            unit = int(profile["unit"])
            page_range = profile.get("pdf_pages") or {}
            start = int(page_range.get("start") or 0)
            stop = int(page_range.get("exclusive_end") or 0)
            # Some final-Unit profiles use 99999 as an open-ended sentinel.
            # The same verified profile records its last actual text page.
            if stop > 2000:
                last = int(page_range.get("last_with_text") or 0)
                if start <= last < 2000:
                    stop = last + 1
            if not 1 <= unit <= 30 or not 1 <= start < stop <= 2000:
                continue
            for page in range(start, stop):
                if page in scopes and scopes[page] != unit:
                    raise ValueError(f"Unit được gắn chồng phạm vi trang {page}")
                scopes[page] = unit
        return scopes

    def chunks(
        self,
        grade: int,
        volume: int,
        *,
        unit: int | None = None,
        max_tokens: int = 120,
    ) -> tuple[KBSource, list[KBChunk]]:
        """Produce provenance-exact chunks; no OCR, Wordlist guessing or PDF read."""
        if max_tokens < 16:
            raise ValueError("max_tokens phải >= 16")
        source = self.registered_source(grade, volume)
        dataset = self._dataset(source)
        unit_by_page = self._unit_pages(source)
        if unit is not None and unit not in unit_by_page.values():
            raise ValueError(f"Unit {unit} chưa có phạm vi trang đã xác định trong KB")

        out: list[KBChunk] = []
        seen_ids: set[str] = set()
        block_types={str(b['block_id']):(str(b.get('content_type') or 'other'),str(b.get('content_subtype') or '')) for pg in dataset['pages'] for b in pg.get('blocks',[]) if b.get('block_id')}


        def emit(page: int, unit_number: int, block_ids: list[str], text: str, *, evidence: str = 'source_ocr') -> None:
            text = text.strip()
            if not text:
                return
            digest = sha256(("\n".join(block_ids) + "\n" + text).encode("utf-8")).hexdigest()
            cid = f"kb-{source.source_sha256[:16]}-p{page:04d}-{digest[:20]}"
            if cid in seen_ids:
                return
            seen_ids.add(cid)
            out.append(KBChunk(
                chunk_id=cid,
                dataset_id=source.dataset_id,
                source_sha256=source.source_sha256,
                source_graph=_GRAPH + source.source_sha256,
                grade=grade,
                volume=volume,
                unit=unit_number,
                page=page,
                source_block_ids=tuple(block_ids),
                text=text,
                content_hash=digest,
                tags=tuple(sorted({f'grade:{grade}',f'volume:{volume}',f'unit:{unit_number}',f'page:{page}', f'evidence:{evidence}' if evidence != 'source_ocr' else ('evidence:unverified_learning' if text.startswith(('[AI reconstruction unverified]','[OCR correction corroborated, not human verified]')) else 'evidence:source_ocr')} | {f'type:{block_types[b][0]}' for b in block_ids} | {f'subtype:{block_types[b][1]}' for b in block_ids if block_types[b][1]})),

            ))

        for page in dataset["pages"]:
            number = int(page.get("page_number") or 0)
            unit_number = unit_by_page.get(number)
            if unit is not None and unit_number != unit:
                continue
            unassigned = unit_number is None
            if unassigned:
                unit_number = 0
            pending: list[str] = []
            ids: list[str] = []
            tokens = 0

            def flush() -> None:
                nonlocal pending, ids, tokens
                if pending:
                    emit(number, unit_number, ids, "\n".join(pending))
                pending, ids, tokens = [], [], 0

            for block in page.get("blocks") or []:
                block_id = str(block.get("block_id") or "")
                text = " ".join(str(block.get("normalized_text") or "").split())
                if not block_id:
                    continue
                excluded = (len(text) < _BLOCK_MIN or block.get("needs_review") is True
                            or (block.get("quality") or {}).get("needs_review") is True)
                if block.get("page_number") not in (None, number):
                    continue
                subtype=block.get("content_subtype")
                # Primary: retain useful short vocabulary and the Wordlist/support
                # text outside verified Unit ranges without inventing a Unit.
                # Keep the prior exclusion policy unchanged for grades 6-12.
                primary_useful=(grade<=5 and number>5 and (
                    block.get("content_type") in ("vocabulary","instruction","exercise","dialogue","example_sentence","sentence_pattern","grammar","chant")
                    or subtype in ("table_gloss","table_phonetic","continuation_line")))
                if primary_useful and text and not (block.get("needs_review") is True or (block.get("quality") or {}).get("needs_review") is True):
                    if len(text)>=_BLOCK_MIN or (block.get("content_type")=="vocabulary" and any(c.isalpha() for c in text)):excluded=False
                excluded = excluded or (unassigned and not primary_useful) or subtype in (
                    "non_vocabulary_uppercase_label", "page_number",
                )
                learning=block.get("learning_text")
                prov=block.get("learning_text_provenance") or {}
                if (isinstance(learning,str) and learning.strip()
                    and prov.get('user_approved') is True
                    and prov.get('original')==block.get('normalized_text')
                    and prov.get('proposal')==learning):
                    # Approved passage replaces OCR for retrieval; original remains unchanged.
                    flush()
                    emit(number, unit_number, [block_id], learning, evidence='user_approved_learning')
                    continue
                if isinstance(learning,str) and learning.strip() and prov.get("original")==block.get("normalized_text") and prov.get("proposal")==learning and prov.get("source_verified") is False:
                    label="AI reconstruction unverified" if prov.get("status")=="AI_RECONSTRUCTION_UNVERIFIED" else "OCR correction corroborated, not human verified"
                    # Keep each hypothesis in a single clearly labeled chunk;
                    # no quoted evidence or split fragments without the label.
                    flush()
                    emit(number, unit_number, [block_id], "["+label+"] "+learning)
                if excluded:
                    continue
                words = text.split()
                if len(words) > max_tokens:
                    flush()
                    # Reuse the existing local RAG chunker's splitting logic,
                    # but retain the precise single SourceBlock provenance.
                    pieces = chunk_text(
                        source.dataset_id, number, block_id, text,
                        max_tokens=max_tokens, overlap_tokens=0,
                    )
                    for piece in pieces:
                        emit(number, unit_number, [block_id], piece.text)
                    continue
                if pending and tokens + len(words) > max_tokens:
                    flush()
                pending.append(text)
                ids.append(block_id)
                tokens += len(words)
            flush()
        return source, out


__all__ = ["KBSource", "KBChunk", "KBDataReader"]


@lru_cache(maxsize=8)
def _citation_blocks(path: str, sha: str, dataset_id: str, size: int,
                     mtime_ns: int, ctime_ns: int) -> dict:
    data = json.loads(Path(path).read_text("utf8"))
    if data.get("source_sha256") != sha or data.get("dataset_id") != dataset_id:
        raise ValueError("citation_dataset_identity")
    return {(int(p["page_number"]), b["block_id"]):
            str(b.get("normalized_text") or b.get("text") or "").strip()
            for p in data["pages"] for b in p["blocks"] if b.get("block_id")}


def unit_count_heading_blocks(profile: dict, page_blocks: list[dict]) -> list[dict]:
    """Select actual Unit marker or complete ordered title at the start page.

    Spacing may be lost in OCR. The fallback requires the full title, not a
    keyword, and is constrained to the opening heading before lesson content.
    """
    import unicodedata
    def norm(v):
        return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC",str(v or "")).casefold()))
    unit = profile["unit"]
    header = [b for b in page_blocks[:14] if b.get("block_id")
              and b.get("content_subtype") != "running_head"]
    markers = [b for b in header if norm(b.get("normalized_text")) in
               ("unit", f"unit {unit}", f"unit{unit}")]
    if markers:
        return markers[:1]
    compact = norm(profile.get("title")).replace(" ","")
    if not compact:
        return []
    # Require contiguous leading header fragments, allowing the title to
    # occupy several OCR blocks. No skipping body text to join keywords.
    for start in range(min(4,len(header))):
        combined = ""
        for end in range(start,min(start+4,len(header))):
            part = norm(header[end].get("normalized_text")).replace(" ","")
            if not part:break
            combined += part
            if combined == compact:
                return header[start:end+1]
            if not compact.startswith(combined):break
    return []


def validate_rag_citations(sources, *, reader=None):
    """Validate all physical references before a RAG answer reaches Chat.

    Exact text routes additionally require verbatim excerpt/word identity.
    Ordinary chunk and checked-glossary excerpts may be composed/trimmed;
    their anchor existence is validated but not equated with teacher review.
    """
    reader = reader or KBDataReader()
    for item in sources:
        if (item.get("source_type") != "kb_canonical_source_block"
                or item.get("verification_status") != "kb_canonical_text_not_teacher_approved"):
            raise ValueError("citation_type")
        source = reader.registered_source(int(item["grade"]), int(item["volume"]))
        if (source.source_sha256 != item.get("source_sha256")
                or source.dataset_id != item.get("document_id")
                or item.get("source_graph") != _GRAPH + source.source_sha256):
            raise ValueError("citation_source_identity")
        page = int(item["pdf_page"])
        ids = item.get("source_block_ids")
        if not isinstance(ids,list) or not ids or not all(isinstance(x,str) for x in ids):
            raise ValueError("citation_block_ids")
        stat = source.dataset_path.stat()
        blocks = _citation_blocks(str(source.dataset_path),source.source_sha256,
            source.dataset_id,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        if any((page,b) not in blocks for b in ids):
            raise ValueError("citation_block_page_mismatch")
        if item.get("evidence_role") == "exact_named_sentence":
            from src.question_answering.source_sentence_fallback_v3 import verified_sentence_spans
            from src.question_answering.source_sentence_quality_v3 import sentence_term_usage_score
            word, sentence = item.get("word"), item.get("sentence")
            if (not isinstance(word,str) or not re.fullmatch(r"[a-z][a-z -]{0,39}",word)
                    or not isinstance(sentence,str) or len(ids)!=1):
                raise ValueError("named_sentence_identity")
            original=blocks[(page,ids[0])]
            matcher=re.compile(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])",re.I)
            if (item.get("excerpt")!=original[:720]
                    or sentence not in verified_sentence_spans(original,matcher)
                    or sentence_term_usage_score(sentence,word) is None):
                raise ValueError("named_sentence_source_mismatch")
        if item.get("evidence_role") == "geometry_joined_source_sentence":
            from src.question_answering.source_sentence_recovery_v2 import (
                recover_page_sentences,
            )
            word = item.get("word")
            sentence = item.get("sentence")
            if (not isinstance(word,str)
                    or not re.fullmatch(r"[a-z][a-z -]{0,39}",word)
                    or not isinstance(sentence,str)
                    or not 2<=len(ids)<=3
                    or item.get("excerpt") != blocks[(page,ids[0])][:720]):
                raise ValueError("joined_sentence_shape")
            dataset=reader._dataset(source)
            matching_page=next(
                (record for record in dataset["pages"]
                 if int(record["page_number"])==page), None
            )
            if not matching_page:
                raise ValueError("joined_sentence_page")
            physical=recover_page_sentences(
                matching_page.get("blocks",[]),word=word,page=page,
                sha256=source.source_sha256,grade=source.grade,
                volume=source.volume,unit=item.get("unit_number"),
                max_sentences=200,
            )
            if not any(
                tuple(ids)==candidate.block_ids
                and sentence==candidate.text
                and tuple(item.get("source_block_originals") or [])==candidate.originals
                and candidate.method=="geometry_joined_sourceblocks"
                for candidate in physical
            ):
                raise ValueError("joined_sentence_geometry_source_mismatch")
        if item.get("evidence_role") in ("exact_vocabulary_occurrence","unit_title_anchor","source_sentence","exact_text_occurrence","pdf_page_text","unit_count_anchor"):
            if len(ids)!=1 or str(item.get("excerpt","")).strip() != blocks[(page,ids[0])][:720]:
                raise ValueError("citation_excerpt_mismatch")
            if item.get("evidence_role")=="exact_vocabulary_occurrence" and item.get("word")!=blocks[(page,ids[0])]:
                raise ValueError("citation_word_mismatch")
    aggregates = [item for item in sources if "unit_count" in item]
    if aggregates or any(item.get("evidence_role")=="unit_count_anchor" for item in sources):
        if len(aggregates) != 1:
            raise ValueError("duplicate_count_aggregate")
        fact = aggregates[0]
        grade, volume, graph = fact.get("count_scope_grade"), fact.get("count_scope_volume"), fact.get("count_scope_graph")
        from src.ingestion.grade_collections import ALL_VOLUMES
        if type(grade) is not int or grade not in ALL_VOLUMES:
            raise ValueError("count_scope_grade")
        slots = [(grade,v) for v in ALL_VOLUMES[grade] if volume is None or volume==v]
        expected = {}
        for g,v in slots:
            source = reader.registered_source(g,v)
            source_graph = _GRAPH + source.source_sha256
            if graph is not None and graph != source_graph:
                continue
            page_map = reader._unit_pages(source)
            doc = reader._dataset(source)
            pages = {int(p["page_number"]): p.get("blocks",[]) for p in doc["pages"]}
            for unit in set(page_map.values()):
                path = reader.profiles_root/source.source_sha256/f"unit-{unit:02d}.json"
                profile = json.loads(path.read_text("utf8"))
                start = min(p for p,u in page_map.items() if u==unit)
                if (profile.get("source_graph") != source_graph
                        or profile.get("grade") != g or profile.get("volume") != v
                        or profile.get("unit") != unit
                        or (profile.get("pdf_pages") or {}).get("start") != start):
                    raise ValueError("count_profile_identity")
                blocks = unit_count_heading_blocks(profile,pages.get(start,[]))
                if not blocks:
                    raise ValueError("count_heading_missing")
                expected[(source_graph,unit)] = {(start,b["block_id"]) for b in blocks}
        actual = {}
        for item in sources:
            if (item.get("evidence_role")!="unit_count_anchor"
                    or item.get("grade")!=grade or len(item["source_block_ids"])!=1):
                raise ValueError("count_anchor_role_or_scope")
            key = (item["source_graph"],item["unit_number"])
            anchor = (int(item["pdf_page"]),item["source_block_ids"][0])
            values = actual.setdefault(key,set())
            if anchor in values:
                raise ValueError("duplicate_count_anchor")
            values.add(anchor)
        if not expected or expected!=actual or type(fact["unit_count"]) is not int or fact["unit_count"]!=len(actual):
            raise ValueError("count_not_complete")
    return True
