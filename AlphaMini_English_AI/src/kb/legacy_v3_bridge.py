"""Evidence-only bridge between legacy RDF and v3 PDF source graphs.

Does NOT merge words or senses, invent a sameAs link, rename a legacy graph,
or replace the old corpus. Only graph/source identity proven by the PDF SHA
and sourceBlock/sourcePage identifiers is bridged. All code is deterministic
and pure; publishing is a separate operator-approved transaction.
"""
from __future__ import annotations

import collections
import re
from collections.abc import Mapping

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef
from rdflib.namespace import OWL, XSD
from src.mapping.corpus_lexical_links_v3 import normalize_form

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")
BRIDGE_URI = "urn:alphamini:kb-v3:legacy-source-bridge"
SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
_SOURCE_NODE = re.compile(r"^urn:alphamini:source:([0-9a-f]{16})(?=:|$)")


def _provenance_prefixes(graph: Graph) -> set[str]:
    prefixes: set[str] = set()
    for subject, _, obj in graph:
        for item in (subject, obj):
            if isinstance(item, URIRef):
                m = _SOURCE_NODE.match(str(item))
                if m:
                    prefixes.add(m.group(1))
    return prefixes


def _source_verified_exercise_headword(
    legacy_form: str, source_raw: str, lexical_form: str,
) -> bool:
    """Recognize a source-verified 'noun phrase / Name\'s' exercise pair.

    This is a vocabulary-vs-possessive structural split, NOT a WordSense
    merge. The original PDF SourceBlock must contain exactly the *whole*
    legacy label; otherwise a slash is insufficient evidence to link.
    """
    if not source_raw or normalize_form(source_raw) != normalize_form(legacy_form):
        return False
    parts = re.split(r"\s*/\s*", source_raw.strip(), maxsplit=1)
    if len(parts) != 2:
        return False
    headword, owner = parts
    if not re.fullmatch(r"[A-Z][A-Za-z-]*['’]s", owner.strip()):
        return False
    return bool(normalize_form(headword) == lexical_form)


def build_bridge(
    legacy: Mapping[str, Graph],
    sources: Mapping[str, Graph],
    catalogue: Graph,
    *,
    full_hashes: Mapping[str, tuple[int, int]],
    lexical: Graph | None = None,
) -> tuple[Graph, dict]:
    """Join by *source SHA*, not misleading graph names or matching words.

    full_hashes: full sha256 -> (grade, volume) from physical source registry.
    A legacy graph must contain exactly one SHA16 source family, and the
    corresponding full source hash must be unique. Unknown/mixed graphs are
    reported but not given a fake mapping. SourceBlock/SourcePage links
    require exact URI identity AND RDF type in the v3 SHA graph.
    """
    if not full_hashes:
        raise ValueError("No verified physical source SHA registry")
    sha_prefixes: dict[str, list[str]] = collections.defaultdict(list)
    for sha in full_hashes:
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("Invalid source SHA256")
        sha_prefixes[sha[:16]].append(sha)
        if SOURCE_PREFIX + sha not in sources:
            raise ValueError("Registered PDF missing v3 source graph: " + sha)
        if (RES["GS-SOURCE-DATASET-" + sha], EX.sourceSha256,
                Literal(sha)) not in catalogue:
            raise ValueError("Catalogue does not prove SHA source identity: " + sha)

    graph = Graph()
    for name, description in (
        ("hasVerifiedSourceDataset", "Legacy graph is grounded in this physical PDF source SHA"),
        ("hasVerifiedSourceGraph", "Legacy graph references the verified v3 graph for the same PDF SHA"),
        ("verifiedSourceBlock", "Existing legacy entity is grounded in the identical v3 SourceBlock URI"),
        ("verifiedSourcePage", "Existing legacy entity is grounded in the identical v3 SourcePage URI"),
        ("hasVerifiedCurriculum", "Legacy aggregate graph explicitly uses the identical Global Success curriculum URI"),
        ("hasVerifiedEntityInSourceGraph", "Same SHA-scoped source entity URI, RDF type and exact label in legacy and v3 graphs; this is representation provenance, NOT equivalent Word Sense"),
        ("hasVerifiedLexicalEvidence", "Legacy vocabulary entity and LexicalEvidence share source block, SHA PDF and normalized written form; no Word Sense identity asserted"),
    ):
        predicate = EX[name]
        graph.add((predicate, RDF.type, OWL.ObjectProperty))
        graph.add((predicate, RDFS.comment, Literal(description, lang="en")))
    graph.add((EX.SourceLineageBridge, RDF.type, OWL.Class))
    graph.add((URIRef(BRIDGE_URI), RDF.type, EX.SourceLineageBridge))
    graph.add((URIRef(BRIDGE_URI), RDFS.comment, Literal(
        "Provenance-only source lineage; never asserts owl:sameAs or unreviewed Word Sense.",
        lang="en",
    )))

    report: dict = {
        "bridge_graph": BRIDGE_URI,
        "source_registrations": len(full_hashes),
        "linked_legacy_graphs": [],
        "curriculum_only_legacy_graphs": [],
        "unmapped_legacy_graphs": [],
        "verified_block_links": 0,
        "verified_page_links": 0,
        "verified_entity_links": 0,
        "verified_lexical_evidence_links": 0,
        "lexical_source_block_candidates_rejected": 0,
        "lexical_alternate_forms_ignored": 0,
        "lexical_source_verified_possessive_pairs": 0,
        "lexical_possessive_pair_proofs": [],
        "lexical_rejection_review_queue": [],
        "lexical_review_queue_truncated": False,
        "entity_link_conflicts": 0,
        "source_pdf_alias_reconciled": 0,
        "name_scope_mismatches": [],
        "source_identity_only": True,
        "word_sense_merged": 0,
        "owl_same_as_triples": 0,
    }
    # A lexical evidence claim is permitted only when source SHA, the exact
    # physical SourceBlock URI, and the normalized written form all agree.
    # It never claims same Word Sense. Fail closed on ambiguous lexical FKs.
    lexical_by_block: dict[URIRef, list[tuple[URIRef, str, URIRef]]] = collections.defaultdict(list)
    if lexical is not None:
        for evidence in lexical.subjects(RDF.type, EX.LexicalEvidence):
            blocks = set(lexical.objects(evidence, EX.sourceBlock))
            datasets = set(lexical.objects(evidence, EX.inSourceDataset))
            labels = set(lexical.objects(evidence, RDFS.label))
            lexical_forms = set(lexical.objects(evidence, EX.evidenceOfLexicalForm))
            if not (isinstance(evidence, URIRef) and len(blocks) == len(datasets) == len(labels) == len(lexical_forms) == 1):
                raise ValueError("Incomplete or ambiguous LexicalEvidence foreign key")
            block = next(iter(blocks))
            dataset = next(iter(datasets))
            label = next(iter(labels))
            if not isinstance(block, URIRef) or not isinstance(dataset, URIRef):
                raise ValueError("LexicalEvidence references non-URI source block/dataset")
            normalized = normalize_form(str(label))
            if not normalized:
                raise ValueError("LexicalEvidence missing normalized written form")
            lexical_form = next(iter(lexical_forms))
            if (lexical_form, RDF.type, EX.LexicalForm) not in lexical or (
                    lexical_form, EX.hasLexicalEvidence, evidence) not in lexical or (
                    lexical_form, EX.normalizedLexicalForm, Literal(normalized)) not in lexical:
                raise ValueError("LexicalEvidence forward/reverse FK or normalized form mismatch")
            lexical_by_block[block].append((evidence, normalized, dataset))
    for uri, old_graph in sorted(legacy.items()):
        prefixes = _provenance_prefixes(old_graph)
        if len(prefixes) != 1:
            # The historical TongHop graph is multi-source, so it cannot
            # be attached to ONE PDF SHA. A weaker, correctly scoped
            # curriculum link is nevertheless justified only if both
            # graphs explicitly contain the same curriculum entity URI.
            if (not prefixes
                    and (RES.GlobalSuccess, RDF.type, EX.CurriculumSeries) in old_graph
                    and any(catalogue.triples((RES.GlobalSuccess, EX.hasGrade, None)))):
                graph.add((URIRef(uri), EX.hasVerifiedCurriculum, RES.GlobalSuccess))
                report["curriculum_only_legacy_graphs"].append(uri)
                continue
            report["unmapped_legacy_graphs"].append({
                "graph": uri,
                "reason": "NO_EXACT_PDF_SOURCE" if not prefixes else "MULTIPLE_SOURCE_SHAS",
                "sha16_prefixes": sorted(prefixes),
            })
            continue
        sha16 = next(iter(prefixes))
        matches = sha_prefixes.get(sha16, [])
        if len(matches) != 1:
            report["unmapped_legacy_graphs"].append({
                "graph": uri, "reason": "UNKNOWN_OR_COLLIDING_SHA16",
                "sha16_prefixes": [sha16],
            })
            continue
        sha = matches[0]
        source = sources[SOURCE_PREFIX + sha]
        dataset = RES["GS-SOURCE-DATASET-" + sha]
        old = URIRef(uri)
        new = URIRef(SOURCE_PREFIX + sha)
        graph.add((old, EX.hasVerifiedSourceDataset, dataset))
        graph.add((old, EX.hasVerifiedSourceGraph, new))
        graph.add((old, EX.sourceSha256, Literal(sha)))
        blocks = {s for s in source.subjects(RDF.type, EX.SourceBlock)}
        pages = {s for s in source.subjects(RDF.type, EX.SourcePage)}
        block_links = 0
        page_links = 0
        for predicate, verified_predicate, valid_nodes in (
            (EX.sourceBlock, EX.verifiedSourceBlock, blocks),
            (EX.sourcePage, EX.verifiedSourcePage, pages),
        ):
            for subj, _, obj in old_graph.triples((None, predicate, None)):
                if not isinstance(obj, URIRef) or obj not in valid_nodes:
                    continue
                if not str(obj).startswith("urn:alphamini:source:" + sha16 + ":"):
                    continue
                graph.add((subj, verified_predicate, obj))
                if predicate == EX.sourceBlock:
                    block_links += 1
                else:
                    page_links += 1
        report["verified_block_links"] += block_links
        report["verified_page_links"] += page_links

        # Additional, strictly scoped entity-representation mapping. Legacy
        # and v3 datasets share some URI IDs within ONE physical PDF, but
        # similar words across books (or Word Sense labels) are NOT the same
        # entity. Both sides must provide the identical URI, RDF type, exact
        # English label, and non-contradictory source provenance.
        entity_links = 0
        conflicting = 0
        source_aliases = 0
        for subject, _, kind in old_graph.triples((None, RDF.type, None)):
            if (not isinstance(subject, URIRef)
                    or not str(subject).startswith(
                        "urn:alphamini:source:" + sha16 + ":"
                    )
                    or kind in (EX.WordSense, EX.LexicalSense, EX.Sense)
                    or (subject, RDF.type, kind) not in source):
                continue
            labels = set(old_graph.objects(subject, EX.labelEn))
            if not labels or not (labels & set(source.objects(subject, EX.labelEn))):
                continue
            conflict = False
            uses_generic_legacy_pdf_label = False
            for prop in (EX.sourcePdf, EX.pageNumber, EX.partOfPage,
                         EX.blockHash, EX.labelVi, EX.phonetic):
                older = set(old_graph.objects(subject, prop))
                newer = set(source.objects(subject, prop))
                if older and newer and older.isdisjoint(newer):
                    # The old mapper stored a generic placeholder "OtherGS"
                    # instead of the real book name. The physical PDF SHA is
                    # already verified by _provenance_prefixes and catalogue;
                    # that generic filename is not a distinct book identity.
                    # All actual page/block/text/IPA conflicts still block.
                    if (prop == EX.sourcePdf and len(older) == 1
                            and {str(v) for v in older} == {"OtherGS"}):
                        uses_generic_legacy_pdf_label = True
                        continue
                    conflict = True
                    break
            if conflict:
                conflicting += 1
                continue
            statement = (subject, EX.hasVerifiedEntityInSourceGraph, new)
            if statement not in graph:
                graph.add(statement)
                entity_links += 1
                if uses_generic_legacy_pdf_label:
                    source_aliases += 1
        report["verified_entity_links"] += entity_links
        report["entity_link_conflicts"] += conflicting
        report["source_pdf_alias_reconciled"] += source_aliases
        vocabulary_links = 0
        rejected_candidates = 0
        for entity, _, block in old_graph.triples((None, EX.sourceBlock, None)):
            if (entity, RDF.type, EX.VocabularyItem) not in old_graph or block not in blocks:
                continue
            if not isinstance(entity, URIRef):
                continue
            legacy_labels = {
                str(label) for label in old_graph.objects(entity, EX.labelEn)
                if str(label).strip()
            }
            old_forms = {normalize_form(label) for label in legacy_labels}
            source_texts = {str(t) for t in source.objects(block, EX.sourceRawText)}
            if not old_forms:
                continue
            matched_this_entity = 0
            nonmatching_evidence = []
            for evidence, normalized, declared_dataset in lexical_by_block.get(block, ()):
                if declared_dataset != dataset:
                    continue  # Lexical evidence from another physical PDF is unsafe.
                source_verified_pair = normalized not in old_forms and any(
                    _source_verified_exercise_headword(label, source_text, normalized)
                    for label in legacy_labels for source_text in source_texts
                )
                if normalized not in old_forms and not source_verified_pair:
                    rejected_candidates += 1
                    nonmatching_evidence.append({
                        "legacy_graph": uri, "source_sha256": sha,
                        "legacy_entity": str(entity), "source_block": str(block),
                        "legacy_forms": sorted(old_forms),
                        "source_lexical_form": normalized,
                        "lexical_evidence_uri": str(evidence),
                        "reason": "NO_EXACT_FORM_IN_THIS_SOURCE_BLOCK",
                    })
                    continue
                matched_this_entity += 1
                if source_verified_pair:
                    report["lexical_source_verified_possessive_pairs"] += 1
                    report["lexical_possessive_pair_proofs"].append({
                        "legacy_graph": uri, "source_sha256": sha,
                        "legacy_entity": str(entity), "source_block": str(block),
                        "full_exercise_label": sorted(legacy_labels),
                        "headword": normalized,
                        "lexical_evidence_uri": str(evidence),
                        "validation": "PDF_SHA_EXACT_SOURCE_TEXT_POSSESSIVE_SPLIT",
                    })
                claim = (entity, EX.hasVerifiedLexicalEvidence, evidence)
                if claim not in graph:
                    graph.add(claim)
                    vocabulary_links += 1
            if matched_this_entity:
                # Multiple headwords can occupy one OCR SourceBlock: a
                # different word is not evidence of an OCR/semantic error.
                report["lexical_alternate_forms_ignored"] += len(nonmatching_evidence)
            elif nonmatching_evidence:
                # Only a legacy vocabulary entity with NO exact lexical
                # evidence match is actually worth checking against the PDF.
                room = max(0, 500 - len(report["lexical_rejection_review_queue"]))
                report["lexical_rejection_review_queue"].extend(nonmatching_evidence[:room])
                if len(nonmatching_evidence) > room:
                    report["lexical_review_queue_truncated"] = True
        report["verified_lexical_evidence_links"] += vocabulary_links
        report["lexical_source_block_candidates_rejected"] += rejected_candidates
        grade, volume = full_hashes[sha]
        # This is a diagnostic, not a reason to falsify an identity link:
        # some historical graph names do not agree with source SHA!
        name = re.search(r"canonical:G(\d+)-Tap-(\d+)", uri)
        if name and (int(name.group(1)), int(name.group(2))) != (grade, volume):
            report["name_scope_mismatches"].append({
                "graph": uri, "source_sha256": sha,
                "claimed": [int(name.group(1)), int(name.group(2))],
                "verified": [grade, volume],
            })
        report["linked_legacy_graphs"].append({
            "graph": uri,
            "source_sha256": sha,
            "grade": grade, "volume": volume,
            "verified_block_links": block_links,
            "verified_page_links": page_links,
            "verified_entity_links": entity_links,
            "verified_lexical_evidence_links": vocabulary_links,
            "lexical_source_block_candidates_rejected": rejected_candidates,
            "entity_link_conflicts": conflicting,
            "source_pdf_alias_reconciled": source_aliases,
        })
    if list(graph.triples((None, OWL.sameAs, None))):
        raise AssertionError("Source lineage must not invent owl:sameAs")
    report["bridge_triples"] = len(graph)
    return graph, report
