"""Incremental, deterministic OWL v3 RDF build for a SHA-addressed Dataset.

Run after every successful Dataset JSON mutation, or from the file-change
watcher. The output is a validated atomic source graph, not a Fuseki write.
A changed Dataset during a build is rejected to avoid stale publication.
No images, duplicate source PDF copies, or production graph mutations.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from rdflib import Graph

from src.kb.identity_keys_v3 import validate_disk_dataset, add_source_key_triples
from src.kb.unit_labels_v3 import complete_numeric_unit_labels
from src.kb.pipeline import run_pipeline
from src.mapping.review_mapping_v3 import build_review_graph
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings
from src.mapping.source_zones_v3 import source_context_zones,unambiguous_unit_for_page
from src.mapping.unplaced_entities_v3 import preserve_unplaced_entities
from src.ontology.shacl_validator import validate_graph
from src.ingestion.grade_collections import grade_volume


class RdfBuildError(RuntimeError):
    pass


def file_sha256(path: Path) -> str:
    digest=hashlib.sha256()
    with Path(path).open("rb") as fh:
        for item in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(item)
    return digest.hexdigest()


def mapping_build_sha256() -> str:
    """Fingerprint ALL code determining canonical-to-RDF identity/relations."""
    components = (
        "src/kb/incremental_v3.py", "src/kb/pipeline.py",
        "src/kb/identity_keys_v3.py", "src/kb/page_provenance.py",
        "src/kb/unit_labels_v3.py",
        "src/structure/class_router.py", "src/structure/heading_detector.py",
        "src/structure/source_zone_guard_v3.py",
        "src/mapping/linking.py", "src/mapping/entity_extractor.py",
        "src/mapping/review_mapping_v3.py",
        "src/mapping/unplaced_headings_v3.py",
        "src/mapping/source_zones_v3.py",
        "src/mapping/unplaced_entities_v3.py",
        "src/mapping/upper_grade_unit_sections_v3.py",
        "src/mapping/triple_builder.py", "src/mapping/link_builder.py",
        "src/ontology/constraints.py", "src/ontology/class_expressions.py",
        "src/ontology/loader.py",
    )
    digest = hashlib.sha256()
    for filename in components:
        source = Path(filename)
        digest.update(filename.encode("utf-8"))
        digest.update(file_sha256(source).encode("ascii"))
    return digest.hexdigest()


def build_source_rdf(
    dataset_dir: str | Path,
    *,
    output_root: str | Path = "data/rdf/v3/sources",
    shapes_path: str | Path = "ontology/education_shapes.ttl",
    rebuild: bool = False,
) -> dict:
    """Generate + validate an idempotent named source RDF graph.

    Three levels of defensiveness: source content hash, PK/FK and SHACL.
    The per-PDF graph is stable; a changed source updates only that graph.
    """
    source_dir=Path(dataset_dir)
    source_path=source_dir/"dataset.json"
    source_hash_before=file_sha256(source_path)
    keys=validate_disk_dataset(source_dir)
    data=json.loads(source_path.read_text(encoding="utf-8"))
    source_name=data.get("source_filename") or ""
    scope=grade_volume(source_name)
    if scope is None:
        raise RdfBuildError(f"Cannot determine textbook grade+volume from verified PDF name: {source_name}")
    grade, volume=scope
    shape_file=Path(shapes_path)
    shapes_hash=file_sha256(shape_file)
    from src.ontology import loader
    tbox_file=Path(loader.DEFAULT_BASE)/"education.ttl"
    tbox_hash=file_sha256(tbox_file)
    builder_hash=mapping_build_sha256()
    graph_dir=Path(output_root)/keys.sha256
    graph_file=graph_dir/"source.ttl"
    state_file=graph_dir/"state.json"
    if not rebuild and graph_file.exists() and state_file.exists():
        try:
            prior=json.loads(state_file.read_text(encoding="utf-8"))
            if (prior.get("dataset_sha256") == source_hash_before and
                    prior.get("shapes_sha256") == shapes_hash and
                    prior.get("tbox_sha256") == tbox_hash and
                    prior.get("mapping_builder_sha256") == builder_hash and
                    prior.get("shacl_conforms") is True and
                    prior.get("rdf_sha256") == file_sha256(graph_file) and
                    (graph_dir/"identity_collisions.json").is_file() and
                    prior.get("identity_collision_report_sha256") == file_sha256(graph_dir/"identity_collisions.json")):
                return {**prior, "cache_hit": True}
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    blocks=[item for page in data["pages"] for item in page["blocks"]]
    if not blocks:
        raise RdfBuildError(f"source dataset {keys.dataset_id} has zero blocks")
    result=run_pipeline(
        blocks, pdf_filename=source_name, total_pages=keys.total_pages,
        dry_run=True, run_shacl=False,
        page_numbers=sorted(keys.seen_pages), source_sha256=keys.sha256,
    )
    candidate=result["graph"]
    provenance=result["provenance"]
    unplaced_graph,unplaced_report=preserve_unplaced_headings(
        result["route_stats"],source_sha256=keys.sha256,
        book_uri=f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}",
        provenance=provenance,
        source_zones=source_context_zones(data),
        unambiguous_unit_for_page=unambiguous_unit_for_page(candidate,provenance),
    )
    candidate+=unplaced_graph
    unplaced_entity_graph,unplaced_entity_report=preserve_unplaced_entities(
        result["stage_counts"]["mapping"].get("unplaced_entity_details") or [],
        source_sha256=keys.sha256,
        book_uri=f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}",
        provenance=provenance,source_zones=source_context_zones(data),
    )
    candidate+=unplaced_entity_graph
    for page in data["pages"]:
        page_num=page["page_number"]
        if not page["blocks"]:
            continue
        if page_num not in provenance.page_uri_by_number:
            raise RdfBuildError(f"missing SourcePage provenance for {page_num}")
        candidate += build_review_graph(
            page["blocks"],
            source_sha256=keys.sha256,
            book_uri=f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}",
            page_uri=str(provenance.page_uri_by_number[page_num]),
            block_uri_by_id=provenance.block_uri_by_id,
        )
    from src.mapping.upper_grade_unit_sections_v3 import build_upper_grade_unit_section_graph
    upper_sections, upper_section_report = build_upper_grade_unit_section_graph(
        data, candidate, provenance, grade=grade, source_sha256=keys.sha256,
    )
    candidate += upper_sections
    add_source_key_triples(candidate, data, provenance)
    unit_label_report=complete_numeric_unit_labels(candidate)
    shapes=Graph().parse(shape_file,format="turtle")
    validation=validate_graph(candidate,shapes_graph=shapes)
    if not validation.conforms:
        raise RdfBuildError(f"SHACL v3: {validation.violations_text[:1600]}")
    if file_sha256(source_path) != source_hash_before:
        raise RdfBuildError("Dataset changed during RDF build; retry with new revision")

    ttl=candidate.serialize(format="turtle")
    if not isinstance(ttl,str):
        raise RdfBuildError("RDF Turtle serializer returned non-text")
    graph_dir.mkdir(parents=True,exist_ok=True)
    graph_tmp=graph_dir/"source.ttl.pending"
    graph_tmp.write_text(ttl,encoding="utf-8")
    # Roundtrip parse provides a stronger guarantee than 'syntax appears valid'.
    test=Graph().parse(graph_tmp,format="turtle")
    if len(test)!=len(candidate):
        raise RdfBuildError("RDF serialization roundtrip mismatch")
    candidate_content_hash=file_sha256(graph_tmp)
    # Persist every source-backed semantic collision for human adjudication.
    # UNKNOWN occurrences remain split; never collapse them by stable_key.
    collision_records=list(result["stage_counts"]["mapping"].get("ambiguous_collisions") or [])
    identity_report={
        "source_sha256":keys.sha256,
        "dataset_sha256":source_hash_before,
        "mapping_builder_sha256":builder_hash,
        "collision_count":len(collision_records),
        "unknown_count":sum(x["decision"]=="UNKNOWN" for x in collision_records),
        "collisions":collision_records,
    }
    identity_file=graph_dir/"identity_collisions.json"
    identity_tmp=graph_dir/"identity_collisions.json.pending"
    identity_tmp.write_text(json.dumps(identity_report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    prior_state={
        "schema_version":"3.0",
        "status":"VALIDATED_RDF_NOT_PUBLISHED",
        "dataset_id":keys.dataset_id,
        "source_sha256":keys.sha256,
        "dataset_sha256":source_hash_before,
        "shapes_sha256":shapes_hash,
        "tbox_sha256":tbox_hash,
        "mapping_builder_sha256":builder_hash,
        "identity_collision_report_sha256":file_sha256(identity_tmp),
        "rdf_sha256":candidate_content_hash,
        "graph_uri":f"urn:alphamini:kb-v3:source:{keys.sha256}",
        "rdf_triples":len(candidate),
        "processed_pages":len(keys.seen_pages),
        "pdf_total_pages":keys.total_pages,
        "complete_source":keys.complete,
        "block_count":len(keys.seen_blocks),
        "grade":grade,
        "volume":volume,
        "shacl_conforms":True,
        "upper_grade_unit_sections":upper_section_report,
        "mapping_loss":{
            "dropped_orphans":max(0,result["stage_counts"]["owl"].get("dropped_orphans",0)-unplaced_report["source_headings_preserved"]),
            "preserved_unplaced_headings":unplaced_report["source_headings_preserved"],
            "hierarchy_issues_for_review":unplaced_report["remaining_hierarchy_issues"],
            "unplaced_entity_count":unplaced_entity_report["remaining_unplaced_entity_count"],
            "preserved_source_entities":unplaced_entity_report["source_entities_preserved"],
            "book_starter_exercises":unplaced_entity_report["book_starter_exercises"],
            "identity_unknown_count":result["stage_counts"]["mapping"].get("identity_unknown_count",0),
        },
        "published_to_production":False,
    }
    state_tmp=graph_dir/"state.json.pending"
    state_tmp.write_text(json.dumps(prior_state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if (mapping_build_sha256()!=builder_hash or
            file_sha256(tbox_file)!=tbox_hash or file_sha256(shape_file)!=shapes_hash):
        graph_tmp.unlink(missing_ok=True)
        state_tmp.unlink(missing_ok=True)
        identity_tmp.unlink(missing_ok=True)
        raise RdfBuildError("RDF mapping code or OWL/SHACL contract changed during build; retry")
    if file_sha256(source_path)!=source_hash_before:
        graph_tmp.unlink(missing_ok=True)
        state_tmp.unlink(missing_ok=True)
        identity_tmp.unlink(missing_ok=True)
        raise RdfBuildError("Dataset changed before atomic RDF commit; retry")
    # Publish graph file before its manifest; mismatches force rebuild.
    os.replace(graph_tmp,graph_file)
    os.replace(identity_tmp,identity_file)
    os.replace(state_tmp,state_file)
    return {**prior_state,"cache_hit":False}
