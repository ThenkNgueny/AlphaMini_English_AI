"""KB sync state — content fingerprint, stage ledger and resume support.

Why this module exists
----------------------
The web ingest path wrote the Dataset and then fired the KB pipeline with
no record of *what* was synced, *which version* of the content went into
Fuseki, or *where* it stopped.  A failed sync therefore looked exactly
like a successful one, and a re-ingest could silently publish stale
triples or duplicate them.

This module is the single place that answers:

* **Has the Dataset content changed?**  → :func:`compute_dataset_fingerprint`
* **What is the identity of the KB build?**  → :func:`compute_kb_version`
* **Which Fuseki graph belongs to this Dataset + KB version?**  →
  :func:`graph_uri_for`
* **How far did the last sync get?**  → :class:`KbSyncState`

The state lives next to the Dataset (``<dataset_dir>/.kb_state.json``) so
it survives process restarts and can be inspected without the web DB.
"""

from __future__ import annotations

__version__ = "2.0.0"

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

#: Bump when the KB build semantics change (mapping rules, ontology
#: version, triple layout).  A different version produces a different
#: named graph, so an old graph is never silently mixed with new data.
#:
#: ``kb-v4`` — the vocabulary mapping accepts *monolingual* headwords
#: (the textbook carries the Vietnamese gloss only in the Wordlist at the
#: back of the book, which is outside the ingested page range), and the
#: ``ex:translationVi`` shape constraint became optional because the
#: source does not contain a Vietnamese translation for those entries.
#: A graph built under ``kb-v3`` was validated against the *old*
#: constraints, so it must not be reused silently.
#:
#: ``kb-v5`` — the SHACL placement requirements are derived from the
#: shapes instead of a hard-coded classification set, and the orphan
#: guard drops a heading whose hierarchy container is missing.
#:
#: ``kb-v6`` — ``ex:sourcePdf`` is only emitted when the source PDF
#: label is inside the SHACL whitelist.  A source that cannot be
#: identified (e.g. a legacy Dataset that only stored ``<sha256>.pdf``)
#: now has *no* ``ex:sourcePdf`` instead of a placeholder value that
#: violates ``sh:in``.  The graph layout therefore changes for such
#: Datasets, so a graph built under ``kb-v5`` must not be reused
#: silently.
#:
#: ``kb-v8`` — the graph layout changes in three ways, so a ``kb-v7``
#: graph must not be reused silently:
#:
#: 1. the *parent → child* links are now derived and published
#:    (``ex:hasLesson``, ``ex:hasVocabulary``, ``ex:appearsOnPage`` …);
#:    before, the graph only carried the child → parent direction, so a
#:    consumer could not traverse the hierarchy downwards;
#: 2. ``ex:sourcePdf`` is constrained by a *pattern* instead of an
#:    enumeration of the volumes that exist today, and the catalogue of
#:    the series was completed (Grade 2 got its two Books, the series
#:    got its ``ex:hasGrade`` links) — a new volume no longer needs a
#:    shape edit;
#: 3. the SHACL shapes no longer enumerate the grade / book numbers, so
#:    the content of a grade outside the old 1–5 range is publishable.
#:
#: ``kb-v7`` — ``ex:translationVi`` no longer receives the *tail* of an
#: English enumeration.  ``RE_VOCAB_ENTRY`` splits a cell at its first
#: punctuation mark, so a chant cell such as ``"Eight, nine or ten."``
#: produced headword ``"Eight"`` and tail ``"nine or ten"``; the tail
#: was published under ``ex:translationVi`` — a property that means
#: "Vietnamese meaning".  The tail is now dropped (it continues the
#: enumeration, it is not a gloss) while the source-backed headword
#: stays, so the graph layout changes and a ``kb-v6`` graph must not be
#: reused silently.
#:
#: ``kb-v9`` — the hierarchy is no longer inverted.  The router used to
#: attach a heading to whichever heading came before it in the PDF, so an
#: incremental ingest (which starts in the middle of a book) published
#: ``Unit 10 belongsTo Lesson 3`` and ``Unit 10 partOfUnit Unit 10`` — a
#: unit that contains itself.  A heading is now attached to the nearest
#: container that may contain it (by the containment level of its
#: ontology class), and ``ex:belongsTo`` is only emitted for a class the
#: TBox declares in its ``rdfs:domain``.  The graph layout changes, so a
#: ``kb-v8`` graph must not be reused silently.
#:
#: ``kb-v10`` — the heading identity is scoped by Unit.  ``stable_key``
#: used to be derived from the heading text alone, so ``Lesson 1`` in
#: Unit 5 and ``Lesson 1`` in Unit 10 collapsed into one node (and
#: ``Lesson 2``/``Lesson 3`` collided across Units as well).  The
#: detector now (a) recognises the ``Unit N`` marker in the running head
#: and in the footer, (b) keys every Lesson by ``(unit, lesson)``, and
#: (c) emits one Unit node per Unit number instead of one per page.
#: The graph layout changes, so a ``kb-v9`` graph must not be reused
#: silently.
#:
#: ``kb-v11`` — ``ex:orderInBook`` is read from the catalogue of the
#: series instead of being counted among the Units of the ingested page
#: range.  A Dataset that covers only part of a book (Unit 5 and Unit 10
#: of a 10-unit volume) used to publish ``orderInBook = 1, 2`` — the
#: position inside the *subset* — while the catalogue publishes ``5, 10``
#: — the position inside the *Book*.  A consumer that joins the dataset
#: graph with the catalogue graph on ``ex:orderInBook`` therefore got the
#: wrong rows.  The graph layout changes, so a ``kb-v10`` graph must not
#: be reused silently.
#: ``kb-v12`` — the heading hierarchy is recovered from the evidence the
#: page itself carries, so a finite page range keeps the headings it
#: contains.  The detector used to require the *running head* to start
#: with the page number ("62 Unit 19 - Places of interest") and to join
#: a split banner only with the block that followed it.  On the real
#: Grade-5 book the running head keeps the page number in a separate
#: block ("60" + "Unit 19 - Places of interest") and the banner of page
#: 65 reads ``UNIT`` / ``our summer`` / ``20`` / ``holidays`` — the title
#: sits *between* the marker and its number.  Both forms were lost, so
#: the range published **no** Unit, **no** Lesson and **no** Track: the
#: 9 headings had no container and were dropped.
#:
#: The graph layout changes (the hierarchy links are now present), so a
#: ``kb-v11`` graph must not be reused silently.
#: ``kb-v13`` — an **entity** whose shape demands ``ex:partOfUnit``
#: (currently ``ex:Exercise`` and ``ex:PronunciationNote``) now carries
#: the link.  An entity never passes through the class router, so it had
#: no ``placement`` map and the triple builder published no
#: ``ex:partOfUnit`` for it: every Exercise of every Dataset violated
#: its shape (19 violations over the 5 Datasets of the store).  The Unit
#: is resolved from the hierarchy the source shows, and an entity whose
#: Unit cannot be resolved is dropped instead of published.
#:
#: The graph layout changes (the link is now present), so a ``kb-v12``
#: graph must not be reused silently.
#: ``kb-v14`` — the mapping table and the extractors agree again.  A
#: ``pronunciation`` record used to be published as an ``ex:GrammarPoint``
#: (the table said ``PronunciationNote``, the extractor built
#: ``GrammarPoint``), so the graph stated that a pronunciation note was a
#: grammar rule and the ``ex:PronunciationNote`` class was never
#: instantiated.  It is now published as an ``ex:PronunciationNote`` with
#: the ``skos:prefLabel`` and ``ex:pronunciationType`` its shape
#: requires, and the feature is taken from the text — nothing is
#: invented.  A ``phrase`` record is now published as an
#: ``ex:VocabularyItem`` instead of being reported as an unsupported
#: type.
#:
#: The graph layout changes (a new class is instantiated), so a
#: ``kb-v13`` graph must not be reused silently.
#: ``kb-v15`` — the mapping agrees with the declared shape again.
#: ``ex:VocabularyItemShape`` declares ``ex:translationVi`` as an
#: optional property; the mapping now emits it **only** when the
#: source record really carries a Vietnamese gloss (``label_alt``),
#: and never for an enumeration tail or an English sentence that the
#: OCR put in the same cell.
#:
#: The graphs published under ``kb-v11`` / ``kb-v12`` still carry
#: **5** stale ``ex:translationVi`` literals, **4** of which are not
#: translations at all (a publisher's blurb, an English sentence, an
#: enumeration tail).  The current build emits **0** for these five
#: Datasets — not because the gloss was dropped again, but because the
#: ingested page ranges hold no Vietnamese gloss (the Wordlist at the
#: back of the book is not part of them).  A republish therefore
#: *removes* the 4 wrong literals.
#:
#: The graph layout changes (the mapping is in sync with the declared
#: shape, and the entity / mapping fixes of the preceding phases were
#: never republished), so a ``kb-v14`` graph must not be reused
#: silently.
#:
#: ``kb-v16`` — the hierarchy is corrected on two points.
#:
#: 1. **The "Project" heading is published.**  ``project`` is part of
#:    the detector's structural vocabulary, but ``CLASS_FOR_HEADING`` in
#:    :mod:`src.structure.class_router` had no entry for it, so the
#:    router skipped it (``if cls is None: continue``): the heading
#:    vanished from the graph **without being counted** — it appeared
#:    neither in ``dropped_orphans`` nor in any loss counter.  Every
#:    "Project" of the corpus was lost that way.  The Project is now
#:    mapped to ``ex:Section`` (it is a supplementary part of a Unit, at
#:    the same level as a Review or a Fun Time) and its instance key is
#:    scoped by the unit, so the Projects of two units are two instances
#:    instead of one.
#:
#: 2. **The parent of a node respects the range of ``ex:belongsTo``.**
#:    The TBox declares ``ex:belongsTo`` with
#:    ``rdfs:range ex:Unit, ex:Lesson``.  The router used the
#:    containment *depth* of the classes alone, so it attached an
#:    Activity to the Section that preceded it ("Project", "Review") and
#:    published ``ex:Activity ex:belongsTo ex:Section`` — a relation the
#:    ontology forbids and that **no** SHACL shape constrains, so the
#:    gate stayed green while the hierarchy was wrong.  The router now
#:    reads the range from the TBox (:mod:`src.ontology.constraints`)
#:    and skips a container the property may not point at.
#:
#: The graph layout changes (new instances, corrected parent links), so a
#: ``kb-v15`` graph must not be reused silently.
#:
#: ``kb-v17`` — the mapping stage publishes **no** Track entity.
#:
#: A Track section is *structure*: the class router builds the
#: ``ex:Track`` node and resolves the ``ex:partOfUnit`` (-> ``ex:Unit``)
#: and ``ex:belongsTo`` (-> ``ex:Lesson``) links that ``ex:TrackShape``
#: demands.  The mapping stage built a **second** identity for the same
#: line, and that identity could never satisfy the shape (an entity
#: never passes through the router, so it carries neither link) — while
#: sharing the node's instance URI, which put two different
#: ``ex:labelEn`` values on one instance.
#:
#: The Track extractor is therefore removed from the mapping stage and
#: the numbered form of the banner ("Track 7") is recognised by the
#: heading detector, so the banner reaches the graph as the node it
#: always had to be.  The graph layout does not change (the same Track
#: instances, now with exactly one label), but the *source* of the
#: instance is the only one, so a ``kb-v16`` graph must not be reused
#: silently.
#:
#: PHASE 28 changes what the **word list** of a Dataset holds, so the
#: graph content changes too: the word cards of the activities are
#: published again ("a red pen", "school playground", "teddy bear"),
#: and the rows that are not vocabulary (a map legend, a phonics badge,
#: the answer of a tick exercise, a fill-in-the-blank, a piece of a
#: word of the *write the missing letter* activity) are not.  A
#: ``kb-v17`` graph must not be reused for that content either.
#:
#: ``kb-v19`` — the **TBox domains** were widened to cover every class
#: the runtime actually uses (2026-11-08, M03-T01).  Ten properties
#: carried a domain that did not list the classes the mapping publishes
#: them on, so the ontology forbade relations the graph legitimately
#: held (``ex:relatedTo`` on a PronunciationNote, ``ex:sourceBlock`` on
#: a SentencePattern, ``ex:partOfGrade`` on a Lesson, …).  The *graph*
#: is unchanged — measured: all 5 Datasets rebuild to byte-identical
#: triples — but the **constraint semantics** changed, so a graph built
#: under the old TBox must not be reused silently.
#
#: ``kb-v20`` — the **word list** changed (2026-11-08, M01-T01).  The
#: vocabulary gate now reads a printed pair as one cell that holds a
#: headword **and** its owner ("blue ruler / Ann's"), so the headword
#: reaches the graph under its own label instead of being dropped; and
#: the cells that carry an **exercise marker** ("1. a book", "a.blue",
#: "3.a") are no longer published as vocabulary entries.  Measured on
#: the canonical corpus: the published vocabulary changes in both
#: directions, so a ``kb-v19`` graph must not be reused for it.
#:
#: ``kb-v21`` — the **dialogue turns** changed (2026-11-09, M01-T03).
#: Two entries printed one below the other ("3. A: What colour" /
#: "B: They're", "Food: (4)" / "Hotel: (5)") are two records, not one:
#: the assembly used to join them, which destroyed the question/answer
#: pair and hid the second entry from the graph.  Measured on the
#: canonical corpus: 4 merged entities become 8 separate ones
#: (+56 / −28 triples), so a ``kb-v20`` graph must not be reused.
#:
#: ``kb-v22`` — the **page provenance** of a vocabulary item changed
#: (2026-11-09, M03.3).  A word printed on several pages keeps ONE
#: identity, but the graph now also publishes the extra pages through
#: ``ex:appearsOnPage`` — before, the deduplication dropped every
#: occurrence after the first, so "which words are on page 74?" answered
#: with the words of an earlier page.  Measured on the canonical corpus:
#: +103 triples (all of them ``ex:appearsOnPage``), no triple removed,
#: so a ``kb-v21`` graph must not be reused.
# kb-v23: semantic identity now distinguishes source-scoped collisions
# and respects reviewed POS/Word Sense. This changes generated RDF resource
# identities even when Dataset content is unchanged. Do not reuse kb-v22 graphs.
KB_BUILD_VERSION = "kb-v23"

#: Prefix of the named graph that carries the KB of a Dataset.
GRAPH_PREFIX = "urn:alphamini:kb:"


# ---------------------------------------------------------------------------
# Stage states
# ---------------------------------------------------------------------------


class Stage(str, Enum):
    """The stages of the Dataset → Fuseki pipeline.

    The names match the pipeline the user specified; the web job status is
    derived from the *last successful* stage, so a job never reports
    ``SUCCESS`` before the Fuseki read-back passed.
    """

    INGESTION_COMPLETE = "INGESTION_COMPLETE"
    QUALITY_GATE_PASSED = "QUALITY_GATE_PASSED"
    NLP_COMPLETE = "NLP_COMPLETE"
    OWL_LOADED = "OWL_LOADED"
    SHACL_VALIDATED = "SHACL_VALIDATED"
    MAPPING_COMPLETE = "MAPPING_COMPLETE"
    LINKING_COMPLETE = "LINKING_COMPLETE"
    TRIPLES_GENERATED = "TRIPLES_GENERATED"
    FUSEKI_SYNCED = "FUSEKI_SYNCED"
    KB_READY = "KB_READY"
    FAILED = "FAILED"


#: Stages that must have completed before the KB may be published.
REQUIRED_STAGES_BEFORE_UPLOAD: tuple[Stage, ...] = (
    Stage.INGESTION_COMPLETE,
    Stage.QUALITY_GATE_PASSED,
    Stage.TRIPLES_GENERATED,
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Fingerprint / identity
# ---------------------------------------------------------------------------


def compute_dataset_fingerprint(dataset_json: dict) -> str:
    """Content fingerprint of a Dataset.

    The fingerprint covers the *content* only: every block's id, its
    cleaned text and its typed classification.  It deliberately ignores
    page range, job id and write timestamps, so the same content always
    yields the same fingerprint regardless of how many times or in which
    order the pages were ingested.

    Args:
        dataset_json: the parsed ``dataset.json``.

    Returns:
        64-char hex digest.
    """
    hasher = hashlib.sha256()
    for page in sorted(
        dataset_json.get("pages", []), key=lambda p: str(p.get("page_number"))
    ):
        page_num = page.get("page_number")
        hasher.update(f"page:{page_num}\n".encode("utf-8"))
        for block in _sorted_blocks(page.get("blocks", []) or []):
            hasher.update(
                "|".join(
                    [
                        str(block.get("block_id", "")),
                        str(block.get("text", "")),
                        str(block.get("content_type", "")),
                        str(block.get("parent_block_id", "")),
                    ]
                ).encode("utf-8")
            )
            hasher.update(b"\n")
    return hasher.hexdigest()


def _sorted_blocks(blocks: list[dict]) -> list[dict]:
    """Order the blocks of a page by their reading order.

    The fingerprint must not depend on the order in which the blocks
    happen to be listed in ``dataset.json`` — only on their content and
    their position on the page.
    """

    def key(index: int, block: dict) -> tuple[int, float, int]:
        layout = block.get("layout") or {}
        order = layout.get("reading_order")
        try:
            order = int(order)
        except (TypeError, ValueError):
            order = index
        bbox = layout.get("bbox") or []
        y = float(bbox[1]) if len(bbox) > 1 else 0.0
        return (order, y, index)

    indexed = list(enumerate(blocks))
    indexed.sort(key=lambda pair: key(pair[0], pair[1]))
    return [block for _, block in indexed]


def compute_kb_version(
    dataset_fingerprint: str,
    *,
    build_version: str = KB_BUILD_VERSION,
) -> str:
    """Identity of the KB build derived from the Dataset content.

    Same content + same build version ⇒ same KB version ⇒ same named
    graph.  A changed Dataset produces a different version, which is how
    a stale graph is detected and replaced.
    """
    return f"{build_version}:{dataset_fingerprint[:16]}"


def graph_uri_for(dataset_id: str, kb_version: str, *, stamp: str | None = None) -> str:
    """Named graph URI for one Dataset + KB build.

    The dataset id is part of the URI so two different PDFs never share a
    graph, and the KB version is part of it so a rebuilt Dataset gets a
    fresh graph instead of mixing old and new triples.

    Args:
        dataset_id: the dataset identity (``ds-...``).
        kb_version: the KB build identity (contains the content fingerprint).
        stamp: optional UTC timestamp (``20261024T015000Z``) appended as a
            suffix.  It makes the graphs sortable by age, which is what
            lets the query layer pick the most recent dataset when the
            user does not name one.
    """
    base = f"{GRAPH_PREFIX}{dataset_id}:{kb_version}"
    if stamp:
        return f"{base}:{stamp}"
    return base


def source_graph_uri(dataset_id: str) -> str:
    """Stable per-Dataset graph URI (no version).

    Used when the policy is "one graph per Dataset": the graph is dropped
    and rewritten when the content changes.
    """
    return f"{GRAPH_PREFIX}{dataset_id}"


# ---------------------------------------------------------------------------
# Stage ledger
# ---------------------------------------------------------------------------


@dataclass
class StageRecord:
    """One stage attempt."""

    stage: str
    status: str = "pending"  # pending | success | failed | skipped
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    error: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class KbSyncState:
    """Persisted state of the Dataset → Fuseki sync.

    Stored as ``<dataset_dir>/.kb_state.json``.
    """

    dataset_id: str
    source_sha256: str
    dataset_fingerprint: str | None = None
    kb_version: str | None = None
    graph_uri: str | None = None
    kb_build_version: str = KB_BUILD_VERSION
    triple_count: int | None = None
    node_count: int | None = None
    entity_count: int | None = None
    shacl_conforms: bool | None = None
    shacl_violations: int | None = None
    last_successful_sync: str | None = None
    last_error_stage: str | None = None
    last_error: str | None = None
    stages: dict[str, dict[str, Any]] = field(default_factory=dict)
    updated_at: str = field(default_factory=_now)

    # -- stage bookkeeping ------------------------------------------------

    def record_stage(
        self,
        stage: Stage,
        status: str,
        *,
        error: str | None = None,
        duration_ms: int | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Record the outcome of one stage."""
        previous = self.stages.get(stage.value, {})
        record = StageRecord(
            stage=stage.value,
            status=status,
            started_at=previous.get("started_at") or _now(),
            finished_at=_now(),
            duration_ms=duration_ms,
            error=error,
            detail=detail or {},
        )
        self.stages[stage.value] = asdict(record)
        if status == "failed":
            self.last_error_stage = stage.value
            self.last_error = error
        else:
            # A stage that succeeds (or is skipped) after a previous
            # failure must clear that failure.  Otherwise the ledger
            # contradicts itself: the per-stage record says "success"
            # while the top-level ``last_error`` still points at the
            # same stage.  That happens on every retry of a failed job,
            # and it makes the persisted state unusable as a status
            # source — an operator would read "SHACL validation failed"
            # from a graph that was published after SHACL passed.
            if self.last_error_stage == stage.value:
                self.last_error_stage = None
                self.last_error = None
            if status == "success" and stage is Stage.FUSEKI_SYNCED:
                self.last_successful_sync = record.finished_at
            elif status == "success" and stage is Stage.KB_READY:
                # The pipeline ran to the end: no stage is failing any
                # more, so a residual error from an earlier run must not
                # survive in the state file.
                self.last_error_stage = None
                self.last_error = None
        self.updated_at = _now()

    def stage_status(self, stage: Stage) -> str:
        return self.stages.get(stage.value, {}).get("status", "pending")

    def completed_stages(self) -> list[str]:
        return [
            name
            for name, rec in self.stages.items()
            if rec.get("status") == "success"
        ]

    def failed_stage(self) -> str | None:
        return self.last_error_stage

    def clear_resolved_error(self) -> bool:
        """Drop a top-level error whose stage is no longer failing.

        The ledger keeps the *last* failure, but a stage that ran
        again afterwards and succeeded makes that failure obsolete.
        This is the single place that decides whether the two views
        agree, so the state file can never say "success" for a stage
        while still advertising that same stage as the failure.

        Returns True when something was cleared.
        """
        stage = self.last_error_stage
        if stage is None and self.last_error is None:
            return False
        if stage is not None:
            recorded = self.stages.get(stage, {}).get("status")
            if recorded == "failed":
                # The stage really is failing — keep the error.
                return False
        self.last_error_stage = None
        self.last_error = None
        return True

    def is_synced_for(self, fingerprint: str, kb_version: str) -> bool:
        """True when the current content is already published.

        Used to skip a redundant rebuild (idempotency) and to decide
        whether a rebuild is required.
        """
        return (
            self.dataset_fingerprint == fingerprint
            and self.kb_version == kb_version
            and self.stage_status(Stage.FUSEKI_SYNCED) == "success"
            and self.graph_uri is not None
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["updated_at"] = self.updated_at
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KbSyncState":
        known = {
            k: v
            for k, v in data.items()
            if k in cls.__dataclass_fields__  # type: ignore[attr-defined]
        }
        return cls(**known)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

STATE_FILENAME = ".kb_state.json"


def state_path(dataset_dir: Path) -> Path:
    return Path(dataset_dir) / STATE_FILENAME


def load_kb_state(dataset_dir: Path) -> KbSyncState | None:
    """Load the KB sync state of a dataset directory, or ``None``."""
    path = state_path(dataset_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("kb_state: cannot read %s: %s", path, exc)
        return None
    try:
        return KbSyncState.from_dict(data)
    except TypeError as exc:
        log.warning("kb_state: malformed %s: %s", path, exc)
        return None


def save_kb_state(dataset_dir: Path, state: KbSyncState) -> None:
    """Persist the KB sync state atomically."""
    path = state_path(dataset_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    state.updated_at = _now()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(path)


__all__ = [
    "KB_BUILD_VERSION",
    "GRAPH_PREFIX",
    "REQUIRED_STAGES_BEFORE_UPLOAD",
    "Stage",
    "StageRecord",
    "KbSyncState",
    "compute_dataset_fingerprint",
    "compute_kb_version",
    "graph_uri_for",
    "source_graph_uri",
    "load_kb_state",
    "save_kb_state",
    "state_path",
]
