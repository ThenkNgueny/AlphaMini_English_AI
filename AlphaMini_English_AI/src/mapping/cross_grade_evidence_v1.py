"""Evidence-bound cross-grade Knowledge Graph for all 16 official PDF sources.

Indexes *structural* provenance, verified Unit boundaries, printed titles,
typed lesson evidence and lexical spelling observations. This graph does NOT
assert semantic synonymy, WordSense equivalence, or pedagogical prerequisites.
Each link resolves to a real URI from a SHA-validated source graph.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import json
import re
import unicodedata

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")
URI = "urn:alphamini:kb-v3:cross-grade-evidence-index"
ROOT = Path("data/rdf/v3/cross_grade")
PROFILE_ROOT = Path("data/working/unit_profiles_v1")
LEXICAL = Path("data/rdf/v3/semantic/lexical_forms.ttl")
CONTENT_CLASSES = (
    "VocabularyItem", "GrammarPoint", "SentencePattern", "Activity",
    "Exercise", "Instruction", "Dialogue", "UnitSection", "Lesson",
    "Topic", "Theme", "SkillKind", "Competence", "PronunciationNote",
    "Question", "Track", "Section", "SupplementarySection",
    "PhonicsLetter", "PhonicsDigraph", "Review", "ReviewTask",
    "BookWordlist", "BookStarterElement", "BookStarterExercise",
)
# These are literal-form categories, not WordSense or inferred meaning.
SURFACE_CLASSES = {"GrammarPoint", "SentencePattern", "VocabularyItem"}
SURFACE_UNSAFE = {"grammar", "vocabulary", "unit", "listen", "read", "write",
                  "exercise", "lesson", "activity", "yes", "no"}


_SOURCE_INSTRUCTION = re.compile(
    r"^\d+[.)]?\s*(?:complete|choose|read|listen|look|match|work|write|"
    r"talk|say|play|circle|answer|fill|put|do|let['’]?s)\b", re.I)
_GRAMMAR_LABEL = re.compile(
    r"^(?:grammar\s+)?(?:present|past|future|modal|modals|"
    r"relative|conditional|passive|reported|article|articles|"
    r"comparative|superlative|imperative|adverb|adverbs|"
    r"preposition|prepositions|tense|tenses|gerund|infinitive|"
    r"question\s+tags|pronouns?|quantifiers?)\b", re.I)


def valid_shared_surface(kind: str, value: str) -> bool:
    """Avoid promoting OCR-labelled instructions into shared grammar concepts.

    Original entities remain linked to their physical Unit/Page evidence;
    this gate controls only shared-literal surface group claims.
    """
    literal = text_surface(value)
    if not 4 <= len(literal) <= 150 or literal in SURFACE_UNSAFE:
        return False
    if not any(c.isalpha() for c in literal):
        return False
    if _SOURCE_INSTRUCTION.match(literal):
        return False
    if kind == "GrammarPoint":
        return bool(_GRAMMAR_LABEL.match(literal))
    if kind == "SentencePattern":
        return (len(literal.split()) >= 3 and bool(
            re.search(r"[.?!]\s*$|\b(?:i|you|we|they|he|she|it|what|"
                      r"when|where|who|how|can|do|does|are|is)\b",
                      literal, re.I)))
    if kind == "VocabularyItem":
        return len(literal.split()) <= 6 and not re.match(r"^\d", literal)
    return False


PRINTED_TITLE_STOPWORDS = frozenset({
    "about","after","again","around","before","between","from","into",
    "with","without","there","their","they","them","this","that","these",
    "those","your","ours","yours","our","and","but","for","the","some",
    "more","much","have","has","had","were","been","being","will","what",
    "when","where","which","who","why","are","was","you","my","at","in",
    "to","on","of","a","an","we","us","it","is","by","as","all","me",
})


def printed_title_keywords(value: str) -> tuple[str, ...]:
    """Literally present words in a verified printed Unit title only.

    OCR concatenations are preserved as one uncertain string, NEVER
    semantically split into guessed words or synonyms.
    """
    raw = unicodedata.normalize("NFKC", str(value or "")).casefold()
    tokens = re.findall(r"[a-z]{4,}", raw)
    return tuple(dict.fromkeys(t for t in tokens
                              if t not in PRINTED_TITLE_STOPWORDS))


def text_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize(
        "NFKC", str(value or "")).casefold())


def text_surface(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(value or ""))
                    .casefold().split()).strip(" \t.!,;:-")


def _source_graph(sha: str, root: Path) -> Graph:
    path = root / sha / "source.ttl"
    state = json.loads((root / sha / "state.json").read_text("utf-8"))
    if (not state.get("shacl_conforms") or
            state.get("source_sha256") != sha or
            state.get("rdf_sha256") != file_sha256(path)):
        raise ValueError("Unvalidated source RDF: " + sha)
    return Graph().parse(path, format="turtle")


def _book_units(source: Graph) -> dict[int, URIRef]:
    result: dict[int, URIRef] = {}
    for u in source.subjects(RDF.type, EX.Unit):
        numbers = list(source.objects(u, EX.unitNumber))
        if len(numbers) != 1:
            continue
        number = int(numbers[0])
        if number in result:
            raise ValueError("Ambiguous RDF Unit number: " + str(number))
        result[number] = u
    return result


def _page_and_block_indexes(source: Graph):
    pages = {}
    blocks = {}
    for page in source.subjects(RDF.type, EX.SourcePage):
        nums = list(source.objects(page, EX.pageNumber))
        if len(nums) != 1 or int(nums[0]) in pages:
            raise ValueError("Duplicate/incomplete SourcePage key")
        pages[int(nums[0])] = page
    for block in source.subjects(RDF.type, EX.SourceBlock):
        ids = list(source.objects(block, EX.sourceBlockId))
        if len(ids) != 1 or str(ids[0]) in blocks:
            raise ValueError("Duplicate/incomplete SourceBlock key")
        located = list(source.objects(block, EX.partOfPage))
        if len(located) != 1 or located[0] not in pages.values():
            raise ValueError("SourceBlock without unique in-book SourcePage")
        blocks[str(ids[0])] = (block, located[0])
    return pages, blocks


def build(
    *, catalogue: dict | None = None,
    datasets: Path = Path("data/datasets"),
    sources: Path = Path("data/rdf/v3/sources"),
    profiles: Path = PROFILE_ROOT,
    lexical_path: Path = LEXICAL,
    schema_path: Path = Path("ontology/education.ttl"),
    shapes_path: Path = Path("ontology/education_shapes.ttl"),
) -> tuple[Graph, dict]:
    catalogue = catalogue or build_collections(datasets_root=datasets)
    books = [(g["grade"], child["volume"], child)
             for g in catalogue["collections"] for child in g["children"]]
    if len(books) != 16 or {g for g, _, _ in books} != set(range(1, 13)):
        raise ValueError("Fail closed: expected precisely 16 official books in 12 grades")
    index = Graph()
    index.bind("ex", EX)
    index.bind("res", RES)
    corpus = RES["GS-CROSS-GRADE-EVIDENCE-INDEX-V1"]
    index.add((corpus, RDF.type, EX.CrossGradeEvidenceIndex))
    index.add((corpus, EX.indexScope, Literal("GlobalSuccess-1-12", datatype=XSD.string)))
    unit_ranges = {}
    unit_refs: dict[tuple[str, int], URIRef] = {}
    title_clusters = defaultdict(list)
    title_keyword_clusters = defaultdict(list)
    content_clusters = defaultdict(list)
    forms_in_unit = defaultdict(set)
    page_unit = {}
    official_sha = set()
    validated_unit_pages = set()
    stats = Counter()
    source_graph_input = []

    for grade, volume, book in books:
        sha = book["source_sha256"]
        if sha in official_sha:
            raise ValueError("Repeated official PDF source SHA")
        official_sha.add(sha)
        keys = validate_disk_dataset(datasets / book["dataset_id"])
        if not keys.complete or keys.sha256 != sha:
            raise ValueError("Incomplete canonical Dataset: " + book["dataset_id"])
        source = _source_graph(sha, sources)
        source_graph_input.append((sha, file_sha256(sources / sha / "source.ttl")))
        pages, blocks = _page_and_block_indexes(source)
        if len(pages) != len(keys.seen_pages) or len(blocks) != len(keys.seen_blocks):
            raise ValueError("RDF and Dataset source page/block count mismatch: " + sha)
        grade_uri = RES[f"GS-G{grade}"]
        book_uri = RES[f"GS-G{grade}-B{volume}"]
        if ((grade_uri, RDF.type, EX.Grade) not in source or
                (book_uri, RDF.type, EX.Book) not in source):
            raise ValueError("Book or grade URI missing from authoritative source graph")

        index.add((corpus, EX.indexIncludesGrade, grade_uri))
        index.add((corpus, EX.indexIncludesBook, book_uri))
        index.add((book_uri, EX.indexInGrade, grade_uri))
        index.add((book_uri, EX.indexSourceGraph, URIRef("urn:alphamini:kb-v3:source:" + sha)))
        stats["books"] += 1
        stats["source_pages"] += len(pages)
        stats["source_blocks"] += len(blocks)
        for page, uri in pages.items():
            # Every SourceBlock is structurally reachable through its original
            # ex:partOfPage. The page->book index covers ALL source text,
            # including front matter/reviews without assigning fake Units.
            index.add((uri, EX.indexInBook, book_uri))
            index.add((uri, EX.indexInGrade, grade_uri))
        for bid, (block_uri, parent_page) in blocks.items():
            index.add((parent_page, EX.indexHasSourceBlock, block_uri))

        rdf_units = _book_units(source)
        profile_dir = profiles / sha
        verified = {}
        for path in sorted(profile_dir.glob("unit-*.json")):
            profile = json.loads(path.read_text("utf-8"))
            number = int(profile["unit"])
            if (profile["source_graph"] != "urn:alphamini:kb-v3:source:" + sha
                    or int(profile["grade"]) != grade
                    or int(profile["volume"]) != volume
                    or not profile.get("title")
                    or len(profile.get("content_sha256") or "") != 64):
                raise ValueError("Unbound or incomplete Unit profile " + str(path))
            if number in verified:
                raise ValueError("Duplicate Unit source profile: " + str(path))
            u = rdf_units.get(number)
            if u is None:
                raise ValueError("Missing RDF Unit for " + str(path))
            if ((u, EX.partOfBook, book_uri) not in source or
                    (u, EX.partOfGrade, grade_uri) not in source):
                raise ValueError("Unit book/grade FK mismatch: " + str(path))
            coverage = profile["pdf_pages"]
            start = int(coverage["start"])
            # last_with_text is a bounded source span (unlike 99999 stop marker)
            end = min(int(coverage["exclusive_end"]),
                      int(coverage["last_with_text"]) + 1)
            if start >= end or start not in pages:
                raise ValueError("Invalid physical Unit source boundaries: " + str(path))
            if grade >= 6:
                if (u, EX.unitContentStatus, Literal("VERIFIED_CHAPTER",
                        datatype=XSD.string)) not in source:
                    raise ValueError("Unverified upper-grade chapter: " + str(path))
                title_blocks = list(source.objects(u, EX.unitTitleSourceBlock))
                if len(title_blocks) != 1 or (
                    title_blocks[0], EX.partOfPage, pages[start]
                ) not in source:
                    raise ValueError("Upper-grade Unit title not source anchored")
            else:
                if pages[start] not in set(source.objects(u, EX.sourcePage)):
                    # Some legacy RDF Unit sourcePage is an OCR-damaged
                    # Review/footer (Grade 4 Unit 8: RDF points to p76).
                    # A separate PDF chapter opener can override it ONLY
                    # when the actual printed heading exactly reproduces
                    # the profile title and the same page begins a Lesson.
                    data = json.loads((datasets / book["dataset_id"] /
                                       "dataset.json").read_text("utf8"))
                    physical = next((p for p in data["pages"]
                                     if int(p["page_number"]) == start), None)
                    if physical is None:
                        raise ValueError("Primary Unit source PDF page missing")
                    fragments = [str(b.get("normalized_text") or "").strip()
                                 for b in physical["blocks"][:8]]
                    has_unit = any(text_key(x) == "unit" for x in fragments[:2])
                    boundary = next((i for i, x in enumerate(fragments)
                                     if text_key(x).startswith("lesson")), 0)
                    header = [x for x in fragments[:boundary]
                              if x and text_key(x) != "unit"
                              and not x.strip().isdigit()]
                    candidates = {"".join(text_key(x) for x in header)}
                    if not (has_unit and boundary >= 2 and
                            text_key(profile["title"]) in candidates):
                        raise ValueError(
                            "Primary Unit start mismatch without independent "
                            "printed PDF title/Lesson evidence: " + str(path))
                    stats["legacy_rdf_unit_start_repairs_with_pdf_proof"] += 1
            if (sha, number) in unit_refs:
                raise ValueError("Duplicate SHA+Unit")
            unit_refs[(sha, number)] = u
            verified[number] = (start, end, u)
            index.add((corpus, EX.indexIncludesUnit, u))
            index.add((u, EX.indexInGrade, grade_uri))
            index.add((u, EX.indexInBook, book_uri))
            index.add((u, EX.indexSourceGraph, URIRef("urn:alphamini:kb-v3:source:" + sha)))
            index.add((u, EX.indexUnitStartPage, pages[start]))
            index.add((u, EX.indexObservedUnitTitle, Literal(profile["title"])))
            title_key = text_key(profile["title"])
            if len(title_key) >= 4:
                code = sha256(title_key.encode("utf8")).hexdigest()[:32]
                title = RES[f"GS-PRINTED-TITLE-FORM-{code}"]
                index.add((title, RDF.type, EX.PrintedUnitTitleForm))
                index.add((title, EX.normalizedPrintedTitle, Literal(title_key)))
                index.add((title, EX.titleFormInUnit, u))
                index.add((u, EX.hasPrintedTitleForm, title))
                title_clusters[title_key].append((grade, u))
            # Printed shared topic keywords are lexical candidate links,
            # not a claim of equivalent curriculum outcomes or prerequisite.
            # Keep every token connected to the exact source-backed Unit title.
            for token in printed_title_keywords(profile["title"]):
                code = sha256(token.encode("utf8")).hexdigest()[:32]
                keyword = RES["GS-PRINTED-TITLE-KEYWORD-" + code]
                index.add((keyword, RDF.type, EX.PrintedTitleKeywordForm))
                index.add((keyword, EX.normalizedTitleKeyword, Literal(token)))
                index.add((keyword, EX.titleKeywordInUnit, u))
                index.add((u, EX.hasPrintedTitleKeyword, keyword))
                title_keyword_clusters[token].append((grade, u))
            for page_num in range(start, end):
                if page_num not in pages:
                    raise ValueError("Missing RDF page within Unit span")
                if (sha, page_num) in page_unit:
                    raise ValueError("Overlapping physical Unit range in book")
                page_unit[sha, page_num] = u
                validated_unit_pages.add((sha, page_num))
                index.add((pages[page_num], EX.indexInUnit, u))
                stats["unit_pages"] += 1
            stats["units"] += 1
        if (grade in (1, 2) and len(verified) != 16) or (
                grade in (3, 4, 5, 10, 11, 12) and len(verified) != 10) or (
                grade in (7, 8, 9) and len(verified) != 12) or (
                grade == 6 and len(verified) != 6):
            raise ValueError(f"Incomplete verified Unit catalogue for grade {grade} volume {volume}")

        # Indexed sequencing is book order, NOT curriculum prerequisite.
        for left, right in zip(sorted(verified), sorted(verified)[1:]):
            index.add((verified[left][2], EX.nextPrintedUnit, verified[right][2]))

        for subject in source.subjects(RDF.type, EX.UnitSection):
            kinds = list(source.objects(subject, EX.sectionKind))
            parent_units = list(source.objects(subject, EX.partOfUnit))
            pages_ = list(source.objects(subject, EX.sourcePage))
            block_ = list(source.objects(subject, EX.sourceBlock))
            if (len(kinds) != 1 or len(parent_units) != 1
                    or len(pages_) != 1 or len(block_) != 1
                    or parent_units[0] not in [row[2] for row in verified.values()]
                    or (block_[0], EX.partOfPage, pages_[0]) not in source):
                raise ValueError("UnitSection has inconsistent SourceBlock/Page FK")
            kind = str(kinds[0]).strip().lower()
            k = RES["GS-SECTION-KIND-" + sha256(kind.encode("utf8")).hexdigest()[:24]]
            index.add((k, RDF.type, EX.CrossGradeSectionKind))
            index.add((k, EX.normalizedSectionKind, Literal(kind)))
            index.add((subject, EX.hasIndexedSectionKind, k))
            index.add((k, EX.hasSourceUnitSection, subject))
            stats["unit_sections"] += 1

        # Relate original typed curricular content to correct, unambiguous
        # physical source-page range without guessing thematic equivalence.
        for name in CONTENT_CLASSES:
            cls = EX[name]
            for entity in source.subjects(RDF.type, cls):
                source_pages = list(source.objects(entity, EX.sourcePage))
                if len(source_pages) != 1:
                    stats["typed_evidence_without_unique_page"] += 1
                    continue
                page_num = next(
                    (n for n, pg in pages.items() if pg == source_pages[0]), None)
                if page_num is None:
                    raise ValueError("Content entity points outside its source PDF")
                unit = page_unit.get((sha, page_num))
                if unit is None:
                    stats["typed_evidence_outside_unit"] += 1
                    continue
                # A legacy Content URI may be reused in several PDFs. Never
                # assert entity -> Unit directly: that would merge different
                # grades into a shared (unscoped) historical identifier.
                # Reify source SHA + physical page + typed entity + kind.
                scoped_id = sha256((
                    sha + "|" + str(source_pages[0]) + "|" +
                    str(entity) + "|" + name
                ).encode("utf8")).hexdigest()[:32]
                scoped = RES["GS-CROSS-GRADE-TYPED-CONTENT-" + scoped_id]
                index.add((scoped, RDF.type, EX.CrossGradeTypedContentOccurrence))
                index.add((scoped, EX.evidenceOfTypedSourceEntity, entity))
                index.add((scoped, EX.indexSourceGraph,
                           URIRef("urn:alphamini:kb-v3:source:" + sha)))
                index.add((scoped, EX.evidenceSourcePage, source_pages[0]))
                index.add((scoped, EX.indexContentInUnit, unit))
                index.add((scoped, EX.indexContentKind, Literal(name)))
                source_blocks = list(source.objects(entity, EX.sourceBlock))
                if (len(source_blocks) == 1 and
                    (source_blocks[0], EX.partOfPage, source_pages[0]) in source):
                    index.add((scoped, EX.evidenceSourceBlock, source_blocks[0]))
                stats["typed_content_links"] += 1
                if name in SURFACE_CLASSES:
                    label = next(source.objects(entity, EX.labelEn),None)
                    if label is None:
                        continue
                    normalized = text_surface(str(label))
                    if valid_shared_surface(name, normalized):
                        proof = list(source.objects(entity, EX.sourceBlock))
                        if (len(proof) == 1
                                and (proof[0], EX.partOfPage, source_pages[0])
                                in source):
                            content_clusters[(name, normalized)].append(
                                (grade, entity, unit, sha, page_num,
                                 source_pages[0], proof[0]))

    # Single curriculum progression: book sequences and grade sequences.
    for grade in range(1, 12):
        index.add((RES[f"GS-G{grade}"], EX.nextCurriculumGrade, RES[f"GS-G{grade+1}"]))
    for grade in (3, 4, 5, 6):
        index.add((RES[f"GS-G{grade}-B1"], EX.nextPublishedBook,
                   RES[f"GS-G{grade}-B2"]))
    # Unit progression across volumes, numbers only where source-verified.
    for grade in (3, 4, 5, 6):
        ordered = []
        for g, v, child in books:
            if g != grade:
                continue
            ordered += [(num, uri) for (sha, num), uri in unit_refs.items()
                        if sha == child["source_sha256"]]
        ordered.sort()
        for (na, a), (nb, b) in zip(ordered, ordered[1:]):
            if nb == na + 1:
                index.add((a, EX.nextPrintedUnit, b))

    # Surface-form groupings only: a repeated printed title does NOT
    # certify that both Units teach the same semantic concept.
    shared_title = sum(len({g for g, _ in occ}) > 1
                       for occ in title_clusters.values())
    stats["shared_title_forms_across_grades"] = shared_title
    stats["shared_printed_title_keywords_across_grades"] = sum(
        len({g for g, _ in occ}) > 1
        for occ in title_keyword_clusters.values())
    for (kind, label), evidence in content_clusters.items():
        if len({grade for grade, *_ in evidence}) < 2:
            continue
        uid = sha256((kind + "|" + label).encode("utf8")).hexdigest()[:32]
        surface = RES["GS-PRINTED-CONTENT-FORM-" + uid]
        index.add((surface, RDF.type, EX.CrossGradeContentSurface))
        index.add((surface, EX.normalizedEvidenceSurface, Literal(label)))
        index.add((surface, EX.indexContentKind, Literal(kind)))
        for grade, entity, unit, sha, pn, page_uri, source_block in evidence:
            # Legacy primary vocab/grammar entities can reuse one global URI
            # across DISTINCT source PDFs. Never equate those scoped facts.
            # Reify (physical SHA, SourceBlock, typed entity) per occurrence.
            proof_id = sha256((sha + "|" + str(source_block) + "|" +
                               kind).encode("utf8")).hexdigest()[:32]
            proof = RES["GS-CROSS-GRADE-TEXT-EVIDENCE-" + proof_id]
            index.add((proof, RDF.type, EX.CrossGradeContentEvidence))
            index.add((proof, EX.evidenceOfTypedSourceEntity, entity))
            index.add((proof, EX.indexSourceGraph, URIRef(
                "urn:alphamini:kb-v3:source:" + sha)))
            index.add((proof, EX.evidenceSourceBlock, source_block))
            index.add((proof, EX.evidenceSourcePage, page_uri))
            index.add((proof, EX.indexContentInUnit, unit))
            index.add((surface, EX.hasVerbatimSourceEvidence, proof))
            index.add((unit, EX.hasSharedPrintedContentForm, surface))
        stats["shared_content_surfaces"] += 1

    lexical_state = json.loads((lexical_path.parent/"state.json").read_text("utf8"))
    if (lexical_state.get("source_datasets") != 16 or
            lexical_state.get("rdf_sha256") != file_sha256(lexical_path)
            or lexical_state.get("shacl_conforms") is not True):
        raise ValueError("Unverified or stale 16-source LexicalForm graph")
    lexical = Graph().parse(lexical_path, format="turtle")
    sha_by_dataset = {
        RES["GS-SOURCE-DATASET-" + sha]: sha for sha in official_sha
    }
    for e in lexical.subjects(RDF.type, EX.LexicalEvidence):
        dataset = list(lexical.objects(e, EX.inSourceDataset))
        page = list(lexical.objects(e, EX.lexicalEvidenceSourcePage))
        block = list(lexical.objects(e, EX.sourceBlock))
        forms = list(lexical.objects(e, EX.evidenceOfLexicalForm))
        if (len(dataset) != 1 or dataset[0] not in sha_by_dataset or
                len(page) != 1 or len(block) != 1 or len(forms) != 1):
            raise ValueError("Missing lexical reference key")
        sha = sha_by_dataset[dataset[0]]
        # Literal dataset identity + actual SourcePage in its source PDF
        source_page = re.search(r":page:(\d+)\Z", str(page[0]))
        if not source_page:
            raise ValueError("LexicalEvidence page identity not canonical")
        unit = page_unit.get((sha, int(source_page.group(1))))
        if unit is not None:
            index.add((e, EX.indexLexicalEvidenceInUnit, unit))
            index.add((unit, EX.indexHasLexicalForm, forms[0]))
            forms_in_unit[forms[0]].add(unit)
            stats["lexical_unit_evidences"] += 1
        else:
            stats["lexical_evidence_outside_unit"] += 1
    for form, units in forms_in_unit.items():
        # A form may occur in many Units; this is spelling-based,
        # never inferred semantic equivalence or synonymy.
        if len({int(str(next(index.objects(u, EX.indexInGrade))).split("GS-G")[-1])
                for u in units}) > 1:
            stats["lexical_forms_in_multiple_grades"] += 1
    if any(str(p).endswith("sameAs") for _, p, _ in index):
        raise ValueError("Forbidden guessed owl:sameAs identity")
    # Publish the schema beside the cross-grade instances, without mutating
    # 16 historical source graphs or changing the source SHACL fingerprint.
    from src.ontology.loader import read_cross_grade_fragment
    index += Graph().parse(
        data=read_cross_grade_fragment(schema_path, "CROSS_GRADE_TBOX"),
        format="turtle",
    )
    from src.ontology.shacl_validator import validate_graph
    shapes = Graph().parse(
        data=read_cross_grade_fragment(shapes_path, "CROSS_GRADE_SHACL"),
        format="turtle",
    )
    check = validate_graph(index, shapes_graph=shapes)
    if not check.conforms:
        raise ValueError("Cross-grade SHACL violated: " + check.violations_text[:1600])

    report = {
        "status": "SOURCE_GROUNDED_CROSS_GRADE_INDEX_READY_NOT_PUBLISHED",
        "graph_uri": URI,
        "source_sha_inventory": sorted(official_sha),
        "source_graph_sha256": dict(source_graph_input),
        "lexical_graph_sha256": file_sha256(lexical_path),
        "schema_sha256": file_sha256(schema_path),
        "shapes_sha256": file_sha256(shapes_path),
        "triple_count": len(index),
        "grade_count": 12,
        "counts": dict(stats),
        "title_forms": len(title_clusters),
        "title_keyword_forms": len(title_keyword_clusters),
        "curriculum_semantics": (
            "Grade/book/Unit sequencing, printed form co-occurrence and source "
            "content type are verified; no prerequisite, synonym or WordSense claimed."
        ),
        "manual_semantic_approval_complete": False,
        "shacl_conforms": True,
    }
    if stats["units"] != 170 or stats["source_blocks"] != 89088 or stats["source_pages"] != 1624:
        raise ValueError("Full official source/Unit coverage failed: " + str(dict(stats)))
    if stats["unit_sections"] != 1429:
        raise ValueError("Upper-grade Section coverage declined")
    if (stats["lexical_unit_evidences"] + stats["lexical_evidence_outside_unit"]
            != lexical_state["lexical_evidence_occurrences"]):
        raise ValueError("Lexical index evidence coverage is incomplete")
    return index, report


def persist(index: Graph, report: dict, path: Path = ROOT) -> dict:
    path.mkdir(parents=True, exist_ok=True)
    target = path / "cross_grade_links.ttl"
    pending = path / "cross_grade_links.pending"
    index.serialize(destination=pending, format="turtle")
    pending.replace(target)
    report = dict(report, rdf_sha256=file_sha256(target))
    t = path / "state.json.pending"
    t.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    t.replace(path / "state.json")
    return report
