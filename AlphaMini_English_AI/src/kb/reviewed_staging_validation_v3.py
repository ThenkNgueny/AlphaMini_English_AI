"""Fail-closed staging guard for human-reviewed Word Sense RDF.

Returns None until human adjudication is complete. Once ready, validates
source revisions, lexical evidence FKs, SourceBlock existence in the matching
SHA-256 named graph, semantic node keys and RDF fingerprint before staging.
Never asserts owl:sameAs or touches production Fuseki.
"""
from __future__ import annotations

import json
from pathlib import Path

from rdflib import Graph, Namespace, RDF
from rdflib.namespace import OWL, PROV

from src.kb.incremental_v3 import file_sha256
from src.kb.review_fingerprints_v3 import sense_build_sha256

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")
REVIEWED_URI="urn:alphamini:kb-v3:reviewed-word-senses"
SOURCE_URI_PREFIX="urn:alphamini:kb-v3:source:"


def candidate_reviewed_graph(
    *,semantic_root:Path,
    report_path:Path,
    reviews_path:Path,
    dataset_root:Path,
    sources:dict[str,Graph],
    lexical:Graph|None,
)->tuple[str,Graph]|None:
    if lexical is None:
        return None
    turtle=semantic_root/"reviewed_senses.ttl"
    if not all(p.is_file() for p in (turtle,report_path,reviews_path)):
        return None
    report=json.loads(report_path.read_text(encoding="utf-8"))
    if not (
        report.get("all_source_occurrences_reviewed") is True
        and report.get("unresolved_senses")==0
        and report.get("critical_false_merges")==0
        and report.get("evidence_fk_validated") is True
        and report.get("shacl_conforms") is True
        and report.get("semantic_builder_sha256")==sense_build_sha256()
        and report.get("status")=="SOURCE_REVIEWED_LOCAL_ONLY"
        and report.get("annotations_sha256")==file_sha256(reviews_path)
        and report.get("rdf_sha256")==file_sha256(turtle)
        and report.get("lexical_rdf_sha256")==file_sha256(semantic_root/"lexical_forms.ttl")
    ):
        return None
    dataset_revisions={
        p.parent.name:file_sha256(p)
        for p in dataset_root.glob("ds-*/dataset.json")
    }
    if report.get("dataset_revisions")!=dataset_revisions or len(dataset_revisions)!=8:
        return None
    current_source_hashes={
        json.loads(p.read_text(encoding="utf-8"))["source_sha256"]
        for p in dataset_root.glob("ds-*/dataset.json")
    }
    if (report.get("dataset_sha_inventory")!=sorted(current_source_hashes)
            or set(sources)!={SOURCE_URI_PREFIX+sha for sha in current_source_hashes}):
        return None
    graph=Graph().parse(turtle,format="turtle")
    if len(graph)!=report.get("rdf_triples"):
        raise ValueError("Reviewed Word Sense RDF size does not match its report")
    from src.mapping.reviewed_word_senses_v3 import validate_reviewed_semantic_graph
    validate_reviewed_semantic_graph(graph)
    if list(graph.triples((None,OWL.sameAs,None))):
        raise ValueError("Unsafe owl:sameAs is forbidden on reviewed senses")
    occurrences=set(graph.subjects(RDF.type,EX.WordOccurrence))
    if not occurrences or len(occurrences)!=report.get("word_occurrences"):
        raise ValueError("Reviewed sense occurrence inventory mismatch")
    seen_ids=set()
    for occurrence in occurrences:
        ids=set(graph.objects(occurrence,EX.wordOccurrenceId))
        senses=set(graph.objects(occurrence,EX.occurrenceOfSense))
        blocks=set(graph.objects(occurrence,EX.sourceBlock))
        provenances=set(graph.objects(occurrence,PROV.wasDerivedFrom))
        if not (len(ids)==len(senses)==len(blocks)==len(provenances)==1):
            raise ValueError(f"Incomplete occurrence foreign key: {occurrence}")
        eid=str(next(iter(ids)))
        if eid in seen_ids:
            raise ValueError(f"Duplicated WordOccurrence ID: {eid}")
        seen_ids.add(eid)
        sense=next(iter(senses))
        if (sense,RDF.type,EX.WordSense) not in graph:
            raise ValueError("Occurrence points outside reviewed WordSense graph")
        evidence=next(iter(provenances))
        if evidence!=RES[f"GS-LEXICAL-EVIDENCE-{eid}"]:
            raise ValueError(f"Occurrence evidence URI does not match its PK: {eid}")
        source_blocks=set(lexical.objects(evidence,EX.sourceBlock))
        source_datasets=set(lexical.objects(evidence,EX.inSourceDataset))
        if source_blocks!=blocks or len(source_datasets)!=1:
            raise ValueError(f"Lexical provenance FK mismatch: {eid}")
        source=str(next(iter(source_datasets)))
        prefix="https://alphamini.edu.vn/resource/GS-SOURCE-DATASET-"
        if not source.startswith(prefix):
            raise ValueError("Source Dataset URI does not match published namespace")
        physical_sha=source[len(prefix):]
        parent=sources.get(SOURCE_URI_PREFIX+physical_sha)
        if parent is None or (next(iter(blocks)),RDF.type,EX.SourceBlock) not in parent:
            raise ValueError(f"SourceBlock not in its actual PDF graph: {eid}")
        sense_keys=set(graph.objects(sense,EX.reviewedSenseId))
        pos_keys=set(graph.objects(sense,EX.partOfSpeech))
        entries=set(graph.objects(sense,EX.hasLexicalEntry))
        if not (len(sense_keys)==len(pos_keys)==len(entries)==1):
            raise ValueError(f"Incomplete WordSense key: {sense}")
        entry=next(iter(entries))
        if (entry,RDF.type,EX.LexicalEntry) not in graph:
            raise ValueError(f"WordSense LexicalEntry foreign key missing: {sense}")
    return REVIEWED_URI,graph
