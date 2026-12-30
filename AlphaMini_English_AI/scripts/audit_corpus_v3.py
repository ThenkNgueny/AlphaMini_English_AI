"""Offline v3 candidate audit over currently ingested physical source Datasets.

No OCR and no Fuseki writes. Run after each resumable ingestion checkpoint.
Only reviewed Word Sense fixtures are linked; UNKNOWN stays unasserted.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Dataset, Graph, Namespace, RDF, URIRef
from rdflib.namespace import SH

from src.ingestion.grade_collections import build_collections
from src.kb.dataset_loader import load_dataset
from src.kb.grade_collection_graph import build_grade_collection_graph
from src.kb.identity_keys_v3 import add_source_key_triples, validate_disk_dataset
from src.kb.unit_labels_v3 import complete_numeric_unit_labels
from src.kb.pipeline import run_pipeline
from src.mapping.review_mapping_v3 import build_review_graph
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings
from src.mapping.source_zones_v3 import source_context_zones,unambiguous_unit_for_page
from src.mapping.unplaced_entities_v3 import preserve_unplaced_entities
from src.mapping.word_sense_v3 import build_reviewed_word_sense_graph
from src.mapping.incremental_senses import SenseOccurrence
from src.ontology.shacl_validator import validate_graph

EX = Namespace("https://alphamini.edu.vn/ontology#")


def audit(*, source_root=Path("TaiLieu"), datasets_root=Path("data/datasets"),
          output=Path("data/reports/corpus_partial_v3_audit.json"),
          trig_output=Path("data/reports/corpus_partial_v3_candidate.trig")):
    cat = build_collections(source_root, datasets_root)
    shapes = Graph().parse("ontology/education_shapes.ttl", format="turtle")
    catalogue_graph = build_grade_collection_graph(cat)
    if not validate_graph(catalogue_graph, shapes_graph=shapes).conforms:
        raise ValueError("v3 grade collection metadata is not SHACL conformant")
    store = Dataset()
    catalogue_uri = URIRef("urn:alphamini:kb-v3:grade-catalogue")
    for triple in catalogue_graph:
        store.graph(catalogue_uri).add(triple)
    source_graphs = []
    physical = {}
    results = []
    for collection in cat["collections"]:
        for child in collection["children"]:
            if not child["physical_dataset_present"]:
                continue
            path = Path(datasets_root)/child["dataset_id"]
            verified_keys = validate_disk_dataset(path)
            dataset, blocks, loader_report = load_dataset(path)
            if dataset["source_sha256"] != child["source_sha256"]:
                raise ValueError(f"SHA mismatch for {path}")
            if not blocks:
                raise ValueError(f"no blocks in {path}")
            pipeline = run_pipeline(blocks, pdf_filename=child["source_filename"],
                                    total_pages=child["pdf_total_pages"],
                                    dry_run=True, run_shacl=False,
                                    page_numbers=sorted(verified_keys.seen_pages),
                                    source_sha256=verified_keys.sha256)
            prov = pipeline["provenance"]
            review_graph = Graph()
            for page in dataset["pages"]:
                pnum = int(page["page_number"])
                if pnum not in prov.page_uri_by_number:
                    continue
                review_graph += build_review_graph(
                    page["blocks"], source_sha256=dataset["source_sha256"],
                    book_uri=f"https://alphamini.edu.vn/resource/GS-G{collection['grade']}-B{child['volume']}",
                    page_uri=str(prov.page_uri_by_number[pnum]),
                    block_uri_by_id=prov.block_uri_by_id,
                )
            candidate = pipeline["graph"] + review_graph
            unplaced, unplaced_result = preserve_unplaced_headings(
                pipeline["route_stats"], source_sha256=dataset["source_sha256"],
                book_uri=f"https://alphamini.edu.vn/resource/GS-G{collection['grade']}-B{child['volume']}",
                provenance=prov,
                source_zones=source_context_zones(dataset),
                unambiguous_unit_for_page=unambiguous_unit_for_page(pipeline["graph"],prov),
            )
            candidate += unplaced
            unplaced_entities, entity_report = preserve_unplaced_entities(
                pipeline["stage_counts"]["mapping"].get("unplaced_entity_details") or [],
                source_sha256=dataset["source_sha256"],
                book_uri=f"https://alphamini.edu.vn/resource/GS-G{collection['grade']}-B{child['volume']}",
                provenance=prov,source_zones=source_context_zones(dataset),
            )
            candidate += unplaced_entities
            add_source_key_triples(candidate, dataset, prov)
            complete_numeric_unit_labels(candidate)
            validation = validate_graph(candidate, shapes_graph=shapes)
            results.append({
                "dataset_id": child["dataset_id"],
                "grade": collection["grade"], "volume": child["volume"],
                "processed_pages": len(dataset["pages"]),
                "source_pages": child["pdf_total_pages"],
                "rdf_triples_v3": len(candidate),
                "reviews": len(set(review_graph.subjects(RDF.type, EX.Review))),
                "review_tasks": len(set(review_graph.subjects(RDF.type, EX.ReviewTask))),
                "shacl_conforms": validation.conforms,
                "violations": validation.n_violations,
                "violation_excerpt": validation.violations_text[:1200] if not validation.conforms else "",
                "linking_collision_count": pipeline.get("stage_counts",{}).get("linking",{}).get("ambiguous_collision_count"),
            })
            if not validation.conforms:
                raise ValueError(f"SHACL v3 failed: {child['dataset_id']}: {validation.violations_text[:600]}")
            physical[child["dataset_id"]] = (path, prov.block_uri_by_id)
            graph_uri = URIRef(f"urn:alphamini:kb-v3:source:{dataset['source_sha256']}")
            source_graphs.append(graph_uri)
            for triple in candidate:
                store.graph(graph_uri).add(triple)

    # Only a specifically labeled, provenance-backed fixture may share a sense.
    fixtures = json.loads(Path("data/qa_eval/cross_grade_linking_labels.json").read_text(encoding="utf-8"))
    reviewed = next(case for case in fixtures["pairs"]
                    if case["category"] == "same_word_same_sense"
                    and case["surface"].casefold() == "football")
    sourced = []
    for dataset_id, block_id in (reviewed["left"], reviewed["right"]):
        path, lookup = physical[dataset_id]
        uri = lookup.get(block_id)
        if uri is None:
            raise ValueError(f"missing reviewed source block {block_id}")
        claim = SenseOccurrence(dataset_id=dataset_id, block_id=block_id,
                                label="football", pos="NOUN", sense_id="football-sport",
                                source_block_uri=str(uri))
        sourced.append((path,[claim],lookup))
    word_sense = build_reviewed_word_sense_graph(sourced)
    # SHACL applies within a named graph. WordOccurrence points to a
    # SourceBlock in a different named graph: validate its referenced
    # type in a temporary cross-graph projection, not by flattening
    # whole Books (whose global vocabulary URIs can have conflicting
    # per-book cardinalities).
    reviewed_shapes = Graph()
    for shape in (EX.WordSenseShapeV3, EX.WordOccurrenceShapeV3):
        for predicate, object_ in shapes.predicate_objects(shape):
            reviewed_shapes.add((shape, predicate, object_))
            if predicate == SH.property:
                for prop_predicate, prop_object in shapes.predicate_objects(object_):
                    reviewed_shapes.add((object_, prop_predicate, prop_object))
    reviewed_projection = word_sense + Graph()
    for occurrence in word_sense.subjects(RDF.type, EX.WordOccurrence):
        for block in word_sense.objects(occurrence, EX.sourceBlock):
            if not any((block, RDF.type, EX.SourceBlock) in store.graph(g) for g in source_graphs):
                raise ValueError(f"WordOccurrence references a missing SourceBlock: {block}")
            reviewed_projection.add((block, RDF.type, EX.SourceBlock))
    reviewed_result = validate_graph(reviewed_projection, shapes_graph=reviewed_shapes)
    if not reviewed_result.conforms:
        raise ValueError(f"reviewed Word Sense SHACL failed: {reviewed_result.violations_text[:600]}")
    semantic_uri = URIRef("urn:alphamini:kb-v3:reviewed-semantic")
    for triple in word_sense:
        store.graph(semantic_uri).add(triple)
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "OFFLINE_CANDIDATE_PARTIAL_CORPUS",
        "ontology": "3.0.0-candidate",
        "publication_performed": False,
        "source_pdf_count": 8,
        "source_datasets_present": len(results),
        "source_datasets_complete": sum(x["processed_pages"]==x["source_pages"] for x in results),
        "processed_pages": sum(x["processed_pages"] for x in results),
        "source_pages": sum(c["pdf_total_pages"] for gr in cat["collections"] for c in gr["children"]),
        "review_nodes": sum(x["reviews"] for x in results),
        "review_tasks": sum(x["review_tasks"] for x in results),
        "word_senses_reviewed": len(set(word_sense.subjects(RDF.type, EX.WordSense))),
        "word_occurrences_reviewed": len(set(word_sense.subjects(RDF.type, EX.WordOccurrence))),
        "rdf_triples": len(store),
        "named_graph_count": len(source_graphs) + 2,
        "named_graph_uris": [str(catalogue_uri), *(str(g) for g in source_graphs), str(semantic_uri)],
        "shacl_conforms": all(x["shacl_conforms"] for x in results) and reviewed_result.conforms,
        "datasets": results,
        "limitations": [
            "Not a complete PDF corpus; missing pages and missing physical Datasets remain.",
            "Reviewed Word Sense coverage only includes trusted labeled football sample.",
            "Review mapping is v3 candidate output, not switched on in the v2 production pipeline.",
            "SHACL pass does not prove content-level mapping accuracy or QA completeness.",
            "No isolated Fuseki server write or QA evaluation in this report."
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    trig_output.parent.mkdir(parents=True, exist_ok=True)
    store.serialize(destination=trig_output, format="trig")
    return report


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=Path("data/reports/corpus_partial_v3_audit.json"))
    p.add_argument("--trig",type=Path,default=Path("data/reports/corpus_partial_v3_candidate.trig"))
    args=p.parse_args()
    result=audit(output=args.output,trig_output=args.trig)
    print(json.dumps({k:v for k,v in result.items() if k!="datasets"},ensure_ascii=False))


if __name__=="__main__":
    main()
