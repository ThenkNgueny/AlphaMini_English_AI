"""Generic exact phrase Wordlist lookup from registered Fuseki + PDF sources.

Shared KB/RAG read-only handler for multiword and hyphenated headwords.
No hardcoded textbook words, grades, translations or pronunciations.

Identity gate: a published WordlistEntry in the registered graph, matching
grade/volume/Unit profile, original SHA-pinned PDF SourceBlock, and (for
OCR split multiwords) same-column physical continuation. Presentation shares
the identical image-overlay path used by full Unit Wordlist.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import unicodedata

from .source_glossary_v3 import normalize_headword

_GRAPH_PREFIX = "urn:alphamini:kb-v3:source:"
_CANDIDATE = re.compile(r"[A-Za-z][A-Za-z '-]{0,75}\Z")
_DASHES = re.compile(r"[\s\-‐‑‒–—]+")


@dataclass(frozen=True)
class PhraseWordlistHit:
    word: str
    meaning_vi: str | None
    ipa: str | None
    grade: int
    volume: int
    unit: int
    title: str
    graph: str
    page: int
    block: str
    label: str
    kind: str
    source: object
    provenance: str | None
    meaning_origin: str | None
    recovered_from_display: bool = False
    ipa_origin: str | None = None
    glossary_proof: dict | None = None  # immutable PDF cell anchors, not RDF edits


def _match_key(term: str) -> str:
    text = unicodedata.normalize("NFKC", str(term or "")).casefold()
    return _DASHES.sub(" ", text).strip()


def is_registered_wordlist_headword(term: str) -> bool:
    """One word or a phrase; the exact entry must still exist in Fuseki."""
    return bool(
        isinstance(term, str)
        and _CANDIDATE.fullmatch(term.strip())
        and 1 <= len(_match_key(term).split()) <= 8
    )


def is_phrase_headword(term: str) -> bool:
    return bool(
        is_registered_wordlist_headword(term)
        and (" " in term.strip() or "-" in term.strip())
        and len(_match_key(term).split()) >= 2
    )


def _word_forms(term: str) -> list[str]:
    canonical = " ".join(normalize_headword(term).split())
    folded = _match_key(canonical)
    forms = [canonical, folded, folded.replace(" ", "-")]
    return list(dict.fromkeys(f for f in forms if _CANDIDATE.fullmatch(f)))


def _source_anchor_matches(word: str, block: dict, physical: dict[str, dict]) -> bool:
    """Reject coincidental SourceBlocks, including split phrase OCR anchors."""
    text = str(block.get("normalized_text") or "").strip()
    word = " ".join(word.split())
    # PDFs often join words or replace a space with a hyphen during OCR.
    # Require exactly the same letters in order and real English word edges;
    # do not silently accept a different word with a missing/changed letter.
    parts_for_match=[part for part in re.split(r"[\s\-‐‑‒–—]+",word) if part]
    compact_pattern=(r"(?<![A-Za-z])" + r"[\s\-‐‑‒–—]*".join(
        re.escape(part) for part in parts_for_match
    ) + r"(?![A-Za-z])")
    if re.search(compact_pattern,text,re.I):
        return True
    # A published headword may appear in a neighboring physical line of a
    # Bookmap cell, not at the start of the (sometimes misassigned) OCR block.
    # Its source page and column are still checked below.
    parts = word.split()
    bounds = block.get("bbox") or []
    if len(bounds) < 4:
        return False
    x, y = float(bounds[0]), float(bounds[1])
    # Primary Book maps often list several comma-separated headwords in
    # one printed Wordlist cell. Its RDF pointer may reference the *first*
    # SourceBlock of the cell, while the target phrase appears a line later.
    # Only inspect near rows of the SAME column and ORIGINAL page; an exact
    # contiguous phrase must occur with English-word boundaries. Commas are
    # retained so unrelated list items cannot be joined into a fake phrase.
    neighbors=[]
    for candidate in physical.values():
        bbox=candidate.get("bbox") or []
        if (len(bbox) < 4
                or abs(float(bbox[0])-x)>25
                or abs(float(bbox[1])-y)>95):
            continue
        neighbors.append((float(bbox[1]),float(bbox[0]),candidate))
    neighbors.sort(key=lambda row:(row[0],row[1]))
    # Use at most one preceding and three following source rows so that
    # a phrase is not accepted from an unrelated glossary region.
    index=next((i for i,(_,_,candidate) in enumerate(neighbors)
                if candidate is block),None)
    if index is None:
        return False
    start=max(0,index-1)
    end=min(len(neighbors),index+4)
    joined=" ".join(str(candidate.get("normalized_text") or "").strip()
                    for _,_,candidate in neighbors[start:end])
    return bool(re.search(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])",
                          joined,re.I))


def find_source_wordlist_phrase(
    term: str, *, grade: int | None = None, volume: int | None = None,
    unit: int | None = None, reader=None, client=None,
    selected_graph: str | None = None,
) -> list[PhraseWordlistHit]:
    """Backwards compatible multiword-only entry point."""
    if not is_phrase_headword(term):
        return []
    return find_source_wordlist_entry(
        term, grade=grade, volume=volume, unit=unit,
        reader=reader, client=client, selected_graph=selected_graph,
    )


def find_source_wordlist_entry(
    term: str, *, grade: int | None = None, volume: int | None = None,
    unit: int | None = None, reader=None, client=None,
    selected_graph: str | None = None,
) -> list[PhraseWordlistHit]:
    """One generic evidence-checked entry route, short words and phrases alike.

    The exact Wordlist word is bound by SPARQL before the source PDF,
    SourceBlock and per-Unit display evidence are checked.
    """
    if not is_registered_wordlist_headword(term):
        return []
    from src.kb.fuseki_client import FusekiClient
    from src.rag.kb_adapter import KBDataReader
    from src.ingestion.grade_collections import ALL_VOLUMES
    from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
    from .unit_wordlist_display_fallback_v1 import display_wordlist_values
    from .unit_student_presentation_v5 import meaningful_gloss
    from .unit_vocab_display_v1 import valid_ipa

    reader = reader or KBDataReader()
    client = client or FusekiClient(timeout=15, max_attempts=1)
    books = {}
    for g in sorted(ALL_VOLUMES):
        if grade is not None and g != grade:
            continue
        for v in ALL_VOLUMES[g]:
            if volume is not None and v != volume:
                continue
            try:
                book = reader.registered_source(g, v)
            except (OSError, KeyError, ValueError):
                continue
            source_graph = _GRAPH_PREFIX + book.source_sha256
            if selected_graph and selected_graph != source_graph:
                continue
            books[(source_graph, g, v)] = book
    if not books:
        return []
    values = " ".join(
        f"({json.dumps(gph,ensure_ascii=True)} {g} {v})"
        for gph,g,v in sorted(books)
    )
    forms = _word_forms(term)
    words = ",".join(json.dumps(f,ensure_ascii=True) for f in forms)
    unit_filter = f"FILTER(?unit = {unit})" if unit is not None else ""
    query = f"""PREFIX v: <urn:alphamini:vocab:v1:>
SELECT ?sourceGraph ?grade ?volume ?unit ?word ?page ?block WHERE {{
 GRAPH <urn:alphamini:kb-v3:wordlist-enrichment:v1> {{
  VALUES (?sourceGraph ?grade ?volume) {{ {values} }}
  ?item a v:WordlistEntry ; v:word ?word ;
        v:grade ?grade ; v:volume ?volume ;
        v:unit ?unit ; v:sourceGraph ?sourceGraph ;
        v:sourcePage ?page ; v:sourceBlockId ?block .
  FILTER(LCASE(STR(?word)) IN ({words}))
  {unit_filter}
 }}
}} ORDER BY ?grade ?volume ?unit ?page ?block LIMIT 200"""
    data = client.query(query)
    bindings = (data.get("results") or {}).get("bindings") or []
    raw_hits = []
    for row in bindings:
        field = lambda name: str((row.get(name) or {}).get("value") or "")
        try:
            g, v, u, page = (int(field("grade")), int(field("volume")),
                              int(field("unit")), int(field("page")))
        except ValueError:
            continue
        graph, word, block = field("sourceGraph"), field("word"), field("block")
        if (graph,g,v) not in books or not _CANDIDATE.fullmatch(word):
            continue
        if unit is not None and u != unit:
            continue
        if _match_key(word) != _match_key(term):
            continue
        raw_hits.append((graph,g,v,u,page,block,word))

    # A typographic variant is used only when no exact spelling exists
    # anywhere in the selected scope. If distinct headword spellings coexist
    # in the same Unit, preserve exact matches rather than guessing a synonym.
    literal = normalize_headword(term)
    exact = [x for x in raw_hits if normalize_headword(x[-1]) == literal]
    if exact:
        raw_hits = exact
    elif len({x[-1].casefold() for x in raw_hits}) > 1:
        return []

    seen = set()
    hits = []
    profile_cache, dataset_cache, displayed_cache, published_cache = {}, {}, {}, {}
    for graph,g,v,u,page,block_id,word in raw_hits:
        key = (graph,page,block_id,word.casefold())
        if key in seen:
            continue
        seen.add(key)
        book = books[(graph,g,v)]
        cachekey = (graph,u)
        if cachekey not in profile_cache:
            file = reader.profiles_root / book.source_sha256 / f"unit-{u:02d}.json"
            try:
                profile = json.loads(file.read_text(encoding="utf8"))
            except (OSError, ValueError):
                continue
            if any(profile.get(k)!=value for k,value in (
                ("source_graph",graph),("grade",g),("volume",v),("unit",u)
            )):
                continue
            profile_cache[cachekey]=profile
        profile = profile_cache.get(cachekey)
        if not profile:
            continue
        if (graph,g,v) not in dataset_cache:
            dataset_cache[(graph,g,v)] = reader._dataset(book)
        pages = dataset_cache[(graph,g,v)].get("pages") or []
        physical = {
            str(blk.get("block_id")): blk
            for pg in pages
            if int(pg.get("page_number") or 0) == page
            for blk in pg.get("blocks") or []
        }
        anchor = physical.get(block_id)
        if not anchor:
            continue
        if cachekey not in displayed_cache:
            entries = fetch_unit_words(profile, client=client)
            published_cache[cachekey] = entries
            displayed_cache[cachekey] = display_wordlist_values(profile,entries)
        selections = [
            e for e in displayed_cache[cachekey]
            if e.get("word","").casefold()==word.casefold()
            and e.get("source",{}).get("graph")==graph
            and e.get("source",{}).get("page")==page
            and e.get("source",{}).get("block")==block_id
        ]
        if len(selections) != 1:
            continue
        entry=selections[0]
        originals=[x for x in published_cache[cachekey]
                   if x.get("word","").casefold()==word.casefold()
                   and x.get("source",{}).get("graph")==graph
                   and x.get("source",{}).get("page")==page
                   and x.get("source",{}).get("block")==block_id]
        if len(originals)!=1:
            continue
        raw=originals[0]
        source_matches=_source_anchor_matches(word,anchor,physical)
        if not source_matches:
            # This status is issued by the existing PDF-visual spelling review
            # pipeline; the original OCR spelling is retained on the same RDF
            # Wordlist entry. Never permit a free-form fuzzy source match.
            old_word=str(raw.get("original_ocr_headword") or "").strip()
            correction_status=raw.get("headword_source_status")
            source_matches=bool(
                correction_status=="PDF_PRINTED_GLOSSARY_OCR_SPELLING_REPAIRED_NOT_GOLD"
                and old_word
                and _source_anchor_matches(old_word,anchor,physical)
            )
        if not source_matches and raw.get("display_pdf_verified_split") is True:
            # Primary Bookmap OCR can anchor several image-inspected printed
            # headwords to the FIRST physical block of a grouped cell. Use
            # the original source-SHA/page/block-bound split manifest only.
            # Word meaning and IPA keep their independent provenance gates.
            from .wordlist_primary_pdf_splits_v1 import pdf_bookmap_split_index
            merged=str(raw.get("display_merged_word") or "").casefold()
            manifest=pdf_bookmap_split_index().get(
                (book.source_sha256,g,v,u,merged)
            )
            source_matches=bool(
                manifest and manifest.get("pdf_page")==page
                and manifest.get("source_block")==block_id
                and any(str(seg.get("word") or "").casefold()==word.casefold()
                        for seg in manifest.get("segments") or [])
            )
        if not source_matches:
            continue
        meaning = (
            None if entry.get("display_meaning_origin") in (
                "ai_suggested_not_verified","printed_wordlist_ocr"
            ) else meaningful_gloss(entry.get("meaning_vi"))
        )
        ipa = (
            None if entry.get("display_ipa_origin") in (
                "ai_suggested_not_verified","printed_wordlist_ocr"
            ) else valid_ipa(entry.get("ipa"))
        )
        from .source_wordlist_glossary_proof_v1 import corroborate_with_pdf_glossary
        hit=PhraseWordlistHit(
            word=word,meaning_vi=meaning,ipa=ipa,grade=g,volume=v,
            unit=u,title=str(profile.get("title") or ""),
            graph=graph,page=page,block=block_id,
            label=str(anchor.get("normalized_text") or ""),
            kind=str(anchor.get("content_type") or "vocabulary"),
            source=book,
            provenance=(
                entry.get("display_ipa_origin")
                if entry.get("display_ipa_origin")=="pdf_wordlist_visual_transcription_not_teacher_gold"
                else entry.get("display_meaning_origin")
                if entry.get("display_meaning_origin")=="pdf_wordlist_visual_transcription_not_teacher_gold"
                else None
            ),
            meaning_origin=(entry.get("display_meaning_origin")
                            or entry.get("meaning_origin")),
            ipa_origin=(entry.get("display_ipa_origin")
                        or entry.get("lexical_origin")),
            recovered_from_display=bool(
                meaning and meaningful_gloss(raw.get("meaning_vi"))!=meaning
                or ipa and valid_ipa(raw.get("ipa"))!=ipa
            ),
        )
        hits.append(corroborate_with_pdf_glossary(hit,dataset_cache[(graph,g,v)]))
    return sorted(hits,key=lambda h:(h.grade,h.volume,h.unit,h.page,h.word))


def phrase_answer_lines(term: str, hits: list[PhraseWordlistHit],
                        *, ask_ipa: bool=True) -> list[str]:
    """Display answer facets first; keep ALL textbook references at the end.

    Reading order: headword -> Vietnamese meaning -> IPA -> evidence caveats
    -> bibliography. Multiple textbook senses have ordered matching sources.
    No source identity, evidence or facet is removed from the response.
    """
    kind = "Cụm từ" if is_phrase_headword(term) else "Từ"
    lines = [f"**{kind} “{term}”**", ""]
    # Never expose empty/unverified sense rows to learners.
    hits = [hit for hit in hits if (hit.meaning_vi or "").strip()
            and "chưa có nguồn đối chiếu" not in hit.meaning_vi.casefold()
            and "chưa có dữ liệu" not in hit.meaning_vi.casefold()]
    multiple = len(hits) > 1
    for number, hit in enumerate(hits, 1):
        if multiple:
            lines.append(f"**Trường hợp {number}:**")
        meaning_label = (
            "**Nghĩa theo OCR Wordlist (chưa kiểm chứng):** "
            if hit.meaning_vi and hit.meaning_origin in (
                "source_wordlist_ocr", "unreviewed_wordlist_ocr"
            ) else "**Nghĩa tiếng Việt:** "
        )
        lines.append(meaning_label +
                     hit.meaning_vi)
        if ask_ipa and hit.ipa and hit.ipa.strip() and "chưa có" not in hit.ipa.casefold():
            from .unit_wordlist_dictionary_recovery_v2 import ORIGIN as CMUDICT_REFERENCE
            from .unit_wordlist_ipa_final_v1 import REFERENCE, LABEL
            ipa_label = (
                "**Phiên âm tham khảo Anh-Mỹ (CMUDict):** "
                if hit.ipa_origin == CMUDICT_REFERENCE
                else f"**{LABEL} (không phải IPA in trong sách):** " if hit.ipa_origin == REFERENCE
                else "**Phiên âm IPA:** "
            )
            lines.append(ipa_label +
                         hit.ipa)
        if multiple:
            lines.append("")

    # Preserve provenance caveats without interrupting the factual answer.
    # The bibliography itself is always the final section.
    if any(hit.ipa_origin == "cmudict_0_7b_en_us_external_reference_not_gold"
           for hit in hits):
        lines.append("*Phiên âm tham khảo từ từ điển ngoại tuyến CMUDict Anh-Mỹ;"
                     " không phải phiên âm Gold được đối chiếu từ sách.*")
    if any(hit.provenance for hit in hits):
        lines.append("*Một số giá trị được đối chiếu bằng ảnh Wordlist PDF gốc;"
                     " chưa qua giáo viên duyệt Gold độc lập.*")
    if any(hit.meaning_vi and hit.meaning_origin in (
        "source_wordlist_ocr", "unreviewed_wordlist_ocr"
    ) for hit in hits):
        lines.append("*Nghĩa lấy từ OCR Wordlist chưa được đối chiếu độc lập;"
                     " có thể thiếu dấu hoặc nhận dạng sai ký tự.*")

    if hits:
        lines.extend(["", "**Nguồn:**"])
        for number, hit in enumerate(hits, 1):
            marker = f"{number}." if multiple else "-"
            lines.append(
                f"{marker} Global Success — Lớp {hit.grade}, tập {hit.volume}, "
                f"Unit {hit.unit} – {hit.title} (trang PDF {hit.page})."
            )
    return lines
