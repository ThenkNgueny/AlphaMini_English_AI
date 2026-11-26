"""Source-grounded lesson knowledge for vocabulary/IPA/patterns/grammar.

This graph is an evidence overlay, NOT a reviewed semantic/WordSense ontology.
- Reuses exact SourceBlock, LexicalEvidence and LexicalForm URIs, never clones
  source PDFs, OCR rows, named source graphs or the lexical form graph.
- Reconstructs Wordlist columns ONLY where their exact RDF SourceBlocks match.
- Exposes raw OCR IPA and Vietnamese meaning as *unreviewed source OCR*,
  never as corrected dictionary facts or reviewed WordSense.
- Sentence-pattern and grammar excerpts are literal book text, not inferred
  grammar rules. Source content-type classifications remain provenance.
- All URI keys are physical PDF SHA + immutable source block IDs.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Mapping

from rdflib import Graph, Literal, OWL, RDF, RDFS, URIRef, Namespace
from rdflib.namespace import XSD

from src.question_answering.source_glossary_v3 import glossary_rows_for_term
from src.mapping.corpus_lexical_links_v3 import normalize_form

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")
GRAPH_URI = "urn:alphamini:kb-v3:lesson-source-knowledge"
SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
EVIDENCE_TYPES = {
    "sentence_pattern": EX.SourceSentencePatternEvidence,
    "grammar": EX.SourceGrammarExcerptEvidence,
    "exercise": EX.SourceExerciseEvidence,
    "instruction": EX.SourceActivityInstructionEvidence,
}
CLASS_DOCUMENTATION = {
    "SourceVocabularyOccurrence": "Source-backed lexical occurrence, not a WordSense.",
    "SourceWordlistEntry": "An OCR Wordlist table row linking its original field cells.",
    "SourcePronunciationEvidence": "Original Wordlist IPA OCR cell, NOT reviewed pronunciation.",
    "SourceSentencePatternEvidence": "SourceBlock classified as a pattern; not a verified grammar rule.",
    "SourceGrammarExcerptEvidence": "SourceBlock classified as grammar; not a verified grammar rule.",
    "SourceExerciseEvidence": "Printed exercise SourceBlock; not a reviewed solution or answer key.",
    "SourceActivityInstructionEvidence": "Activity prompt/direction SourceBlock; OCR provenance only.",
    "SourceReviewSectionEvidence": "Printed Review/Self-check/Fun time heading; not a formal exam.",
    "SourceTestSectionEvidence": "Printed test/assessment heading only when explicitly in source.",
}
PROPERTIES = {
    "sourceWordlistHeadwordOCR": "Unchanged OCR of the printed Wordlist headword.",
    "sourceIPAOriginalOCR": "Unchanged OCR from the Wordlist pronunciation cell.",
    "sourceMeaningVietnameseOCR": "Unchanged OCR from the Wordlist Vietnamese column.",
    "headwordSourceBlock": "Original SHA-addressed Wordlist headword SourceBlock.",
    "pronunciationSourceBlock": "Original SHA-addressed IPA cell SourceBlock.",
    "meaningSourceBlock": "Original SHA-addressed Vietnamese cell SourceBlock.",
    "unitLabelOCR": "OCR unit indicator; not an inferred Unit identity.",
    "sourceWrittenPOSHint": "Part of speech explicitly shown in the Wordlist headword; not reviewed WordSense.",
    "hasSourcePronunciationEvidence": "Evidence-only relationship to an IPA OCR cell.",
    "hasMatchingLexicalEvidence": "Identical source headword block and normalized written form, not a sense equivalence.",
    "sourceExcerptText": "Verbatim source OCR of the grammar, pattern, exercise, or review SourceBlock.",
    "sourceActivityKind": "Exact type of printed exercise/instruction/review/test evidence.",
    "evidenceReviewLevel": "SOURCE_OCR_UNREVIEWED; not human Gold or sense approval.",
    "sourceBookGrade": "Registered grade of the physical PDF SHA.",
    "sourceBookVolume": "Registered volume of the physical PDF SHA.",
    "sourcePageNumber": "Page number in the original PDF.",
    "fromWordlistRow": "Reverse link from an IPA evidence cell to the Wordlist row.",
}
POS_PATTERN = re.compile(r"\((n|v|adj|adv|prep|pron|det|conj|pl)\)\s*$", re.I)
REVIEW = Literal("SOURCE_OCR_UNREVIEWED")
# Only source-printed section titles; never infer a formal test from Review.
_REVIEW_HEADING = re.compile(
    r"\s*(?:review\s*\d{0,2}|self[- ]check|fun\s*time\s*\d{0,2}|"
    r"extension\s+activities|revision)\s*", re.I,
)
_TEST_HEADING = re.compile(
    r"\s*(?:test|progress\s+test|assessment|quiz)(?:\s*\d{1,2})?\s*", re.I,
)
_PROMPT_HEADING = re.compile(
    r"\s*(?:listen|read|look|write|match|circle|tick|ask|answer|"
    r"complete|choose|fill|point|say|speak|play|draw|colour|color|"
    r"let['’]?s)\b.{0,95}", re.I,
)


def _coursework_kind(block: dict, page: int) -> tuple[URIRef, str] | None:
    kind = str(block.get("content_type") or "")
    label = str(block.get("normalized_text") or "").strip()
    if kind in ("exercise", "instruction"):
        return EVIDENCE_TYPES[kind], kind
    if page <= 6 or not label:
        return None
    if kind in ("heading", "needs_review") and _REVIEW_HEADING.fullmatch(label):
        return EX.SourceReviewSectionEvidence, "review"
    if kind == "heading" and _TEST_HEADING.fullmatch(label):
        return EX.SourceTestSectionEvidence, "test"
    if kind in ("heading", "other") and _PROMPT_HEADING.fullmatch(label):
        # OCR sometimes calls a printed 'Read and match.' heading 'other'.
        # Treat as a source prompt candidate only; never a solved exercise.
        return EX.SourceActivityInstructionEvidence, "instruction"
    return None


_LESSON_SHAPES = """
@prefix ex: <https://alphamini.edu.vn/ontology#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .

ex:SourceWordlistEntryShape a sh:NodeShape ;
    sh:targetClass ex:SourceWordlistEntry ;
    sh:property [ sh:path ex:sourceWordlistHeadwordOCR ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:headwordSourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:hasSourcePronunciationEvidence ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype <http://www.w3.org/2001/XMLSchema#integer> ] ;
    sh:property [ sh:path ex:inSourceDataset ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourcePronunciationEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourcePronunciationEvidence ;
    sh:property [ sh:path ex:sourceIPAOriginalOCR ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:pronunciationSourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:fromWordlistRow ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceVocabularyOccurrenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceVocabularyOccurrence ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceBookGrade ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceBookVolume ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceSentencePatternEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceSentencePatternEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceGrammarExcerptEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceGrammarExcerptEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceExerciseEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceExerciseEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceActivityKind ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "exercise" ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceActivityInstructionEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceActivityInstructionEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceActivityKind ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "instruction" ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceReviewSectionEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceReviewSectionEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceActivityKind ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "review" ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .

ex:SourceTestSectionEvidenceShape a sh:NodeShape ;
    sh:targetClass ex:SourceTestSectionEvidence ;
    sh:property [ sh:path ex:sourceBlock ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
    sh:property [ sh:path ex:sourceExcerptText ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:sourceActivityKind ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "test" ] ;
    sh:property [ sh:path ex:sourcePageNumber ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path ex:evidenceReviewLevel ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "SOURCE_OCR_UNREVIEWED" ] .
"""


def verify_lesson_shacl(graph: Graph) -> dict:
    """Validate evidence graph shapes without modifying any existing ontology."""
    from pyshacl import validate
    shapes = Graph().parse(data=_LESSON_SHAPES, format="turtle")
    conforms, _, report = validate(
        graph, shacl_graph=shapes, inference="none",
        abort_on_first=False, advanced=False,
    )
    if not conforms:
        raise ValueError("Source lesson evidence SHACL FAILED: " + str(report)[:1400])
    return {
        "shacl_conforms": True,
        "validated_node_shapes": 9,
    }


def _add_schema(g: Graph) -> None:
    for name, meaning in CLASS_DOCUMENTATION.items():
        cls = EX[name]
        g.add((cls, RDF.type, OWL.Class))
        g.add((cls, RDFS.label, Literal(name)))
        g.add((cls, RDFS.comment, Literal(meaning)))
    for name, meaning in PROPERTIES.items():
        prop = EX[name]
        g.add((prop, RDF.type, RDF.Property))
        g.add((prop, RDFS.comment, Literal(meaning)))


def _block_index(source: Graph, *, sha: str) -> dict[str, tuple[URIRef, URIRef, str, str]]:
    index = {}
    for uri in source.subjects(RDF.type, EX.SourceBlock):
        ids = list(source.objects(uri, EX.sourceBlockId))
        labels = list(source.objects(uri, EX.labelEn))
        pages = list(source.objects(uri, EX.partOfPage))
        kinds = list(source.objects(uri, EX.sourceContentType))
        if len(ids) != 1 or len(labels) != 1 or len(pages) != 1 or len(kinds) != 1:
            raise ValueError("SourceBlock evidence lacks unique keys")
        bid, label, page, kind = str(ids[0]), str(labels[0]), pages[0], str(kinds[0])
        if bid in index or not str(uri).startswith("urn:alphamini:source:" + sha[:16] + ":"):
            raise ValueError("Duplicate/unscoped SourceBlock identifier")
        if (page, RDF.type, EX.SourcePage) not in source:
            raise ValueError("SourceBlock references nonexistent SourcePage")
        index[bid] = (uri, page, label, kind)
    return index


def _verified_node(index: dict, bid: str, text: str, *, page_uri: URIRef):
    found = index.get(bid)
    if found is None or found[1] != page_uri or found[2] != text:
        raise ValueError("SourceBlock label/page does not match exact RDF: " + bid)
    return found[0]


def build(
    *,
    datasets: Mapping[str, dict],
    sources: Mapping[str, Graph],
    lexical: Graph,
    books: Mapping[str, tuple[int, int]],
) -> tuple[Graph, dict]:
    """All inputs must first be independently source SHA/SHACL-validated."""
    if set(datasets) != set(sources) or set(datasets) != set(books) or len(datasets) != 8:
        raise ValueError("Require exact eight physical PDF SHA Dataset/source pairs")
    graph = Graph()
    graph.bind("ex", EX)
    graph.bind("res", RES)
    _add_schema(graph)
    summary = Counter()
    summary["source_pdfs"] = len(datasets)
    # LexicalEvidence is not a WordSense and is already keyed in the v3 graph.
    # Add source-page/grade evidence to the SAME URI, not another vocabulary ID.
    by_block: dict[tuple[str, URIRef], list[tuple[URIRef, str]]] = defaultdict(list)
    for e in set(lexical.subjects(RDF.type, EX.LexicalEvidence)):
        src = list(lexical.objects(e, EX.inSourceDataset))
        blocks = list(lexical.objects(e, EX.sourceBlock))
        labels = list(lexical.objects(e, RDFS.label))
        form_uri = list(lexical.objects(e, EX.evidenceOfLexicalForm))
        if not (len(src) == len(blocks) == len(labels) == len(form_uri) == 1):
            raise ValueError("Unverifiable lexical evidence foreign keys")
        dataset_uri, block, label, form = src[0], blocks[0], str(labels[0]), form_uri[0]
        sha = str(dataset_uri).removeprefix(str(RES) + "GS-SOURCE-DATASET-")
        if sha not in datasets:
            raise ValueError("Lexical evidence references unregistered physical PDF")
        if ((form, RDF.type, EX.LexicalForm) not in lexical
                or (form, EX.hasLexicalEvidence, e) not in lexical):
            raise ValueError("LexicalEvidence has no reverse form FK")
        by_block[(sha, block)].append((e, normalize_form(label)))

    seen_ipa_cells = set()
    for sha, dataset in sorted(datasets.items()):
        grade, volume = books[sha]
        if dataset.get("source_sha256") != sha or dataset.get("dataset_id") != "ds-" + sha[:16]:
            raise ValueError("Physical Dataset has incorrect SHA identity")
        idx = _block_index(sources[sha], sha=sha)
        page_map = {
            int(n[0]): p for p in sources[sha].subjects(RDF.type, EX.SourcePage)
            if (n := list(sources[sha].objects(p, EX.pageNumber))) and len(n) == 1
        }
        all_blocks = sum(len(p["blocks"]) for p in dataset["pages"])
        if all_blocks != len(idx):
            raise ValueError("Dataset/RDF SourceBlock count mismatch")
        for page in dataset["pages"]:
            num = int(page["page_number"])
            page_uri = page_map.get(num)
            if page_uri is None:
                raise ValueError("Dataset physical SourcePage missing")
            for block in page["blocks"]:
                bid = str(block["block_id"])
                text = str(block.get("normalized_text") or "")
                source_block = _verified_node(idx, bid, text, page_uri=page_uri)
                kind = block.get("content_type")
                coursework = _coursework_kind(block, num)
                if kind in EVIDENCE_TYPES:
                    evidence_type = EVIDENCE_TYPES[kind]
                    summary_kind = kind
                elif coursework is not None:
                    evidence_type, summary_kind = coursework
                else:
                    continue
                statement = RES[
                    "GS-SOURCE-LESSON-" + hashlib.sha256(
                        (sha + "|" + bid + "|" + kind).encode("utf-8")
                    ).hexdigest()[:32]
                ]
                graph.add((statement, RDF.type, evidence_type))
                graph.add((statement, EX.sourceBlock, source_block))
                graph.add((statement, EX.inSourceDataset, RES["GS-SOURCE-DATASET-" + sha]))
                graph.add((statement, EX.sourcePageNumber, Literal(num, datatype=XSD.integer)))
                graph.add((statement, EX.sourceBookGrade, Literal(grade, datatype=XSD.integer)))
                graph.add((statement, EX.sourceBookVolume, Literal(volume, datatype=XSD.integer)))
                graph.add((statement, EX.sourceExcerptText, Literal(text)))
                graph.add((statement, EX.evidenceReviewLevel, REVIEW))
                if coursework is not None:
                    graph.add((statement, EX.sourceActivityKind, Literal(coursework[1])))
                summary[summary_kind + "_excerpts"] += 1
                if not text.strip():
                    summary["empty_excerpts_needing_review"] += 1

        # Every lexical evidence is linked to original typed SourceBlock.
        for (source_sha, block), evidence_list in by_block.items():
            if source_sha != sha:
                continue
            if (block, RDF.type, EX.SourceBlock) not in sources[sha]:
                raise ValueError("Dangling lexical source block")
            page_uris = list(sources[sha].objects(block, EX.partOfPage))
            if len(page_uris) != 1:
                raise ValueError("Ambiguous lexical source page")
            nums = list(sources[sha].objects(page_uris[0], EX.pageNumber))
            if len(nums) != 1:
                raise ValueError("Lexical source page number missing")
            for evidence, normalized in evidence_list:
                graph.add((evidence, RDF.type, EX.SourceVocabularyOccurrence))
                graph.add((evidence, EX.sourcePageNumber, nums[0]))
                graph.add((evidence, EX.sourceBookGrade, Literal(grade, datatype=XSD.integer)))
                graph.add((evidence, EX.sourceBookVolume, Literal(volume, datatype=XSD.integer)))
                graph.add((evidence, EX.evidenceReviewLevel, REVIEW))
                summary["vocabulary_occurrences"] += 1

        # A row is tentative until its SAME-PAGE and field-cell exact-RDF
        # provenance is verified. The value may still be a damaged OCR read.
        rows = glossary_rows_for_term(dataset, None, grade=grade, volume=volume)
        for row in rows:
            if row.source_sha256 != sha:
                raise ValueError("Wordlist row from incorrect physical PDF")
            page_uri = page_map[row.page]
            fields = {}
            for role, block_id, text in row.parts:
                if role in fields:
                    raise ValueError("Two cells for one Wordlist field")
                fields[role] = (block_id, text, _verified_node(idx, block_id, text, page_uri=page_uri))
            if "headword" not in fields or "pronunciation" not in fields:
                raise ValueError("Wordlist row lacks its source headword/IPA")
            ipa_key = (sha, row.page, fields["pronunciation"][0])
            if ipa_key in seen_ipa_cells:
                # Distinct table rows may falsely pair the same phonetic
                # column due OCR bbox drift: fail closed, never copy IPA.
                summary["ambiguous_ipa_candidates_omitted"] += 1
                continue
            seen_ipa_cells.add(ipa_key)
            head = fields["headword"]
            ipa = fields["pronunciation"]
            key = hashlib.sha256(
                (sha + "|" + head[0] + "|" + ipa[0]).encode("utf-8")
            ).hexdigest()[:32]
            item = RES["GS-SOURCE-WORDLIST-ROW-" + key]
            pronunciation = RES["GS-SOURCE-IPA-EVIDENCE-" + key]
            graph.add((item, RDF.type, EX.SourceWordlistEntry))
            graph.add((item, EX.sourceWordlistHeadwordOCR, Literal(row.word)))
            graph.add((item, EX.headwordSourceBlock, head[2]))
            graph.add((item, EX.sourceBlock, head[2]))
            graph.add((item, EX.inSourceDataset, RES["GS-SOURCE-DATASET-" + sha]))
            graph.add((item, EX.sourcePageNumber, Literal(row.page, datatype=XSD.integer)))
            graph.add((item, EX.sourceBookGrade, Literal(grade, datatype=XSD.integer)))
            graph.add((item, EX.sourceBookVolume, Literal(volume, datatype=XSD.integer)))
            graph.add((item, EX.evidenceReviewLevel, REVIEW))
            graph.add((item, EX.hasSourcePronunciationEvidence, pronunciation))
            graph.add((pronunciation, RDF.type, EX.SourcePronunciationEvidence))
            graph.add((pronunciation, EX.sourceIPAOriginalOCR, Literal(row.ipa_ocr)))
            graph.add((pronunciation, EX.pronunciationSourceBlock, ipa[2]))
            graph.add((pronunciation, EX.sourceBlock, ipa[2]))
            graph.add((pronunciation, EX.inSourceDataset, RES["GS-SOURCE-DATASET-" + sha]))
            graph.add((pronunciation, EX.fromWordlistRow, item))
            graph.add((pronunciation, EX.evidenceReviewLevel, REVIEW))
            if "meaning" in fields:
                graph.add((item, EX.sourceMeaningVietnameseOCR, Literal(row.meaning_ocr)))
                graph.add((item, EX.meaningSourceBlock, fields["meaning"][2]))
                summary["wordlist_rows_with_vi_ocr"] += 1
            if "unit" in fields:
                graph.add((item, EX.unitLabelOCR, Literal(row.unit_text)))
            hint = POS_PATTERN.search(row.word)
            if hint:
                graph.add((item, EX.sourceWrittenPOSHint, Literal(hint.group(1).lower())))
                summary["wordlist_pos_hints"] += 1
            # Strict SAME SourceBlock and SAME written representation.
            # No meaning/IPA/sense equivalence asserted.
            for evidence, normalized in by_block.get((sha, head[2]), ()):
                if normalize_form(row.word) == normalized:
                    graph.add((item, EX.hasMatchingLexicalEvidence, evidence))
                    summary["wordlist_lexical_links"] += 1
            summary["wordlist_rows"] += 1
    if summary["vocabulary_occurrences"] != sum(
        1 for _ in lexical.subjects(RDF.type, EX.LexicalEvidence)
    ):
        raise ValueError("Incomplete v3 vocabulary coverage")
    if any(graph.triples((None, OWL.sameAs, None))) or any(
        graph.triples((None, RDF.type, EX.WordSense))
    ):
        raise ValueError("Unreviewed source evidence must never become WordSense or owl:sameAs")
    result = dict(summary)
    result.update(verify_lesson_shacl(graph))
    return graph, result
