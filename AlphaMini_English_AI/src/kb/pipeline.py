"""KB pipeline: end-to-end orchestrator cho KB-First ingestion.

Quy trình chính (Tasks 2-7 → fusion):
1. detect_headings(blocks) → list HeadingEvent
2. route_classes(events) → list ClassNode với parent links
3. extract_entities(blocks) → list EntitySuggestion
4. link(nodes, entities) → cleaned + cross-referenced
5a. build_page_provenance_graph(blocks) → SourcePage + SourceBlock ABox
    (Phase 13 — PAGE PROVENANCE)
5b. build_triples(nodes, entities, provenance=...) → rdflib.Graph (data)
    + link vocab/unit tới SourcePage qua ``ex:sourcePage``.
6. load_ontology() → rdflib.Graph (TBox)
7. SHACL validate → report (không block; chỉ cảnh báo)
8. Upload vào Fuseki (data graph) hoặc chỉ trả về Graph.

Mỗi step có thể chạy độc lập nhưng default `run_pipeline()` chạy đủ cả 8.

Có CLI-friendly flag:
- dry_run=True → chỉ build Graph, KHÔNG upload Fuseki.
- graph_uri=None → upload vào named graph ``urn:alphamini:run:<id>``.

Phase 13 changes:
- Thêm ``provenance=PageProvenance`` cho build_triples (link sourcePage).
- SHACL chuyển từ ``inference='rdfs'`` sang ``inference='none'`` để tránh
  inference Shape từ SourcePage áp nhầm sang SourceBlock.
"""

from __future__ import annotations

__version__ = "1.10.2"

import datetime as dt
import json
import logging
import uuid
from pathlib import Path
from typing import Optional

from rdflib import Graph
from rdflib.namespace import RDFS, SH

from src.ontology.loader import (
    load_ontology as load_ontology_graph,
    load_shapes as load_shapes_graph,
)
from src.structure.heading_detector import (
    detect_headings,
    detect_headings_from_jsonl,
    detect_headings_with_context,
)
from src.structure.class_router import route_headings, route_headings_with_stats
from src.mapping.entity_extractor import extract_entities_with_stats
from src.mapping.linking import link
from src.mapping.triple_builder import build_triples
from src.mapping.link_builder import build_inverse_links, link_statistics
from src.kb.page_provenance import build_page_provenance_graph
from src.kb.book_identity import parse_book_identity
from src.kb.catalogue_order import fetch_unit_order_in_book
from src.kb.fuseki_client import FusekiClient

log = logging.getLogger(__name__)


DEFAULT_DATA_GRAPH_PREFIX = "urn:alphamini:run:"


class ShaclValidationError(RuntimeError):
    """Raised when the generated graph violates its SHACL shape.

    The graph is *not* uploaded when this is raised.  The full SHACL
    report is kept on ``report`` so the caller can record which focus
    node broke which constraint — the message alone does not identify
    a fix.
    """

    def __init__(self, message: str, *, report: dict | None = None):
        super().__init__(message)
        self.report = report or {}


def run_pipeline(
    blocks_jsonl: str | Path | list[dict],
    *,
    fuseki: Optional[FusekiClient] = None,
    graph_uri: Optional[str] = None,
    dry_run: bool = False,
    run_shacl: bool = True,
    pdf_label: str | None = None,
    pdf_filename: str | None = None,
    catalogue_order: dict[tuple[str, int], int] | None = None,
    total_pages: int | None = None,
    page_numbers: list[int] | None = None,
    source_sha256: str | None = None,
) -> dict:
    """Chạy full pipeline cho 1 file blocks.jsonl hoặc list[dict].

    Accepts blocks_jsonl as:
    - Path to blocks.jsonl (legacy canonical path)
    - list[dict]: blocks extracted from dataset.json pages

    Args:
        catalogue_order: optional ``(partOfBook URI, unitNumber) ->
            orderInBook`` map read from the catalogue of the series.  It
            decides where a Unit sits **inside its Book** — a Dataset
            that covers only part of a book cannot know that by itself.
            When it is missing, the builder falls back to the position
            among the Units it did see.
        total_pages: the page count of the **source PDF**.  The blocks
            only know the pages they carry, so without this number a
            Dataset that holds 2 of 76 pages cannot be told apart from
            a complete one — and the hierarchy gaps it produces cannot
            be classified as "the container is outside the range".

    Returns:
        dict with keys: nodes, entities, graph (rdflib.Graph), graph_uri,
        shacl_report, provenance.
    """
    if isinstance(blocks_jsonl, (list, tuple)):
        blocks = blocks_jsonl
    else:
        blocks_path = Path(blocks_jsonl)
        with blocks_path.open("r", encoding="utf-8") as fh:
            blocks = [json.loads(line) for line in fh if line.strip()]

    log.info("STEP 1: detect headings")
    events, unit_context = _detect_headings(blocks)

    log.info("STEP 2: route classes")
    # The page coverage decides whether a missing container is a *gap in
    # the source* or the consequence of an ingested page range.  The
    # total page count of the source PDF is what tells a complete Dataset
    # from a partial one — the Dataset itself only knows its own pages.
    block_pages = {int(b.get("page_number", 0) or 0) for b in blocks}
    if page_numbers is not None and not block_pages <= set(page_numbers):
        raise ValueError("Source block page missing from verified Dataset pages")
    pages = sorted(set(page_numbers)) if page_numbers is not None else sorted(block_pages)
    total_pages = _source_total_pages(blocks, total_pages)
    nodes, route_stats = route_headings_with_stats(
        events,
        unit_context=unit_context,
        pages=pages,
        total_pages=total_pages,
        source_sha256=source_sha256,
    )
    if route_stats.get("dropped_orphans"):
        log.warning(
            "dropped %d heading(s) without a container (they cannot satisfy "
            "their SHACL shape): %s",
            route_stats["dropped_orphans"],
            ", ".join(route_stats.get("orphan_instances") or []),
        )
    _log_parent_status(route_stats.get("parent_status") or {})

    log.info("STEP 3: extract entities")
    entities, entity_stats = extract_entities_with_stats(blocks)
    extracted_count = len(entities)

    log.info("STEP 4: link")
    link_step_stats: dict = {}
    nodes, entities = link(nodes, entities, unit_context, stats=link_step_stats)
    # Two *different* losses happen here and they must not be merged:
    # an entity that repeats an earlier one (deduplicated) and an entity
    # whose shape demands a Unit that the source does not show
    # (unplaced).  Both are reported separately so the counters stay
    # balanced and the operator can tell a duplicate from a loss.
    deduplicated = int(link_step_stats.get("deduplicated", 0))
    unplaced_entities = list(link_step_stats.get("unplaced_entities") or [])
    if unplaced_entities:
        log.warning(
            "dropped %d entity/entities whose SHACL shape requires "
            "ex:partOfUnit but no ex:Unit could be resolved (they cannot "
            "satisfy their shape): %s",
            len(unplaced_entities),
            ", ".join(unplaced_entities),
        )

    log.info("STEP 5a: build page provenance graph")
    provenance = _build_provenance(blocks, pdf_label, pdf_filename=pdf_filename)

    log.info("STEP 5b: build triples (with sourcePage provenance)")
    book_identity = parse_book_identity(pdf_filename)
    graph = build_triples(
        nodes,
        entities,
        provenance=provenance,
        book_identity=book_identity,
        placement=route_stats.get("placement") or {},
        catalogue_order=catalogue_order,
    )
    graph += provenance.graph

    log.info("STEP 5c: derive parent -> child links")
    ontology_graph = load_ontology_graph()
    shapes_graph = load_shapes_graph()
    inverse_links = build_inverse_links(
        graph, ontology=ontology_graph, shapes=shapes_graph
    )
    graph += inverse_links
    link_stats = link_statistics(graph, inverse_links)

    # --- per-stage counters -------------------------------------------
    # Every stage reports what it received, what it produced and what it
    # skipped.  The counters make a silent content loss visible: a
    # dataset of 266 records that yields 0 entities is a failure, not a
    # quiet success.
    stage_counts = {
        "ingestion": {
            "input": len(blocks),
            "output": len(blocks),
            "skipped": 0,
            "errors": 0,
        },
        "nlp": {
            "input": len(blocks),
            "output": len(events),
            "skipped": max(0, len(blocks) - len(events)),
            "errors": 0,
            "heading_events": len(events),
        },
        "owl": {
            "input": len(events),
            "output": len(nodes),
            "skipped": max(0, len(events) - len(nodes)),
            "errors": 0,
            # The dropped nodes are the headings that had no container and
            # could therefore never satisfy their SHACL shape.
            "dropped_orphans": int(route_stats.get("dropped_orphans", 0)),
            "orphan_instances": list(route_stats.get("orphan_instances") or []),
            # --- the unit-explicit counters -----------------------------
            # A *node* is a heading occurrence; an *instance* is the
            # resource the graph holds.  Two occurrences that name the
            # same thing ("Listen and repeat." printed in two lessons)
            # share one instance, so the two counts differ.  The stage
            # balance is only meaningful in one unit, so both are
            # reported and the balance is stated in instances.
            "node_count": int(route_stats.get("node_count", len(events))),
            "instance_count": int(route_stats.get("instance_count", 0)),
            "kept_instance_count": int(route_stats.get("kept_instance_count", 0)),
            "dropped_instance_count": int(
                route_stats.get("dropped_instance_count", 0)
            ),
            "merged_occurrences": int(route_stats.get("merged_occurrences", 0)),
            # The instance-level balance: every instance is either kept
            # or dropped, so this must be exactly zero.
            "instance_balance": (
                int(route_stats.get("instance_count", 0))
                - int(route_stats.get("kept_instance_count", 0))
                - int(route_stats.get("dropped_instance_count", 0))
            ),
            # The classification of the hierarchy gaps: which of them is
            # a defect of the router, which is a gap in the source and
            # which is the consequence of an ingested page range.
            "parent_status": dict(
                (route_stats.get("parent_status") or {}).get("counts") or {}
            ),
        },
        "mapping": {
            "input": len(blocks),
            "output": len(entities),
            "skipped": int(entity_stats.get("skipped", 0)),
            "errors": 0,
            "by_kind": dict(entity_stats.get("by_kind", {})),
            "skip_reasons": dict(entity_stats.get("skip_reasons", {})),
            # The linking step drops the entities that share a stable key
            # with an earlier one.  Reporting that loss separately keeps
            # the counters balanced: input - output - skipped - deduplicated
            # must be zero, so a silent content loss cannot hide behind a
            # plausible-looking pair of numbers.
            "extracted": extracted_count,
            "deduplicated": deduplicated,
            "ambiguous_collision_count": int(link_step_stats.get("ambiguous_collision_count", 0)),
            "identity_unknown_count": int(link_step_stats.get("identity_unknown_count", 0)),
            "identity_no_match_count": int(link_step_stats.get("identity_no_match_count", 0)),
            "ambiguous_collisions": list(link_step_stats.get("ambiguous_collisions") or []),
            # Entities whose shape demands ``ex:partOfUnit`` but whose
            # Unit could not be resolved from the source hierarchy.
            "unplaced_entities": unplaced_entities,
            "unplaced_entity_details": list(link_step_stats.get("unplaced_entity_details") or []),
            "unplaced_entity_count": len(unplaced_entities),
        },
        "linking": {
            "input": len(nodes) + len(entities),
            "output": len(nodes) + len(entities),
            "skipped": len(unplaced_entities),
            "errors": 0,
            "unplaced_entities": unplaced_entities,
        },
        "provenance": {
            "input": len(blocks),
            "output": len(provenance.block_uri_by_id),
            "skipped": max(0, len(blocks) - len(provenance.block_uri_by_id)),
            "errors": 0,
            "pages": len(provenance.page_uri_by_number),
        },
        "triples": {
            "input": len(nodes) + len(entities),
            "output": len(graph),
            "skipped": 0,
            "errors": 0,
        },
        "links": {
            "input": len(graph) - link_stats.get("total", 0),
            "output": link_stats.get("total", 0),
            "skipped": 0,
            "errors": 0,
            "by_predicate": link_stats.get("by_predicate", {}),
        },
    }

    shacl_report = None
    if run_shacl:
        log.info("STEP 7: SHACL validate")
        shacl_report = _run_shacl(graph)

    # --- SHACL gate -------------------------------------------------
    # A graph that violates its shape must NOT reach Fuseki.  The
    # shapes are the contract of the published graph: a consumer
    # queries ``ex:partOfUnit`` and expects every Exercise to have
    # one.  Publishing a non-conforming graph therefore breaks the
    # contract *silently* — the upload succeeds, the read-back count
    # matches, and the defect only surfaces in a downstream query.
    #
    # The gate belongs here, at the only place that performs the
    # upload, because a caller that uploads directly must not depend
    # on another caller's discipline.
    #
    # It fires **only when an upload would actually happen**.  A
    # dry run (or a run without a Fuseki client) is a *diagnostic*
    # mode: its purpose is to report what the SHACL report says, so
    # raising there would hide the very information the operator asked
    # for.  The publication path (``sync_service``) validates on its
    # own and refuses to publish a non-conforming graph.
    #
    # ``conforms is None`` means the validator itself failed (the
    # exception path in ``_run_shacl``).  That is *not* a pass: an
    # unknown validation result must not unlock an upload either.
    will_upload = (not dry_run) and fuseki is not None
    if run_shacl and will_upload:
        conforms = (shacl_report or {}).get("conforms")
        if conforms is not True:
            violations = (shacl_report or {}).get("violation_count")
            raise ShaclValidationError(
                "SHACL validation failed for the generated graph "
                f"(conforms={conforms!r}, violations={violations!r}); "
                "the graph was NOT uploaded.",
                report=shacl_report,
            )
    elif run_shacl and not will_upload:
        _conforms = (shacl_report or {}).get("conforms")
        if _conforms is not True:
            log.warning(
                "SHACL validation did not conform (conforms=%r, "
                "violations=%r) — nothing was uploaded (dry run).",
                _conforms,
                (shacl_report or {}).get("violation_count"),
            )

    if dry_run:
        log.info("dry_run=True: skip Fuseki upload")
    elif fuseki is not None:
        log.info("STEP 8: upload to Fuseki")
        from src.kb.publication_guard import require_production_publish_approval
        require_production_publish_approval(fuseki)
        if graph_uri is None:
            graph_uri = DEFAULT_DATA_GRAPH_PREFIX + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        fuseki.upload_turtle(_serialize(graph), graph=graph_uri)
        log.info("uploaded %d triples to graph %s", len(graph), graph_uri)
    else:
        log.info("no fuseki client; graph kept in-memory")

    return {
        "nodes": nodes,
        "entities": entities,
        "graph": graph,
        "graph_uri": graph_uri,
        "shacl_report": shacl_report,
        "event_count": len(events),
        "provenance": provenance,
        "stage_counts": stage_counts,
        "link_stats": link_stats,
        # The placement statistics of the heading router.  They report
        # the headings that were *dropped* because their container was
        # not in the source — the one kind of loss that is invisible in
        # the triple count.  Without them in the result, an audit tool
        # reads ``route_stats`` as ``None`` and reports
        # ``dropped_orphans=0`` for a run that dropped 14 headings.
        "route_stats": route_stats,
    }


def _detect_headings(blocks: list[dict]) -> tuple[list, dict[int, int | None]]:
    """Detect headings from blocks list using the existing detect_headings function.

    Returns the events **and** the unit context (``page -> unit number``),
    which the linking step needs to keep an entity inside the unit of its
    own page.
    """
    return detect_headings_with_context(blocks)


def _source_total_pages(blocks: list[dict], declared: int | None = None) -> int | None:
    """The page count of the source PDF, or ``None`` when it is unknown.

    The declared value (the Dataset's ``total_pages``) wins.  When it is
    absent, the highest page number the blocks carry is used — it is a
    *lower bound*, not the real count, so it is only returned when the
    blocks start at page 1 and carry no gap: then the range is the whole
    book as far as the pipeline can tell.
    """
    if declared is not None and int(declared) > 0:
        return int(declared)
    pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
    pages = [p for p in pages if p > 0]
    if not pages or pages[0] != 1:
        return None
    if any(b - a != 1 for a, b in zip(pages, pages[1:])):
        return None
    return pages[-1]


def _log_parent_status(parent_status: dict) -> None:
    """Report the classification of the hierarchy gaps, when there are any.

    A count of dropped headings does not say what to do next; the
    classification does.  A gap that is an *algorithm error* is logged at
    ERROR level because it is a defect of this code, while a gap that
    the source (or the ingested page range) explains is logged at
    WARNING level.
    """
    gaps = parent_status.get("gaps") or []
    if not gaps:
        return
    counts = parent_status.get("counts") or {}
    log.warning(
        "hierarchy gaps: %s",
        ", ".join(f"{name}={count}" for name, count in counts.items()),
    )
    for gap in gaps:
        level = (
            log.error
            if gap.get("verdict") == "algorithm_error"
            else log.warning
        )
        level(
            "hierarchy gap %s: %s — %s",
            gap.get("instance_uri"),
            gap.get("verdict"),
            gap.get("detail"),
        )


def _build_provenance(
    blocks: list[dict],
    pdf_label: str | None,
    *,
    pdf_filename: str | None = None,
) -> "PageProvenance":
    """Build page provenance from blocks list using the existing PageProvenance.

    Uses build_page_provenance_graph with a temporary JSONL file as intermediary.
    This ensures consistent PageProvenance construction (frozen dataclass with 5 required fields).
    """
    import tempfile, json as json_mod

    # Write blocks to temp JSONL so build_page_provenance_graph can read them
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for block in blocks:
            f.write(json_mod.dumps(block) + "\n")
        tmp_path = Path(f.name)

    try:
        return build_page_provenance_graph(
            tmp_path, pdf_label=pdf_label, pdf_filename=pdf_filename
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def _serialize(graph: Graph) -> str:
    return graph.serialize(format="turtle")


def _run_shacl(data_graph: Graph) -> dict:
    from pyshacl import validate
    shapes = load_shapes_graph()
    onto = load_ontology_graph()
    try:
        result = validate(
            data_graph,
            shacl_graph=shapes,
            ont_graph=onto,
            inference="none",
            meta_shacl=False,
            debug=False,
            serialize_report_graph=False,
        )
        conforms, results_graph, results_text = result
        # Count the actual constraint violations.  The previous
        # implementation counted every subject of the *data* graph, which
        # reported the total number of subjects as the number of
        # violations — an unusable number.
        violation_count = len(
            list(results_graph.subjects(predicate=SH.conforms, object=False))
        )
        if not violation_count:
            violation_count = len(
                list(results_graph.subjects(predicate=SH.result))
            )
        return {
            "conforms": bool(conforms),
            "violation_count": violation_count,
            "report_text": results_text or "",
            # The machine-readable detail of every violation.  Without it
            # the ledger only carries a *count*, and the operator has no
            # way to learn WHICH focus node broke WHICH constraint — the
            # count alone does not identify a fix.
            "violations": _violation_details(results_graph),
        }
    except Exception as exc:  # pragma: no cover
        log.warning("SHACL validate failed: %s", exc)
        return {"conforms": None, "error": str(exc)}


def _violation_details(results_graph: Graph) -> list[dict]:
    """Extract the SHACL result nodes into plain, serialisable dicts.

    Each entry carries the fields a SHACL report is required to expose:
    ``focusNode``, ``sourceShape``, ``resultPath``, ``value``,
    ``sourceConstraintComponent``, ``resultMessage`` and
    ``resultSeverity``.

    The result graph uses blank-node shapes, so ``sourceShape`` is
    reported as the shape's own description when it has one (the
    ``rdfs:label`` / ``sh:message`` of the constraint) and falls back to
    the blank-node identifier otherwise.
    """
    from rdflib.namespace import RDF

    details: list[dict] = []
    for result in results_graph.subjects(
        predicate=RDF.type, object=SH.ValidationResult
    ):
        def _one(predicate):
            values = list(results_graph.objects(result, predicate))
            return str(values[0]) if values else None

        details.append(
            {
                "focusNode": _one(SH.focusNode),
                "sourceShape": _shape_label(results_graph, _one(SH.sourceShape)),
                "resultPath": _one(SH.resultPath),
                "value": _one(SH.value),
                "sourceConstraintComponent": _one(SH.sourceConstraintComponent),
                "resultMessage": _one(SH.resultMessage),
                "resultSeverity": _one(SH.resultSeverity),
            }
        )
    return details


def _shape_label(results_graph: Graph, shape_uri: str | None) -> str | None:
    """Human-readable name of a constraint shape.

    The constraint is usually an anonymous blank node, so its identifier
    says nothing.  When the shape carries a label (the shapes file
    labels its reusable property shapes) that label is much more
    useful; otherwise the raw identifier is kept.
    """
    if not shape_uri:
        return None
    labels = list(results_graph.objects(shape_uri, RDFS.label))
    if labels:
        return str(labels[0])
    return str(shape_uri)


__all__ = ["run_pipeline", "DEFAULT_DATA_GRAPH_PREFIX", "_run_shacl"]
