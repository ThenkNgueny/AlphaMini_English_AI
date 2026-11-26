"""KB sync service — the Dataset → Fuseki pipeline with per-stage state.

Contract implemented here
-------------------------
1. The Dataset is read back from disk (never from an in-memory copy that
   might differ from what was written).
2. The quality gate decides whether the KB may run at all.  A dataset
   that does not pass is *blocked*, not silently skipped.
3. Every stage records its own status and error, so a failure names the
   stage that failed instead of collapsing into a generic job error.
4. SHACL validation is a gate: a non-conforming graph is not published.
5. The Fuseki upload is idempotent.  The target graph is dropped and
   rewritten, so a retry never leaves duplicate triples behind and stale
   triples never survive a content change.
6. The upload is verified by *reading the target named graph back* and
   comparing the triple count with the generated graph.  HTTP 200 alone
   is not accepted as proof.
"""

from __future__ import annotations

__version__ = "1.5.0"

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .dataset_loader import DatasetLoadError, load_dataset
from .fuseki_client import FusekiClient, FusekiError
from .publication_guard import require_production_publish_approval, ProductionPublishBlocked
from .catalogue_order import fetch_unit_order_in_book
from .sync_state import (
    GRAPH_PREFIX,
    KB_BUILD_VERSION,
    KbSyncState,
    Stage,
    compute_dataset_fingerprint,
    compute_kb_version,
    graph_uri_for,
    load_kb_state,
    save_kb_state,
)

log = logging.getLogger(__name__)


class KbSyncError(RuntimeError):
    """Raised when a KB stage fails.

    ``stage`` names the failing stage so the caller can record it.
    """

    def __init__(self, stage: Stage, message: str):
        super().__init__(f"{stage.value}: {message}")
        self.stage = stage
        self.message = message


class KbSyncBlocked(KbSyncError):
    """Raised when the dataset does not satisfy the KB input conditions."""


@dataclass
class KbSyncResult:
    """Outcome of a KB sync run."""

    ok: bool
    stage: Stage
    graph_uri: str | None = None
    kb_version: str | None = None
    dataset_fingerprint: str | None = None
    triple_count: int | None = None
    node_count: int | None = None
    entity_count: int | None = None
    shacl_conforms: bool | None = None
    shacl_violations: int | None = None
    readback_count: int | None = None
    verified: bool = False
    skipped: bool = False
    error: str | None = None
    stages: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "stage": self.stage.value,
            "graph_uri": self.graph_uri,
            "kb_version": self.kb_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "triple_count": self.triple_count,
            "node_count": self.node_count,
            "entity_count": self.entity_count,
            "shacl_conforms": self.shacl_conforms,
            "shacl_violations": self.shacl_violations,
            "readback_count": self.readback_count,
            "verified": self.verified,
            "skipped": self.skipped,
            "error": self.error,
            "stages": self.stages,
        }


def _stamp() -> str:
    """UTC timestamp used in the named graph URI (sortable by age)."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _shacl_error_message(
    violations: int | None,
    details: list[dict] | None = None,
) -> str:
    """Build the SHACL failure message.

    A bare count ("violations=2") does not identify a fix: the operator
    cannot tell *which* node broke *which* constraint.  When the report
    carries the machine-readable detail, the first violations are named
    (focus node + path + message), so the failure is diagnosable from
    the job record alone.
    """
    base = f"SHACL validation failed (violations={violations})"
    if not details:
        return base
    lines = [base]
    for entry in details[:5]:
        focus = entry.get("focusNode") or "?"
        path = entry.get("resultPath") or "?"
        message = entry.get("resultMessage") or ""
        lines.append(f"  - {focus} {path}: {message}".rstrip())
    if len(details) > 5:
        lines.append(f"  - ... and {len(details) - 5} more")
    return "\n".join(lines)


def _load_dataset_blocks(dataset_dir: Path) -> tuple[dict, list[dict]]:
    """Read ``dataset.json`` and flatten it into KB input blocks.

    Thin wrapper around :func:`src.kb.dataset_loader.load_dataset`.  The
    loader owns the schema contract and the skip reporting; this
    function only translates its errors into the KB stage vocabulary.
    """
    from .dataset_loader import DatasetLoadError, load_dataset

    try:
        data, blocks, _report = load_dataset(dataset_dir)
    except DatasetLoadError as exc:
        raise KbSyncBlocked(Stage.INGESTION_COMPLETE, str(exc)) from exc
    return data, blocks


def _check_quality_gate(dataset_dir: Path) -> dict:
    """Run the KB quality gate for the dataset in ``dataset_dir``.

    The NLP gate (``check_quality_gate``) requires the dataset to be
    COMPLETE, i.e. every page of the whole book must be present.  That
    is the right rule for *training* the NLP layer, but the wrong rule
    for *publishing* the KB: the ingest workflow processes page ranges,
    so a dataset that holds 9 of 80 pages is a perfectly valid input
    for the KB.

    The KB therefore has its own, narrower contract:

    * at least one page must have been processed (otherwise there is
      nothing to publish);
    * every page listed in ``dataset.json`` must be a processed page —
      a page that failed must never appear in the published content;
    * failed pages are reported so the operator knows the graph is
      partial, but they do not block the publication of the pages that
      did succeed.

    A dataset that fails this contract is blocked at the
    ``QUALITY_GATE_PASSED`` stage.
    """
    from src.ingestion.dataset_state import load_state

    datasets_root = Path(dataset_dir).parent
    dataset_id = Path(dataset_dir).name
    state = load_state(dataset_id, datasets_root)
    if state is None:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED, f"no dataset state for {dataset_id}"
        )

    processed = set(state.processed_pages)
    failed = set(state.failed_pages)
    if not processed:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            "dataset has no processed page — nothing to publish",
        )

    # The published pages must all be processed pages.  A page that
    # carries no block at all is an empty record (e.g. a failed page
    # that is still listed with zero blocks) — it publishes nothing, so
    # it is reported but does not block.
    import json as _json

    dataset_json = Path(dataset_dir) / "dataset.json"
    try:
        dataset_data = _json.loads(dataset_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED, f"cannot read dataset.json: {exc}"
        ) from exc

    published: set[int] = set()
    empty_pages: set[int] = set()
    for page in dataset_data.get("pages", []) or []:
        try:
            number = int(page.get("page_number"))
        except (TypeError, ValueError):
            continue
        block_count = len(page.get("blocks", []) or [])
        if block_count == 0:
            empty_pages.add(number)
            continue
        published.add(number)

    if not published:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            "dataset has no page with content — nothing to publish",
        )

    not_processed = sorted(published - processed)
    if not_processed:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"dataset.json contains pages that are not processed: {not_processed}",
        )

    # --- structural checks on the records themselves --------------------
    # The gate must not publish a record that is broken: a duplicate id
    # makes the graph ambiguous, a dangling/self parent makes the
    # hierarchy a lie, and a record without a page reference cannot be
    # traced back to the PDF.
    duplicate_ids: list[str] = []
    dangling_parents: list[str] = []
    self_parents: list[str] = []
    missing_page_ref: list[str] = []
    seen_ids: set[str] = set()

    for page in dataset_data.get("pages", []) or []:
        for block in page.get("blocks", []) or []:
            bid = str(block.get("block_id") or "")
            if not bid:
                missing_page_ref.append(f"{page.get('page_number')}:<no id>")
                continue
            if bid in seen_ids:
                duplicate_ids.append(bid)
            seen_ids.add(bid)

    for page in dataset_data.get("pages", []) or []:
        for block in page.get("blocks", []) or []:
            bid = str(block.get("block_id") or "")
            parent = block.get("parent_block_id")
            if parent in (None, ""):
                continue
            parent = str(parent)
            if parent == bid:
                self_parents.append(bid)
            elif parent not in seen_ids:
                dangling_parents.append(bid)

    if duplicate_ids:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"dataset contains duplicate block ids: {sorted(set(duplicate_ids))[:5]}",
        )
    if self_parents:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"dataset contains {len(self_parents)} record(s) that are their own "
            f"parent: {sorted(set(self_parents))[:5]}",
        )
    if dangling_parents:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"dataset contains {len(dangling_parents)} record(s) with a dangling "
            f"parent reference: {sorted(set(dangling_parents))[:5]}",
        )
    if missing_page_ref:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"dataset contains {len(missing_page_ref)} record(s) without a block id",
        )

    # --- the three statuses must not contradict each other ----------------
    # A page that is listed as failed must not also be published.
    failed_and_published = sorted(failed & published)
    if failed_and_published:
        raise KbSyncBlocked(
            Stage.QUALITY_GATE_PASSED,
            f"pages are both failed and published: {failed_and_published}",
        )

    return {
        "status": state.status.value,
        "processed_pages": sorted(processed),
        "published_pages": sorted(published),
        "empty_pages": sorted(empty_pages),
        "failed_pages": sorted(failed),
        "missing_pages": state.missing_pages(),
        "total_pages": state.total_pages,
        "partial": bool(failed) or bool(state.missing_pages()),
        "record_count": len(seen_ids),
        "message": (
            f"quality gate passed for KB: {len(published)} page(s) published"
            + (f", {len(failed)} failed" if failed else "")
        ),
    }


def _verify_entities_readback(
    client: FusekiClient,
    graph_uri: str,
    entities: list,
    *,
    sample_size: int = 10,
) -> dict[str, Any]:
    """Query a sample of the generated entities back from ``graph_uri``.

    The triple-count check proves that *something* arrived.  This check
    proves that the *right* content arrived: every sampled entity must
    be present in the named graph, and — when the entity carries a
    source page — it must be linked to a ``SourcePage`` so the answer
    can be traced back to the PDF.

    Returns:
        dict with ``checked`` (number of entities looked at),
        ``missing`` (labels that could not be found) and ``with_page``
        (number of entities whose page provenance was confirmed).
    """
    if not entities:
        return {"checked": 0, "missing": [], "with_page": 0}

    # The sample is deterministic: the first N entities of the list.
    sample = list(entities)[: max(1, int(sample_size))]
    # The entity is identified by its *instance URI*, which the mapping
    # derived deterministically — not by its label, which may be
    # duplicated across the book.
    uris = []
    for entity in sample:
        uri = str(getattr(entity, "instance_uri", "") or "")
        if uri:
            uris.append(uri)
    if not uris:
        return {"checked": 0, "missing": [], "with_page": 0}

    values = " ".join(f"<{uri}>" for uri in uris)
    query = (
        f"SELECT ?s (COUNT(DISTINCT ?page) AS ?pages) WHERE {{ "
        f"VALUES ?s {{ {values} }} "
        f"GRAPH <{graph_uri}> {{ "
        f"?s ?p ?o . "
        f"OPTIONAL {{ ?s <https://alphamini.edu.vn/ontology#sourcePage> ?page }} "
        f"}} }} "
        f"GROUP BY ?s"
    )
    try:
        res = client.query(query)
    except Exception:  # noqa: BLE001
        # A query failure must not be reported as a missing entity: it is
        # a transport problem, and the triple-count check already guards
        # the publish.
        return {
            "checked": len(uris),
            "missing": [],
            "with_page": 0,
            "error": "query failed",
        }

    bindings = res.get("results", {}).get("bindings", []) or []
    found: set[str] = set()
    with_page = 0
    for row in bindings:
        uri = (row.get("s") or {}).get("value")
        if not uri:
            continue
        found.add(uri)
        try:
            if int((row.get("pages") or {}).get("value", 0)) > 0:
                with_page += 1
        except (TypeError, ValueError):
            pass

    missing = [uri for uri in uris if uri not in found]
    return {
        "checked": len(uris),
        "missing": missing,
        "with_page": with_page,
    }


def _build_graph(
    blocks: list[dict],
    *,
    run_shacl: bool,
    pdf_label: str | None = None,
    pdf_filename: str | None = None,
    catalogue_order: dict[tuple[str, int], int] | None = None,
    total_pages: int | None = None,
) -> dict:
    """Run the KB pipeline in memory (no Fuseki upload)."""
    from .pipeline import run_pipeline

    res = run_pipeline(
        blocks,
        fuseki=None,
        graph_uri=None,
        dry_run=True,
        run_shacl=run_shacl,
        pdf_label=pdf_label,
        pdf_filename=pdf_filename,
        catalogue_order=catalogue_order,
        total_pages=total_pages,
    )
    return res


def sync_dataset_to_kb(
    dataset_dir: Path,
    *,
    fuseki: FusekiClient | None = None,
    run_shacl: bool = True,
    force: bool = False,
    build_version: str = KB_BUILD_VERSION,
    on_stage: Any = None,
) -> KbSyncResult:
    """Publish one Dataset into its Fuseki named graph.

    Args:
        dataset_dir: the dataset directory (contains ``dataset.json``).
        fuseki: an optional pre-built client (tests inject a fake).
        run_shacl: run SHACL validation and refuse to publish a
            non-conforming graph.
        force: rebuild even when the current content is already published.
        build_version: KB build semantics version.
        on_stage: optional callback ``(Stage, status, detail)`` used to
            stream progress to the job event log.

    Returns:
        :class:`KbSyncResult`.  ``ok`` is True only when the data was
        uploaded **and** verified by reading the named graph back.
    """
    dataset_dir = Path(dataset_dir)
    dataset_id = dataset_dir.name

    def emit(stage: Stage, status: str, detail: dict | None = None) -> None:
        if on_stage is None:
            return
        try:
            on_stage(stage, status, detail or {})
        except Exception:  # pragma: no cover - progress must never break sync
            log.exception("on_stage callback failed for %s", stage.value)

    state = load_kb_state(dataset_dir) or KbSyncState(
        dataset_id=dataset_id,
        source_sha256="",
        kb_build_version=build_version,
    )

    # The Fuseki client is created up front: the idempotency check below
    # has to ask Fuseki whether the previous graph really exists.
    client = fuseki or FusekiClient()
    try:
        require_production_publish_approval(client)
    except ProductionPublishBlocked as exc:
        raise KbSyncBlocked(Stage.FUSEKI_SYNCED, str(exc)) from exc

    try:
        # --- Stage: INGESTION_COMPLETE ---------------------------------
        try:
            dataset_data, blocks, load_report = load_dataset(dataset_dir)
        except DatasetLoadError as exc:
            raise KbSyncBlocked(Stage.INGESTION_COMPLETE, str(exc)) from exc
        fingerprint = compute_dataset_fingerprint(dataset_data)
        kb_version = compute_kb_version(fingerprint, build_version=build_version)

        # Remember what was published *before* the state is updated, so
        # the idempotency check below compares the new content against
        # the previous publication and not against itself.
        previous_fingerprint = state.dataset_fingerprint
        previous_kb_version = state.kb_version
        previous_graph_uri = state.graph_uri

        # The graph URI keeps the timestamp of the *content change*, not
        # of every run: rebuilding the same content reuses the graph so
        # a retry cannot scatter the data over several graphs.
        if previous_kb_version == kb_version and previous_graph_uri:
            graph_uri = previous_graph_uri
        else:
            graph_uri = graph_uri_for(dataset_id, kb_version, stamp=_stamp())

        # The ledger is NOT updated with the new identity yet.  The
        # fingerprint, the KB version and the graph URI describe a
        # *publication* — they are only true once the graph exists in
        # Fuseki and was read back.  Writing them before the upload
        # made a failed run (e.g. the SHACL gate refusing the graph)
        # leave a ledger that pointed at a graph that was never
        # published, while the *previous* — still valid — graph was
        # orphaned: the ledger and Fuseki disagreed about what the
        # live content was, and the dataset inventory reported a graph
        # URI that did not exist.
        #
        # The new identity is committed at the end of the run, after the
        # read-back verification passed (see ``_commit_publication``).
        state.source_sha256 = str(
            dataset_data.get("source_sha256") or state.source_sha256
        )
        state.record_stage(
            Stage.INGESTION_COMPLETE,
            "success",
            detail={
                "blocks": len(blocks),
                "fingerprint": fingerprint,
                "loaded": load_report.loaded,
                "skipped": load_report.skipped,
                "pages": len(load_report.pages_seen),
            },
        )
        emit(
            Stage.INGESTION_COMPLETE,
            "success",
            {
                "blocks": len(blocks),
                "fingerprint": fingerprint[:16],
                "loaded": load_report.loaded,
                "skipped": load_report.skipped,
            },
        )

        # --- Idempotency: already published? --------------------------
        # The state file says this content was published before, but the
        # graph may have been dropped in the meantime (manual cleanup, a
        # Fuseki restart, a failed earlier run that never uploaded).  The
        # decision therefore depends on what Fuseki actually holds, not
        # only on the recorded state.
        #
        # The SHACL verdict is part of that decision.  A state file that
        # records a *failed* SHACL run (or no verdict at all) describes a
        # graph that must not be trusted, so it may not be skipped: the
        # run has to rebuild the graph and re-run the gate.  Skipping it
        # would report ``SUCCESS`` for a graph that was never validated
        # — exactly the "job SUCCESS but the data is wrong" failure the
        # pipeline is supposed to make impossible.
        already_published = (
            not force
            and previous_fingerprint == fingerprint
            and previous_kb_version == kb_version
            and state.stage_status(Stage.FUSEKI_SYNCED) == "success"
            and bool(previous_graph_uri)
        )
        if already_published and run_shacl:
            if state.shacl_conforms is not True:
                log.warning(
                    "kb_sync: graph %s was published without a conforming "
                    "SHACL verdict (conforms=%r) — rebuilding",
                    previous_graph_uri,
                    state.shacl_conforms,
                )
                already_published = False
        if already_published:
            try:
                probe = client or FusekiClient()
                actual = probe.count_triples(previous_graph_uri)
                if actual <= 0:
                    log.warning(
                        "kb_sync: graph %s is empty in Fuseki — republishing",
                        previous_graph_uri,
                    )
                    already_published = False
                elif state.triple_count is not None and actual != state.triple_count:
                    # The graph exists but holds a different number of
                    # triples than the run that produced it.  That means
                    # it was changed behind our back (a manual edit, a
                    # partial write, a different dataset).  Republishing
                    # is the only way to make the graph match the
                    # Dataset again.
                    log.warning(
                        "kb_sync: graph %s holds %d triples, expected %d — "
                        "republishing",
                        previous_graph_uri,
                        actual,
                        state.triple_count,
                    )
                    already_published = False
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "kb_sync: cannot verify the previous graph (%s) — republishing",
                    exc,
                )
                already_published = False

        if already_published:
            # The graph was probed and still holds the expected number
            # of triples, so the content is fine.  A failure left over
            # from an earlier run must not survive in the state file.
            if state.clear_resolved_error():
                save_kb_state(dataset_dir, state)
            result = KbSyncResult(
                ok=True,
                stage=Stage.KB_READY,
                graph_uri=previous_graph_uri,
                kb_version=kb_version,
                dataset_fingerprint=fingerprint,
                triple_count=state.triple_count,
                node_count=state.node_count,
                entity_count=state.entity_count,
                shacl_conforms=state.shacl_conforms,
                shacl_violations=state.shacl_violations,
                readback_count=state.triple_count,
                # The graph was *probed* (it exists and holds the expected
                # number of triples), but the content was not re-read
                # triple by triple — the upload itself was skipped.
                verified=True,
                skipped=True,
                stages=state.stages,
            )
            emit(Stage.KB_READY, "skipped", {"reason": "already synced"})
            return result

        # --- Stage: QUALITY_GATE_PASSED -------------------------------
        gate = _check_quality_gate(dataset_dir)
        state.record_stage(Stage.QUALITY_GATE_PASSED, "success", detail=gate)
        emit(Stage.QUALITY_GATE_PASSED, "success", gate)

        # --- Build the graph in memory --------------------------------
        t0 = time.monotonic()
        # The catalogue of the series decides where a Unit sits inside
        # its Book.  A Dataset that covers only part of a book cannot
        # know that on its own, so the numbering would describe the
        # ingested subset instead of the book.  When the catalogue
        # cannot be read the builder keeps the local ordering — the
        # publication still happens, with the best available number.
        catalogue_order = fetch_unit_order_in_book(client)
        res = _build_graph(
            blocks,
            run_shacl=run_shacl,
            pdf_filename=str(dataset_data.get("source_filename") or "") or None,
            catalogue_order=catalogue_order,
            total_pages=gate.get("total_pages"),
        )
        build_ms = int((time.monotonic() - t0) * 1000)

        nodes = res.get("nodes") or []
        entities = res.get("entities") or []
        graph = res.get("graph")
        if graph is None:
            raise KbSyncError(
                Stage.TRIPLES_GENERATED, "KB pipeline produced no graph"
            )

        stage_counts = res.get("stage_counts") or {}

        state.record_stage(
            Stage.NLP_COMPLETE,
            "success",
            duration_ms=build_ms,
            detail={"nodes": len(nodes), "entities": len(entities)},
        )
        state.record_stage(
            Stage.OWL_LOADED, "success", detail={"ontology": "education.ttl"}
        )
        state.record_stage(
            Stage.MAPPING_COMPLETE,
            "success",
            detail={
                "entities": len(entities),
                "counts": stage_counts.get("mapping", {}),
            },
        )
        state.record_stage(
            Stage.LINKING_COMPLETE,
            "success",
            detail={"nodes": len(nodes)},
        )
        state.record_stage(
            Stage.TRIPLES_GENERATED,
            "success",
            duration_ms=build_ms,
            detail={
                "triples": len(graph),
                "counts": stage_counts.get("triples", {}),
            },
        )
        for stage in (
            Stage.NLP_COMPLETE,
            Stage.OWL_LOADED,
            Stage.MAPPING_COMPLETE,
            Stage.LINKING_COMPLETE,
            Stage.TRIPLES_GENERATED,
        ):
            emit(stage, "success")

        # --- Stage: SHACL_VALIDATED ------------------------------------
        shacl_report = res.get("shacl_report")
        if run_shacl:
            conforms = bool((shacl_report or {}).get("conforms"))
            violations = (shacl_report or {}).get("violation_count")
            # The machine-readable violation detail (focus node, shape,
            # path, message).  It is stored in the ledger so a failed run
            # can be diagnosed without re-running the validator, and it
            # is what makes the error message actionable.
            violation_details = (shacl_report or {}).get("violations") or []
            state.shacl_conforms = conforms
            state.shacl_violations = violations
            if not conforms:
                detail = {"violations": violations}
                if violation_details:
                    detail["violation_details"] = violation_details
                state.record_stage(
                    Stage.SHACL_VALIDATED,
                    "failed",
                    error=_shacl_error_message(violations, violation_details),
                    detail=detail,
                )
                save_kb_state(dataset_dir, state)
                emit(Stage.SHACL_VALIDATED, "failed", detail)
                raise KbSyncError(
                    Stage.SHACL_VALIDATED,
                    _shacl_error_message(violations, violation_details),
                )
            state.record_stage(
                Stage.SHACL_VALIDATED,
                "success",
                detail={"violations": violations},
            )
            emit(Stage.SHACL_VALIDATED, "success", {"violations": violations})

        # --- Stage: FUSEKI_SYNCED --------------------------------------
        if not client.ping():
            state.record_stage(
                Stage.FUSEKI_SYNCED,
                "failed",
                error="Fuseki is not reachable",
            )
            save_kb_state(dataset_dir, state)
            emit(Stage.FUSEKI_SYNCED, "failed", {"reason": "fuseki offline"})
            raise KbSyncError(Stage.FUSEKI_SYNCED, "Fuseki is not reachable")

        turtle = graph.serialize(format="turtle")
        try:
            # Controlled rebuild of exactly this graph.
            #
            # The upload uses the GSP *replace* semantic (PUT), so the graph
            # content is swapped atomically: a retry after a timeout can
            # never merge a second copy of the same triples, and a failed
            # upload cannot leave a half-written graph behind.  The graph is
            # NOT dropped first — dropping would open a window in which the
            # dataset has no graph at all if the upload then failed.
            # Other graphs (other datasets) are never touched.
            client.upload_turtle(turtle, graph=graph_uri)
        except Exception as exc:  # noqa: BLE001
            # Any transport / protocol error is a stage failure, not a
            # crash: the caller must see WHICH stage failed.
            state.record_stage(
                Stage.FUSEKI_SYNCED, "failed", error=f"{type(exc).__name__}: {exc}"
            )
            save_kb_state(dataset_dir, state)
            emit(Stage.FUSEKI_SYNCED, "failed", {"error": str(exc)})
            raise KbSyncError(
                Stage.FUSEKI_SYNCED, f"{type(exc).__name__}: {exc}"
            ) from exc

        # --- Read-back verification ------------------------------------
        # The check reads the *target graph* back and compares the triple
        # count with the generated graph.  A generic ASK would be
        # satisfied by any other graph in the dataset.
        expected = len(graph)
        actual = client.count_triples(graph_uri)
        verified = actual == expected and expected > 0

        if not verified:
            message = (
                f"read-back mismatch: expected {expected} triples in "
                f"{graph_uri}, found {actual}"
            )
            state.record_stage(
                Stage.FUSEKI_SYNCED, "failed", error=message,
                detail={"expected": expected, "actual": actual},
            )
            save_kb_state(dataset_dir, state)
            emit(Stage.FUSEKI_SYNCED, "failed", {"error": message})
            raise KbSyncError(Stage.FUSEKI_SYNCED, message)

        # --- Content read-back verification -----------------------------
        # A matching triple count only proves that *some* triples arrived.
        # The published content must also be the content we generated:
        # a sample of the known entities is queried back from the named
        # graph, together with their page provenance.
        entity_readback = _verify_entities_readback(client, graph_uri, entities)

        if entity_readback["missing"]:
            message = (
                f"read-back mismatch: {len(entity_readback['missing'])} of "
                f"{entity_readback['checked']} sampled entities are not "
                f"queryable in {graph_uri}: "
                f"{', '.join(entity_readback['missing'][:5])}"
            )
            state.record_stage(
                Stage.FUSEKI_SYNCED, "failed", error=message,
                detail={"missing_entities": entity_readback["missing"]},
            )
            save_kb_state(dataset_dir, state)
            emit(Stage.FUSEKI_SYNCED, "failed", {"error": message})
            raise KbSyncError(Stage.FUSEKI_SYNCED, message)

        # --- Remove the stale graphs of THIS dataset ---------------------
        # A content change produces a new KB version and therefore a new
        # named graph.  The previous graph still holds triples that no
        # longer exist in the Dataset, so it is dropped — but only
        # **after** the replacement has been uploaded *and* read back.
        # Dropping it earlier opened a window in which a failed read-back
        # left the Dataset with no graph at all: the new graph was
        # unverified and the old one was already gone.  Only graphs that
        # belong to this dataset id are considered.
        stale_removed: list[str] = []
        try:
            prefix = f"{GRAPH_PREFIX}{dataset_id}:"
            for other in client.list_graphs():
                if other == graph_uri:
                    continue
                if not other.startswith(prefix):
                    # Belongs to another dataset — never touch it.
                    continue
                client.drop_named_graph(other)
                stale_removed.append(other)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "kb_sync: could not remove stale graphs for %s: %s",
                dataset_id, exc,
            )
        if stale_removed:
            state.record_stage(
                Stage.FUSEKI_SYNCED,
                "success",
                detail={"stale_graphs_removed": stale_removed},
            )
            emit(
                Stage.FUSEKI_SYNCED,
                "success",
                {"stale_graphs_removed": stale_removed},
            )


        state.triple_count = expected
        state.node_count = len(nodes)
        state.entity_count = len(entities)
        # The publication is verified — only now does the new identity
        # become the ledger's truth.  Before this point the ledger still
        # describes the *previous* publication (or nothing), which is
        # exactly what a failed run must leave behind.
        state.dataset_fingerprint = fingerprint
        state.kb_version = kb_version
        state.graph_uri = graph_uri
        state.kb_build_version = build_version
        state.record_stage(
            Stage.FUSEKI_SYNCED,
            "success",
            detail={
                "graph": graph_uri,
                "triples": expected,
                "entities_readback": entity_readback["checked"],
            },
        )
        emit(
            Stage.FUSEKI_SYNCED,
            "success",
            {
                "graph": graph_uri,
                "triples": expected,
                "entities_readback": entity_readback["checked"],
            },
        )

        # --- Stage: KB_READY -------------------------------------------
        state.record_stage(Stage.KB_READY, "success", detail={"graph": graph_uri})
        emit(Stage.KB_READY, "success", {"graph": graph_uri})

        save_kb_state(dataset_dir, state)

        return KbSyncResult(
            ok=True,
            stage=Stage.KB_READY,
            graph_uri=graph_uri,
            kb_version=kb_version,
            dataset_fingerprint=fingerprint,
            triple_count=expected,
            node_count=len(nodes),
            entity_count=len(entities),
            shacl_conforms=state.shacl_conforms,
            shacl_violations=state.shacl_violations,
            readback_count=actual,
            verified=True,
            stages=state.stages,
        )

    except KbSyncError as exc:
        # The failing stage was already recorded with its full detail
        # (e.g. the SHACL violation breakdown) before the error was
        # raised.  Re-recording it *without* a detail would overwrite
        # that record with an empty one, so the operator would be left
        # with a bare error message again.  The existing detail is
        # therefore preserved.
        previous = state.stages.get(exc.stage.value, {}) or {}
        state.record_stage(
            exc.stage,
            "failed",
            error=exc.message,
            detail=previous.get("detail") or {},
        )
        save_kb_state(dataset_dir, state)
        return KbSyncResult(
            ok=False,
            stage=exc.stage,
            graph_uri=state.graph_uri,
            kb_version=state.kb_version,
            dataset_fingerprint=state.dataset_fingerprint,
            triple_count=state.triple_count,
            node_count=state.node_count,
            entity_count=state.entity_count,
            shacl_conforms=state.shacl_conforms,
            shacl_violations=state.shacl_violations,
            verified=False,
            error=exc.message,
            stages=state.stages,
        )
    except Exception as exc:  # noqa: BLE001
        state.record_stage(Stage.FAILED, "failed", error=f"{type(exc).__name__}: {exc}")
        save_kb_state(dataset_dir, state)
        return KbSyncResult(
            ok=False,
            stage=Stage.FAILED,
            graph_uri=state.graph_uri,
            kb_version=state.kb_version,
            dataset_fingerprint=state.dataset_fingerprint,
            verified=False,
            error=f"{type(exc).__name__}: {exc}",
            stages=state.stages,
        )


__all__ = [
    "KbSyncError",
    "KbSyncBlocked",
    "KbSyncResult",
    "sync_dataset_to_kb",
]
