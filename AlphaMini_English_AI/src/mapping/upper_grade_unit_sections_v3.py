"""Evidence-bound mapping of secondary-school Unit sections (grades 6-12).

The higher-grade Global Success books may use named sections instead of the
primary-level "Lesson 1/2/3" numbering. Preserve those sections as their own
OWL UnitSection nodes, linked to a *source-verified* Unit, SourcePage and
SourceBlock, rather than inventing a numbered Lesson to satisfy the older
primary-school Section SHACL shape.

No Unit is fabricated, no arbitrary word becomes a section, and no Word Sense
or owl:sameAs inference is made. Grade 1-5 graphs are unchanged.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import re

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")

# Label → normalized section kind; exact normalized matches only.
# These are recognition candidates until a source Unit is verified.
SECTION_KIND = {
    "getting started": "getting_started",
    "a closer look 1": "closer_look_1",
    "a closer look 2": "closer_look_2",
    "communication": "communication",
    "communication and culture": "communication_culture",
    "communication and culture / clil": "communication_culture_clil",
    "communication and culture/clil": "communication_culture_clil",
    "culture and clil": "culture_clil",
    "skills 1": "skills_1",
    "skills 2": "skills_2",
    "looking back": "looking_back",
    "project": "project",
    "language": "language",
    "reading": "reading",
    "speaking": "speaking",
    "listening": "listening",
    "writing": "writing",
    "culture": "culture",
    "clil": "clil",
    "grammar": "grammar",
    "pronunciation": "pronunciation",
}
_UNIT_HEADING = re.compile(
    r"^\s*unit\s*(\d{1,2})\s*(?:[.:\-–—]\s*.*|[ \t]+[A-Za-z].{2,90})?$", re.I,
)
_BARRIER = re.compile(
    r"^\s*(?:review|mid[- ]term|end[- ]term|test|final test|"
    r"progress check|extra practice)\s*(?:\d{1,2})?\s*$",
    re.I,
)
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _normalized(value: str) -> str:
    return " ".join(str(value or "").casefold().split()).strip(" .:–—-")


def detect_upper_grade_section_label(text: str) -> str | None:
    """Recognize complete printed banners, including common OCR lost spaces.

    A scanned textbook can yield "ACLOSERLOOK1" or "GETTINGSTARTED" as
    one word. Match only an *entire* known heading, never a substring of
    lesson prose; the graph builder independently verifies Unit/page/block.
    """
    normalized = _normalized(text)
    exact = SECTION_KIND.get(normalized)
    if exact is not None:
        return exact
    compact = re.sub(r"[^a-z0-9]", "", normalized)
    lookup = {
        re.sub(r"[^a-z0-9]", "", candidate): kind
        for candidate, kind in SECTION_KIND.items()
    }
    return lookup.get(compact)


# The textbook table of contents often prints "UNIT1:MYNEW SCHOOL" but
# the actual chapter banner can OCR as two blocks: "Unit" + "MYNEWSCHOOL".
# Never identify a new Unit from a title alone: require a unique numbered
# source index AND printed chapter markers on the actual page.
_NUMBERED_TOC = re.compile(
    # The OCR engine frequently reads zero as a capital O, esp. UNIT1O.
    r"^\s*unit\s*((?:[1-9][oO]|[0-9]{1,2}))\s*[:.\-–—]?\s*(.*?)\s*$", re.I,
)
_CONTENT_START_MARKER = re.compile(r"^this\s*unit\s*includes\s*:?$", re.I)


def _compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def _is_chapter_marker(value: str) -> bool:
    return _compact(value) == "thisunitincludes"


def _unit_number(value: str) -> int | None:
    raw = value.strip().upper().replace("O", "0")
    if not raw.isdigit():
        return None
    number = int(raw)
    return number if 1 <= number <= 20 else None


def _toc_title_evidence(dataset: dict, source_graph: Graph, provenance):
    """Get printed, indexed number-title pairs (with source evidence).

    A contents page may print `UNIT 3:` and its title in separate OCR blocks.
    Do not use random running Unit headers as an index: require 3+ unique
    numbers on one early page or an explicit CONTENTS/BOOKMAP label.
    Returns compact_title -> (unit_number, TOC source-block URI, title).
    """
    candidates = defaultdict(list)
    for page in dataset.get("pages") or []:
        rows = page.get("blocks") or []
        # A BOOK MAP repeats Unit titles in multiple columns (learning
        # outcomes, Reading, Speaking). Only the actual CONTENTS index is
        # trustworthy enough to map printed numbers to chapter headings.
        is_contents = any(_compact(b.get("normalized_text") or "") in
                          {"contents","tableofcontents"} for b in rows)
        if not is_contents:
            continue
        headings = []
        for i, row in enumerate(rows):
            label = str(row.get("normalized_text") or "").strip()
            m = _NUMBERED_TOC.fullmatch(label)
            if not m:
                continue
            number = _unit_number(m.group(1))
            if number is None:
                continue
            title = m.group(2).strip()
            if len(_compact(title)) < 5:
                # OCR can separate "UNIT 3:" and "CITIESOFTHEFUTURE".
                for later in rows[i+1:i+3]:
                    candidate = str(later.get("normalized_text") or "").strip()
                    if (_NUMBERED_TOC.fullmatch(candidate)
                            or re.fullmatch(r"\d+", candidate)):
                        break
                    if 5 <= len(_compact(candidate)) <= 65:
                        title = candidate
                        break
            if 5 <= len(_compact(title)) <= 85:
                headings.append((number, _compact(title), title,
                                 row.get("block_id")))
        if len({h[0] for h in headings}) < 3 and not is_contents:
            continue
        for number, key, title, block_id in headings:
            uri = provenance.block_uri_by_id.get(block_id)
            if uri is None or (URIRef(str(uri)), RDF.type, EX.SourceBlock) not in source_graph:
                continue
            candidates[key].append((number, str(uri), title))
    unique = {}
    for key, items in candidates.items():
        if len({item[0] for item in items}) == 1:
            unique[key] = items[0]
    return unique


def _real_chapter_title(rows: list, toc: dict):
    """Match an actual chapter opener to the numbered PDF index.

    Guardrails:
      1. Same printed title in actual chapter header AND TOC, not a synonym.
      2. Printed "THIS UNIT INCLUDES" appears on the chapter page.
      3. Title is in the header (before that marker), not in body/prose.
      4. A split OCR title is joined from at most 5 adjacent heading blocks.
      5. A missing OCR "Unit" banner is allowed only when title starts the
         very first row (a common scanned Grade 10 case).
    Returns (number, source block id, source index URI, title).
    """
    marker_idx = next((i for i, row in enumerate(rows[:28])
                       if _is_chapter_marker(row.get("normalized_text") or "")),
                      None)
    if marker_idx is None or marker_idx > 13:
        return None
    front = rows[:marker_idx]
    if not front:
        return None
    has_unit_banner = any(_compact(b.get("normalized_text") or "") == "unit"
                          for b in front[:8])
    recognized = []
    for start in range(min(len(front), 8)):
        if not has_unit_banner and start != 0:
            continue
        for end in range(start+1, min(len(front), start+5)+1):
            sequence = front[start:end]
            meaningful = [
                b for b in sequence
                if _compact(b.get("normalized_text") or "") not in
                {"unit", "ol", "oi", "il", "10", "11", "12"}
                and not str(b.get("normalized_text") or "").strip().isdigit()
            ]
            if not meaningful:
                continue
            key = "".join(_compact(b.get("normalized_text") or "")
                          for b in meaningful)
            if key not in toc:
                continue
            number, index_uri, indexed_title = toc[key]
            title_block = max(meaningful, key=lambda b:len(
                _compact(b.get("normalized_text") or "")))
            recognized.append((number,title_block.get("block_id"),index_uri,
                               indexed_title, end-start, start))
    if not recognized:
        return None
    # Different Unit titles on same source page means title recognition is
    # ambiguous. Refuse to guess.
    if len({x[0] for x in recognized}) != 1:
        return None
    recognized.sort(key=lambda x:(x[4],x[5]))
    number,block_id,index_uri,title,*_ = recognized[0]
    if not block_id:
        return None
    return number,block_id,index_uri,title


def build_upper_grade_unit_section_graph(
    dataset: dict, source_graph: Graph, provenance, *, grade: int,
    source_sha256: str,
) -> tuple[Graph, dict]:
    """Add source-grounded OWL links for verified grade 6–12 Unit sections.

    A page may continue the last verified Unit, but the initial Unit must be
    anchored in actual RDF Unit numbering + its printed source heading.
    Unresolved sections are counted, not attached to another Unit.
    """
    out = Graph()
    out.bind("ex", EX)
    out.bind("res", RES)
    report = {"grade": grade, "mapped_sections": 0, "unresolved_sections": 0,
              "unit_heading_conflicts": 0, "confirmed_unit_starts": 0,
              "index_only_unit_numbers": [], "kinds": {}, "skipped": 0,
              "excluded_non_unit_section_labels": 0,
              "excluded_frontmatter_labels": 0,
              "excluded_review_labels": 0,
              "unresolved_reasons": {}, "unresolved_examples": []}
    if not 6 <= grade <= 12:
        return out, report
    if not _SHA.fullmatch(source_sha256):
        raise ValueError("A verified source SHA-256 is required")

    units_by_number = defaultdict(set)
    for unit in source_graph.subjects(RDF.type, EX.Unit):
        numbers = list(source_graph.objects(unit, EX.unitNumber))
        if len(numbers) != 1:
            continue
        try:
            number = int(numbers[0])
        except (ValueError, TypeError):
            continue
        if 1 <= number <= 99:
            units_by_number[number].add(unit)

    toc = _toc_title_evidence(dataset, source_graph, provenance)
    active_unit = None
    # A printed "Reading" in Contents/BookMap or Review is not a Unit
    # Section; it should not be counted as a failed Unit mapping.
    parent_scope = "frontmatter"
    confirmed_numbers = set()
    mapped_ids: set[str] = set()
    for page in sorted(dataset.get("pages", ()),
                       key=lambda p: int(p["page_number"])):
        page_num = int(page["page_number"])
        page_uri = provenance.page_uri_by_number.get(page_num)
        if not page_uri:
            report["skipped"] += len(page.get("blocks") or [])
            active_unit = None
            parent_scope = "missing_source_page"
            continue
        rows = sorted(page.get("blocks") or [],
                      key=lambda b: int((b.get("layout") or {}).get("reading_order", 0)))
        # Two source-verified blocks form a single visual chapter heading:
        #   "Unit" + "MYNEWSCHOOL" (OCR split/number rendered as art).
        # The TOC supplies the numeric key, and a genuine chapter marker
        # separates this page from contents/BOOKMAP and running footers.
        chapter = _real_chapter_title(rows, toc)
        if chapter:
            number, title_id, index_uri, source_title = chapter
            matches = units_by_number.get(number, set())
            title_uri = provenance.block_uri_by_id.get(title_id)
            if (len(matches) == 1 and title_uri is not None
                    and (URIRef(str(title_uri)), RDF.type, EX.SourceBlock)
                    in source_graph):
                unit = next(iter(matches))
                page_node = URIRef(str(page_uri))
                out.add((unit, EX.sourcePage, page_node))
                out.add((unit, EX.unitTitleSourceBlock,
                         URIRef(str(title_uri))))
                out.add((unit, EX.unitVerifiedTitle,
                         Literal(source_title, datatype=XSD.string)))
                out.add((unit, EX.unitIndexSourceBlock,
                         URIRef(str(index_uri))))
                out.add((unit, EX.unitContentStatus,
                         Literal("VERIFIED_CHAPTER", datatype=XSD.string)))
                confirmed_numbers.add(number)
                active_unit = unit
                parent_scope = "unit"
                report["confirmed_unit_starts"] += 1
        for block in rows:
            label = str(block.get("normalized_text") or block.get("raw_text") or "").strip()
            block_id = str(block.get("block_id") or "")
            if not label:
                continue
            # Never let a Review page inherit the last Unit across boundaries.
            if _BARRIER.fullmatch(label):
                active_unit = None
                parent_scope = "review"
                continue
            heading = _UNIT_HEADING.fullmatch(label)
            if heading:
                number = int(heading.group(1))
                matches = units_by_number.get(number, set())
                if len(matches) != 1:
                    if active_unit is None:
                        report["unit_heading_conflicts"] += 1
                    else:
                        active_unit = None
                        parent_scope = "ambiguous_unit_heading"
                        report["unit_heading_conflicts"] += 1
                    continue
                candidate = next(iter(matches))
                verified_here = URIRef(str(page_uri)) in set(
                    source_graph.objects(candidate, EX.sourcePage)
                )
                # Contents/Book Map lists many Unit numbers on one page.
                # It gives us the index evidence, NOT a physical chapter.
                if sum(bool(_NUMBERED_TOC.fullmatch(
                        str(r.get("normalized_text") or "").strip()))
                        for r in rows) >= 3 or any(
                            _compact(r.get("normalized_text") or "") ==
                            "bookmap" for r in rows):
                    continue
                if not verified_here:
                    if candidate == active_unit:
                        # Running footers "Unit1-MyNewSchool7" do not end
                        # a real chapter or create a duplicate Unit start.
                        continue
                    active_unit = None
                    parent_scope = "ambiguous_unit_heading"
                    report["unit_heading_conflicts"] += 1
                    continue
                active_unit = candidate
                parent_scope = "unit"
                confirmed_numbers.add(number)
                continue

            section_kind = detect_upper_grade_section_label(label)
            if not section_kind:
                continue
            if active_unit is None and parent_scope in ("frontmatter","review"):
                # These printed headings are genuinely outside a lesson.
                # Preserve original SourceBlock, but do not invent partOfUnit.
                report["excluded_non_unit_section_labels"] += 1
                k = ("excluded_frontmatter_labels" if parent_scope == "frontmatter"
                     else "excluded_review_labels")
                report[k] += 1
                continue
            uri = provenance.block_uri_by_id.get(block_id)
            reason = None
            if active_unit is None:
                reason = parent_scope
            elif uri is None or not block_id:
                reason = "missing_source_block_id"
            elif block_id in mapped_ids:
                reason = "duplicate_source_block_id"
            else:
                block_uri = URIRef(str(uri))
                if ((block_uri, RDF.type, EX.SourceBlock) not in source_graph
                        or (URIRef(str(page_uri)), RDF.type, EX.SourcePage)
                        not in source_graph):
                    reason = "provenance_not_in_source_rdf"
            if reason is not None:
                report["unresolved_sections"] += 1
                reasons = report["unresolved_reasons"]
                reasons[reason] = reasons.get(reason, 0) + 1
                if len(report["unresolved_examples"]) < 50:
                    report["unresolved_examples"].append({
                        "page":page_num, "block_id":block_id,
                        "label":label[:160], "reason":reason,
                    })
                continue
            identity = hashlib.sha256(
                f"{source_sha256}|{block_id}".encode("utf-8")
            ).hexdigest()[:32]
            section = RES[f"GS-UNIT-SECTION-{identity}"]
            out.add((section, RDF.type, EX.UnitSection))
            out.add((section, EX.partOfUnit, active_unit))
            out.add((section, EX.sourcePage, URIRef(str(page_uri))))
            out.add((section, EX.sourceBlock, block_uri))
            out.add((section, EX.labelEn, Literal(label)))
            out.add((section, EX.sectionKind, Literal(section_kind, datatype=XSD.string)))
            out.add((active_unit, EX.hasUnitSection, section))
            mapped_ids.add(block_id)
            report["mapped_sections"] += 1
            report["kinds"][section_kind] = report["kinds"].get(section_kind, 0) + 1

    for number, entities in units_by_number.items():
        if number not in confirmed_numbers:
            # Source index headings are not real chapter pages. Keep those
            # RDF Unit identities (they may be referenced in the bookmap),
            # but mark them not answerable as covered lesson content.
            for entity in entities:
                if list(source_graph.objects(entity, EX.sourcePage)):
                    out.add((entity, EX.unitContentStatus,
                             Literal("INDEX_ONLY", datatype=XSD.string)))
            report["index_only_unit_numbers"].append(number)
    report["index_only_unit_numbers"].sort()
    return out, report
