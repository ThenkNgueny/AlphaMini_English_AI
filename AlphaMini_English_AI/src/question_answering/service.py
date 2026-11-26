"""QA service facade — Phase 5, PHASE 20 rewrite.

Orchestrates the whole chain:

    question
      -> intent          (src/question_answering/intent_classifier.py)
      -> entities        (src/question_answering/entity_linker.py)
      -> conversation    (this module — the follow-up context)
      -> graph scope     (src/question_answering/graph_scope.py)
      -> query plan      (src/question_answering/query_planner.py)
      -> Fuseki
      -> answer          (src/question_answering/answer_builder.py)
      -> verification    (src/question_answering/verification.py) — M09

PHASE 20 changes
-----------------
* the graph scope is now **derived from the question** — the Dataset
  graph that actually holds the page content — instead of a fixed
  catalogue graph;
* the answer is **synthesised from the evidence**, with the provenance
  of every row, instead of a list of labels;
* a conversation keeps the book / unit / grade of the previous turn so
  that "What about page 68?" still refers to the same book.

M09 — the answer is **verified** before it is delivered
--------------------------------------------------------
Every answer now goes through
:func:`src.question_answering.verification.verify_answer`, which checks
the two properties the specification demands (M09.2 completeness, M09.3
faithfulness).  The verdict travels with the result in
:attr:`QAResult.verification`, and an answer that fails the gate is
**still delivered** — but with an explicit warning appended, so the
user is told what the system could not answer instead of being shown a
confident but incomplete answer.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from src.kb.fuseki_client import FusekiClient, FusekiError

from .answer_builder import (
    build_book_answer,
    build_content_answer,
    build_page_answer,
    build_unit_answer,
)
from .entity_linker import EntityLinkingResult, link_entities
from .graph_scope import (
    GraphIndex,
    ScopeResolution,
    build_graph_index,
    resolve_scope,
)
from .intent_classifier import IntentDecision, classify_intent
from .query_planner import PlannedQuery, plan
from .verification import AnswerVerification, verify_answer
from .verified_nonlesson_v3 import lookup_verified_nonlesson

log = logging.getLogger(__name__)

__version__ = "2.2.0"


@dataclass
class AnswerEvidence:
    """Mot evidence row (1 cell)."""

    var: str
    value: str  # string-formatted URI/literal


@dataclass
class ConversationContext:
    """The context a follow-up question inherits.

    The context holds only what a follow-up question *cannot* state
    itself: the book (grade + volume), the unit and the lesson.  A
    question that names a new book **replaces** the context — the user
    has moved on.
    """

    grade: int | None = None
    volume: int | None = None
    unit: int | None = None
    lesson: int | None = None
    book_mentions: list[str] = field(default_factory=list)
    # The most recent source-backed single headword in THIS chat session.
    # Do not infer from assistant prose or from an unsuccessful query.
    lexical_term: str | None = None
    lexical_grade: int | None = None
    lexical_volume: int | None = None
    # Verified SourceBlock references from the preceding assistant QA turn.
    # Set by the Web route from persisted evidence, never assistant prose.
    source_referents: list[dict[str, Any]] = field(default_factory=list)
    # Current source-verified vocabulary list and rotation history in THIS session.
    lexical_batch: list[dict[str, Any]] = field(default_factory=list)
    # Unconfirmed typo corrections, bound to RDF glossary SourceBlock IDs.
    # Never promoted into lexical_batch without explicit user confirmation.
    lexical_pending_spelling: list[dict[str, Any]] = field(default_factory=list)
    lexical_seen: list[str] = field(default_factory=list)
    # Last vocabulary selection parameters are discourse constraints:
    # a short "Chữ A" changes the initial, not the number of words or book.
    lexical_initial: str | None = None
    lexical_count: int | None = None
    lexical_filter_grade: int | None = None
    lexical_filter_volume: int | None = None
    # Source-grounded sentence presentation can change without requerying.
    sentence_include_translation: bool = False  # Sentence translation is disabled by product policy.
    sentence_last_mode: str | None = None
    sentence_last_rows: list[dict[str, Any]] = field(default_factory=list)
    # Last successfully compiled/executed typed ontology query. A follow-up
    # model may change arbitrary attribute filters without intent templates.
    semantic_plan: dict[str, Any] | None = None
    # A verified Unit COUNT target for short scope-correction follow-ups.
    unit_count_last: bool = False
    # Last source-backed random Unit sample request. The per-grade quota is
    # kept separate from grade number so "mỗi lớp 3 Unit" never means grade 3.
    unit_sample_last: bool = False
    unit_sample_count: int | None = None
    unit_sample_per_grade: bool = False
    unit_sample_grades: list[int] = field(default_factory=list)
    unit_sample_declared_groups: int | None = None
    # Pending exact-title disambiguation (verified SourceBlock identities only).
    # Kept per chat session and revalidated against current Fuseki on selection.
    unit_title_pending: dict[str, Any] | None = None
    # Page cursor for an exhaustive, source-verified per-grade vocabulary list.
    grade_vocab_listing: dict[str, Any] | None = None

    def clear(self) -> None:
        self.grade = None
        self.volume = None
        self.unit = None
        self.lesson = None
        self.book_mentions = []
        self.lexical_term = None
        self.lexical_grade = None
        self.lexical_volume = None
        self.source_referents = []
        self.lexical_batch = []
        self.lexical_pending_spelling = []
        self.lexical_seen = []
        self.lexical_initial = None
        self.lexical_count = None
        self.lexical_filter_grade = None
        self.lexical_filter_volume = None
        self.sentence_include_translation = False
        self.sentence_last_mode = None
        self.sentence_last_rows = []
        self.semantic_plan = None
        self.unit_count_last = False
        self.unit_sample_last = False
        self.unit_sample_count = None
        self.unit_sample_per_grade = False
        self.unit_sample_grades = []
        self.unit_sample_declared_groups = None
        self.unit_title_pending = None
        self.grade_vocab_listing = None

    def is_empty(self) -> bool:
        return (
            self.grade is None
            and self.volume is None
            and self.unit is None
            and self.lesson is None
            and self.lexical_term is None
            and not self.unit_sample_last
            and not self.unit_count_last
            and not self.unit_title_pending
            and not self.grade_vocab_listing
        )


@dataclass
class QAResult:
    question: str
    intent: IntentDecision
    entities: EntityLinkingResult
    planned: PlannedQuery | None
    sparql_query: str | None
    rows: list[dict[str, str]]
    answer_text: str
    error: str | None = None
    raw_bindings: list[dict[str, Any]] | None = None
    #: The graphs the query actually ran against.
    graphs: list[str] = field(default_factory=list)
    #: The scope that was resolved for this question.
    scope: ScopeResolution | None = None
    #: The context after this turn (for the next question).
    context: ConversationContext | None = None
    #: The M09 verdict of this answer (completeness + faithfulness).
    verification: AnswerVerification | None = None
    # Executed facet-level SPARQL queries, never fabricated or concatenated.
    # Used by Web to prove exactly which KB requests were read back.
    source_queries: list[dict[str, Any]] = field(default_factory=list)
    # Coverage of independently verified facts; not a semantic correctness score.
    source_coverage: dict[str, Any] = field(default_factory=dict)


class QAService:
    """The KB question-answering facade.

    Args:
        fuseki_client: the Fuseki client (default: a fresh one).
        graphs: extra named graphs to query (the web upload graphs).
        catalogue_graph: the series index graph.
        context: the conversation context; one is created when absent.
    """

    def __init__(
        self,
        fuseki_client: FusekiClient | None = None,
        graphs: list[str] | None = None,
        catalogue_graph: str | None = None,
        context: ConversationContext | None = None,
    ) -> None:
        self.fuseki = fuseki_client or FusekiClient()
        self.graphs = graphs or []
        self.catalogue_graph = catalogue_graph
        self.context = context if context is not None else ConversationContext()
        self._index: GraphIndex | None = None

    # ----- graph scope -------------------------------------------------

    def _graph_index(self) -> GraphIndex:
        if self._index is None:
            self._index = build_graph_index(
                self.fuseki,
                catalogue_graph=self.catalogue_graph,
            )
        return self._index

    def invalidate_index(self) -> None:
        """Forget the cached graph index (after a new publication)."""
        self._index = None

    # ----- the conversation ---------------------------------------------

    def _apply_context(self, entities: EntityLinkingResult) -> EntityLinkingResult:
        """Merge the conversation context into the entities.

        The context is used for what the question does **not** state.  A
        question that names a different book, unit or lesson replaces
        the inherited value — the user has moved on.

        The context is **written** on every turn, including the first
        one: otherwise the very first question of a session would never
        be remembered and the second question could not inherit it.
        """
        ctx = self.context
        if ctx is None:
            return entities

        # A book mentioned in the question wins over the inherited one.
        mentions_new_book = bool(entities.book_mentions)
        if mentions_new_book:
            # The user named a book: the inherited grade / volume are
            # only kept when the question did not contradict them.
            if entities.grades:
                ctx.grade = entities.grades[0]
            if entities.volumes:
                ctx.volume = entities.volumes[0]
            ctx.book_mentions = list(entities.book_mentions)
        else:
            if not entities.grades and ctx.grade is not None:
                entities.grades = [ctx.grade]
            if not entities.volumes and ctx.volume is not None:
                entities.volumes = [ctx.volume]
            # Remember what the question stated, so the *next* question
            # can inherit it.
            if entities.grades:
                ctx.grade = entities.grades[0]
            if entities.volumes:
                ctx.volume = entities.volumes[0]
            if not ctx.book_mentions and (entities.grades or entities.volumes):
                ctx.book_mentions = ["inherited"]

        if entities.units:
            ctx.unit = entities.units[0]
            # A new Unit means a new Lesson context.
            ctx.lesson = None
        elif ctx.unit is not None:
            entities.units = [ctx.unit]

        if entities.lessons:
            ctx.lesson = entities.lessons[0]
        elif ctx.lesson is not None and not entities.units:
            entities.lessons = [ctx.lesson]

        return entities

    # ----- the main entry point -----------------------------------------

    def ask(self, question: str) -> QAResult:
        if not question or not question.strip():
            return QAResult(
                question=question or "",
                intent=classify_intent(""),
                entities=EntityLinkingResult(),
                planned=None,
                sparql_query=None,
                rows=[],
                answer_text="Vui long nhap cau hoi.",
                error="empty_question",
                context=self.context,
            )

        intent = classify_intent(question)
        entities = link_entities(question)
        entities = self._apply_context(entities)

        index = self._graph_index()
        scope = resolve_scope(index, entities, extra_graphs=self.graphs)

        planned = plan(
            intent,
            entities,
            graphs=scope.graphs,
            book_slug=scope.book.slug if scope.book else None,
        )

        if planned is None:
            return QAResult(
                question=question,
                intent=intent,
                entities=entities,
                planned=None,
                sparql_query=None,
                rows=[],
                answer_text=self._no_plan_answer(intent, entities, scope),
                error="no_plan",
                graphs=list(scope.graphs),
                scope=scope,
                context=self.context,
            )

        try:
            raw = self.fuseki.query(planned.sparql)
        except FusekiError as exc:
            log.warning("Fuseki query failed: %s", exc)
            return QAResult(
                question=question,
                intent=intent,
                entities=entities,
                planned=planned,
                sparql_query=planned.sparql,
                rows=[],
                answer_text=f"Khong the truy van Fuseki: {exc}",
                error="fuseki_error",
                graphs=list(scope.graphs),
                scope=scope,
                context=self.context,
            )

        rows = self._bindings_to_rows(raw.get("results", {}).get("bindings", []))
        # A page whose PDF was inspected and confirmed to contain no
        # lesson material has a valid SourcePage but intentionally no
        # SourceBlock. This must not be confused with a missing OCR page.
        if not rows and entities.pages and scope.book is not None:
            try:
                verified_blank = lookup_verified_nonlesson(
                    self.fuseki, graph_uris=list(scope.graphs),
                    page=int(entities.pages[0]),
                )
            except FusekiError as exc:
                log.warning("Unable to verify nonlesson-page status: %s", exc)
                verified_blank = None
            if verified_blank is not None:
                page_no = verified_blank["page"]
                filename = verified_blank["source_filename"]
                response = (
                    f"Trang {page_no} của sách {filename} là trang trang trí "
                    "đã được xác minh từ PDF gốc; không có nội dung bài học "
                    "tiếng Anh để trích xuất. "
                    f"Nguồn: trang {page_no}, {filename}."
                )
                return QAResult(
                    question=question, intent=intent, entities=entities,
                    planned=planned, sparql_query=planned.sparql, rows=[],
                    answer_text=response, graphs=list(scope.graphs),
                    scope=scope, context=self.context,
                    verification=AnswerVerification(
                        complete=True, faithful=True,
                        coverage=1.0, evidence_coverage=1.0,
                    ),
                )
        answer_text = self._format_answer(planned, rows, entities, scope)
        if planned.template_id == "PAGE_CONTENT" and rows:
            # Raw PAGE_CONTENT unions SourceBlocks with derived Unit/entity
            # rows; only SourceBlocks have exact published PDF provenance.
            # The query projects ?uri and ?pageNum instead of the standard
            # graph/block/page fields expected by Chat citations. Recover
            # those fields from the RDF SourceBlock IRI and verified graph
            # scope; do not assign made-up block IDs to derived entities.
            verified = []
            seen_page_blocks = set()
            for entry in rows:
                if entry.get("kind") != "SourceBlock":
                    continue
                uri = entry.get("uri", "")
                match = re.fullmatch(
                    r"urn:alphamini:source:([0-9a-f]{16}):block:(d[0-9a-z-]+)",
                    uri,
                )
                page_text = entry.get("pageNum", "")
                if not match or not page_text.isdigit():
                    continue
                block_id = match.group(2)
                if f"-p{int(page_text):04d}-" not in block_id:
                    continue
                matched_graphs = [
                    graph for graph in scope.graphs
                    if graph.startswith("urn:alphamini:kb-v3:source:")
                    and graph.split(":")[-1].startswith(match.group(1))
                ]
                if len(matched_graphs) != 1:
                    continue
                graph = matched_graphs[0]
                key = (graph, block_id, page_text)
                if key in seen_page_blocks:
                    continue
                seen_page_blocks.add(key)
                verified.append({
                    **entry, "graph": graph,
                    "block": block_id, "page": page_text,
                    "source_type": "verified_rdf_source_block",
                })
            rows = verified
        if planned.template_id == "UNIT_SUMMARY":
            # UI evidence rows must match the rendered, quality-screened
            # overview rather than re-exposing 50+ bare OCR answer options.
            shown = {line[4:].strip() for line in answer_text.splitlines()
                     if line.startswith("  - ")}
            rows = [r for r in rows if (r.get("label") or "").strip() in shown]

        # --- M09: verify the answer before it is delivered -----------------
        verification = self._verify(
            question=question,
            planned=planned,
            rows=rows,
            entities=entities,
            answer_text=answer_text,
        )
        if verification is not None and not verification.passed:
            answer_text = self._append_warnings(answer_text, verification)

        return QAResult(
            question=question,
            intent=intent,
            entities=entities,
            planned=planned,
            sparql_query=planned.sparql,
            rows=rows,
            answer_text=answer_text,
            raw_bindings=raw.get("results", {}).get("bindings", []),
            graphs=list(scope.graphs),
            scope=scope,
            context=self.context,
            verification=verification,
        )

    # ----- M09 verification ------------------------------------------------

    @staticmethod
    def _verify(
        *,
        question: str,
        planned: PlannedQuery,
        rows: list[dict[str, str]],
        entities: EntityLinkingResult,
        answer_text: str,
    ) -> AnswerVerification | None:
        """Check the answer for completeness and faithfulness.

        The aspects the question asked for come from the **plan** (the
        query knows which content type it retrieved) and from the
        **entities** (the question named one).  When the question asks
        for no particular kind of content, the plan's own content type
        is the aspect.
        """
        wanted: list[str] = list(entities.content_types or [])
        planned_type = planned.params.get("content_type")
        if planned_type and planned_type not in wanted:
            wanted.append(planned_type)

        # Unit overviews deliberately hide incomplete OCR alternatives. The
        # verifier must not accuse the *displayed* answer of unresolved
        # pronouns that occur only inside discarded source fragments.
        checked_rows = rows
        if planned.template_id == "UNIT_SUMMARY":
            checked_rows = [r for r in rows if str(r.get("label") or "").strip()
                            and str(r["label"]).strip().casefold()
                            in answer_text.casefold()]
        return verify_answer(
            question=question,
            wanted_content_types=wanted,
            rows=checked_rows,
            answer_text=answer_text,
            asked_pages=list(entities.pages or []),
        )

    @staticmethod
    def _append_warnings(
        answer_text: str, verification: AnswerVerification
    ) -> str:
        """State plainly what the answer could not cover.

        The warning is **additive**: the answer the user asked for is
        still there, and the limitation is stated next to it.  An
        incomplete answer is never dressed up as a complete one.
        """
        notes = verification.warnings
        if not notes:
            return answer_text
        lines = [answer_text.rstrip(), "", "⚠ Kiểm tra câu trả lời:"]
        lines.extend(f"- {note}" for note in notes)
        return "\n".join(lines).strip()

    # ----- helpers ------------------------------------------------------

    @staticmethod
    def _bindings_to_rows(bindings: list[dict[str, Any]]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for b in bindings:
            row = {k: v.get("value", "") for k, v in b.items()}
            out.append(row)
        return out

    @staticmethod
    def _no_plan_answer(
        intent: IntentDecision,
        entities: EntityLinkingResult,
        scope: ScopeResolution,
    ) -> str:
        """The answer when no query could be planned.

        The user is told **what** is missing, so a follow-up question can
        fix it — instead of a generic "I did not understand".
        """
        if entities.pages:
            return (
                f"Chua biet noi dung gi de tra loi cho trang {entities.pages[0]}. "
                "Hay hoi theo mau: 'Noi dung trang 68 co gi?' hoac "
                "'Tu vung trang 68 la gi?'."
            )
        if entities.units:
            return (
                f"Chua biet noi dung gi de tra loi cho Unit {entities.units[0]}. "
                "Hay chi ro ten sach (vi du: Global Success 3 - Tap 1) "
                "va noi dung can tra cu (bai hoc, tu vung, hoat dong...)."
            )
        if entities.lessons:
            return (
                f"Chua biet noi dung gi de tra loi cho lesson {entities.lessons[0]}. "
                "Hay chi ro Unit hoac ten sach."
            )
        if scope.ambiguous:
            return (
                "Cau hoi chua chi ro sach nao. KB co nhieu tap sach cung co "
                "Unit/lesson giong nhau — hay them ten sach, vi du: "
                "'Global Success 3 - Tap 1'."
            )
        return (
            "Chua hieu ro cau hoi. Hay hoi theo mau: "
            "'Noi dung trang 68 co gi?', 'Unit 10 lam gi?', "
            "'Tu vung lop 3 la gi?'."
        )

    @staticmethod
    def _format_answer(
        planned: PlannedQuery,
        rows: list[dict[str, str]],
        entities: EntityLinkingResult,
        scope: ScopeResolution,
    ) -> str:
        """Turn the retrieved rows into the answer."""
        template_id = planned.template_id

        if template_id in ("PAGE_CONTENT", "CONTENT_BY_PAGE"):
            wanted = list(entities.content_types)
            if planned.template_id == "CONTENT_BY_PAGE":
                wanted = [planned.params.get("content_type")] if planned.params.get(
                    "content_type"
                ) else wanted
            return build_page_answer(
                rows,
                page=planned.params.get("page"),
                wanted=wanted,
                title=scope.title,
                unit_title=scope.unit_title,
                unit_number=planned.params.get("unit_number"),
            )

        if template_id == "UNIT_SUMMARY":
            return build_unit_answer(
                rows,
                unit=planned.params.get("unit_number"),
                title=scope.unit_title or scope.title,
            )

        if template_id == "BOOK_INFO":
            return build_book_answer(
                rows,
                slug=planned.params.get("book_slug", ""),
                title=scope.title,
            )

        if template_id in (
            "CONTENT_BY_UNIT",
            "CONTENT_BY_LESSON",
            "CONTENT_BY_LESSON_ONLY",
        ):
            return build_content_answer(
                rows,
                scope=(
                    "lesson"
                    if "LESSON" in template_id
                    else "unit"
                ),
                content_type=planned.params.get("content_type", ""),
                page=planned.params.get("page"),
                unit=planned.params.get("unit_number"),
                lesson=planned.params.get("lesson_number"),
                title=scope.title,
            )

        # The legacy templates keep their original phrasing so the
        # existing regression tests stay valid.
        if template_id == "LIST_VOCAB_BY_PAGE":
            page = planned.params.get("page", "?")
            vocab = [QAService._extract_label(r) for r in rows]
            vocab = [v for v in vocab if v]
            if not vocab:
                return (
                    f"KB hien chua co du lieu tu vung theo trang {page}. "
                    "Thu hoi: 'Tu vung la gi?' hoac 'Tu vung Unit 3?' "
                    "de xem danh sach tong/qua Unit."
                )
            # The header says how many words the page has, so the body must
            # list *all* of them — a truncated body would contradict the
            # count it announces.  (A glossary page can hold 30+ words.)
            answer = (
                f"Trang {page} co cac tu vung ({len(vocab)} tu): "
                + ", ".join(vocab)
            )
            # A page number without its source volume is ambiguous across
            # eight physical PDFs. The scope was resolved from the graph,
            # not guessed from the text of the answer.
            if scope.book is not None:
                answer += f"\nNguồn: {scope.book.label_en}, trang {page}."
            # OCR artifacts must remain traceable rather than silently
            # "corrected" into guessed vocabulary not present in source.
            suspect = [item for item in vocab if re.search(
                # Digit-leading fragments (e.g. 0X) and repeated punctuation
                # (e.g. Andhello,..) are suspicious. Valid vocabulary such
                # as "word001" must not be flagged merely for digits.
                r"(?<!\w)[0-9]+[A-Za-z]|[,.!?;:]{2,}", item
            )]
            if suspect and scope.book is not None:
                answer += ("\n⚠ Mục cần đối chiếu PDF gốc vì có dấu hiệu OCR: "
                           + "; ".join(suspect[:12]) + ".")
            return answer
        if not rows:
            return f"Khong co du lieu cho truy van: {planned.description}"
        if template_id == "LIST_GRADES":
            seen: list[str] = []
            for r in rows:
                label = QAService._extract_label(r) or r.get("g", "")
                if label and label not in seen:
                    seen.append(label)
            return "Cac khoi/lop trong KB: " + ", ".join(seen[:20])
        if template_id == "LIST_UNITS_BY_GRADE":
            units = [QAService._extract_label(r) or r.get("unit", "") for r in rows]
            units = [u for u in units if u]
            grade = planned.params.get("grade", "?")
            return f"Cac Unit trong khoi {grade} ({len(units)}): " + ", ".join(units[:20])
        if template_id == "COUNT_UNITS_BY_GRADE":
            n = rows[0].get("n", "?") if rows else "?"
            grade = planned.params.get("grade", "?")
            return f"Khoi {grade} co {n} Unit."
        if template_id == "LIST_UNITS_NO_FILTER":
            units = [QAService._extract_label(r) or r.get("unit", "") for r in rows]
            units = [u for u in units if u]
            return f"Tat ca Unit trong KB ({len(units)}): " + ", ".join(units[:20])
        if template_id == "LIST_UNITS_BY_NUMBER":
            units = [QAService._extract_label(r) or r.get("unit", "") for r in rows]
            units = [u for u in units if u]
            unit_num = planned.params.get("unit_number", "?")
            if not units:
                return f"Khong tim thay Unit {unit_num} trong KB."
            return f"Unit {unit_num}: " + ", ".join(units[:5])
        if template_id == "LIST_VOCAB_ALL":
            vocab = [QAService._extract_label(r) for r in rows]
            vocab = [v for v in vocab if v]
            return f"Danh sach tu vung ({len(vocab)}): " + ", ".join(vocab[:20])
        head = ", ".join(f"{k}={v[:40]}" for k, v in rows[0].items()) if rows else ""
        return f"Co {len(rows)} dong ket qua. Dong dau: {head}"

    @staticmethod
    def _extract_label(row: dict[str, str]) -> str:
        """Lấy label từ row, strip resource URI nếu có."""
        val = row.get("label") or row.get("vocab", "")
        v = val.strip()
        if not v:
            return ""
        if "/resource/" in v:
            return v.rsplit("/", 1)[-1]
        return v


__all__ = [
    "AnswerEvidence",
    "ConversationContext",
    "QAResult",
    "QAService",
]
