"""Chat services bound to the *user-selected* local Fuseki Dataset.

Global Success v3 continues to use the strict typed/source-grounded QA
service. Other datasets (or legacy named graphs) are queried via a minimal
generic read-only RDF evidence viewer. Never pretend unknown RDF schemas
support typed Global Success exercises; never fall back to the main Dataset.
"""
from __future__ import annotations

import re
from urllib.parse import unquote

from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import PRODUCTION_DATASET
from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import ConversationContext, QAResult, QAService

from .fuseki_selection import (
    FUSEKI_URL, DatasetInfo, resolve_selection,
)
from .qa_backend_v3 import QASelection, create_web_qa

_WORDS = re.compile(r"[A-Za-zÀ-ỹ0-9_'-]{2,}", re.UNICODE)
_STOP_WORDS = frozenset((
    "cho", "toi", "tôi", "mình", "tui", "biết", "biet", "về", "ve",
    "tìm", "tim", "hãy", "hay", "những", "nhung", "các", "cac", "có",
    "trong", "của", "cua", "và", "với", "trên", "tren", "dữ", "dữ liệu",
    "liệu", "tri", "thức", "kho", "dataset", "graph", "nào", "nao",
    "là", "đâu", "gì", "gi", "the", "from", "and", "what", "find",
    "which", "with", "about", "this", "that", "please", "information",
))
_OVERVIEW = re.compile(
    r"(?:kho|dataset|graph|đồ thị|do thi|dữ liệu|du lieu).{0,35}"
    r"(?:có gì|co gi|tổng quan|tong quan|bao nhiêu|bao nhieu|thống kê|thong ke)|"
    r"^(?:giới thiệu|gioi thieu|tổng quan|tong quan)\b", re.I,
)


def _sparql_string(text: str) -> str:
    """Only a SPARQL quoted string, never a graph name or a query fragment."""
    return '"' + (text.replace("\\", "\\\\").replace('"', '\\"')
                  .replace("\n", " ").replace("\r", " ")) + '"'


def _generic_query(question: str, graph: str | None) -> str:
    terms = [
        word for word in _WORDS.findall(question.casefold())
        if word not in _STOP_WORDS and len(word) >= 3
    ][:5]
    # Source terms are ANDed when there are two or fewer, otherwise OR.
    clauses = [
        f'(CONTAINS(LCASE(STR(?o)), {_sparql_string(term)}) '
        f'|| CONTAINS(LCASE(STR(?s)), {_sparql_string(term)}) '
        f'|| CONTAINS(LCASE(STR(?p)), {_sparql_string(term)}))'
        for term in terms
    ]
    condition = (
        " && ".join(clauses) if len(clauses) <= 2 else " || ".join(clauses)
    )
    filter_line = f"FILTER ({condition})" if condition else ""
    # Graph has already been checked against a LIVE Fuseki inventory.
    # Only server-provided graph IRIs are interpolated here.
    body = (
        f"GRAPH <{graph}> {{ ?s ?p ?o }} BIND(<{graph}> AS ?g)"
        if graph else
        '{ ?s ?p ?o BIND("default" AS ?g) } UNION { GRAPH ?g { ?s ?p ?o } }'
    )
    return (
        "SELECT DISTINCT ?g ?s ?p ?o WHERE { "
        + "{ " + body + " } FILTER(isLiteral(?o)) "
        + filter_line + " } LIMIT 20"
    )


def _display_predicate(uri: str) -> str:
    return unquote((uri.rsplit("#", 1)[-1]).rsplit("/", 1)[-1])[:80]


class GenericRDFService(QAService):
    def __init__(self, *, client: FusekiClient, context: ConversationContext,
                 info: DatasetInfo, graph: str | None):
        super().__init__(fuseki_client=client, context=context)
        self.info = info
        self.selected_graph = graph

    def ask(self, question: str) -> QAResult:
        intent = IntentDecision(
            "GET_RDF_EVIDENCE", 1.0, "selected Fuseki RDF dataset",
            action="read", content_type="rdf",
        )
        entities = EntityLinkingResult()
        base = f"Dataset /{self.info.name}"
        scope = (f" · graph {self.selected_graph}" if self.selected_graph else "")
        if not self.info.ready:
            return QAResult(
                question=question, intent=intent, entities=entities,
                planned=None, sparql_query=None, rows=[], graphs=[],
                context=self.context, error="selected_dataset_empty",
                answer_text=f"{base} hiện có 0 triple RDF. Không có dữ liệu để hỏi đáp; "
                            "hệ thống không lấy dữ liệu từ Dataset khác.",
            )
        if _OVERVIEW.search(question) and self.selected_graph:
            # A graph-specific overview must never report other graphs as
            # though they were part of the selected source.
            count_query = (f"SELECT (COUNT(*) AS ?n) WHERE {{ "
                           f"GRAPH <{self.selected_graph}> {{ ?s ?p ?o }} }}")
            counted = self.fuseki.query(count_query)
            count_rows = counted.get("results", {}).get("bindings", [])
            n = int(count_rows[0]["n"]["value"]) if count_rows else 0
            return QAResult(
                question=question, intent=intent, entities=entities,
                planned=None, sparql_query=count_query, rows=[],
                graphs=[self.selected_graph], context=self.context,
                answer_text=(f"Named Graph {self.selected_graph} trong {base} "
                             f"có {n:,} triple RDF. Đây là thống kê từ graph "
                             "được chọn, không bao gồm những graph khác."),
            )
        if _OVERVIEW.search(question):
            graph_list = (
                "\n".join(f"- {g}" for g in self.info.graph_uris[:24])
                if self.info.graph_uris else "- Default graph"
            )
            return QAResult(
                question=question, intent=intent, entities=entities,
                planned=None, sparql_query=None, rows=[], graphs=list(self.info.graph_uris),
                context=self.context,
                answer_text=(
                    f"{base}: {self.info.triples:,} triple RDF; "
                    f"{len(self.info.graph_uris)} named graph.\n"
                    f"Các graph ghi nhận trong Fuseki:\n{graph_list}\n\n"
                    "Đây là dữ liệu RDF từ kho đã chọn, không phải dữ liệu "
                    "được suy ra từ sách Global Success."
                ),
            )
        query = _generic_query(question, self.selected_graph)
        result = self.fuseki.query(query)
        rows = self._bindings_to_rows(result.get("results", {}).get("bindings", []))
        if not rows:
            answer = (
                f"Không tìm thấy literal RDF khớp câu hỏi trong {base}{scope}. "
                "Bạn có thể thử từ khóa hoặc tên thực thể cụ thể. "
                "Không tự chuyển sang kho tri thức khác."
            )
        else:
            lines = [
                f"Tìm thấy {len(rows)} phát biểu RDF phù hợp trong {base}{scope}.",
                "Đây là trích dẫn từ graph được chọn, chưa phải kết luận "
                "ngữ nghĩa/đáp án đã chuẩn hóa:",
            ]
            for i, row in enumerate(rows[:12], 1):
                value = row.get("o", "").replace("\n", " ").strip()
                if len(value) > 240:
                    value = value[:237] + "…"
                lines.extend((
                    f"\n{i}. **{_display_predicate(row.get('p', ''))}**: {value}",
                    f"   Nguồn RDF: {row.get('g', 'default')}; "
                    f"thực thể: {row.get('s', '')}.",
                ))
            answer = "\n".join(lines)
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=rows,
            answer_text=answer, graphs=sorted({
                row.get("g", "") for row in rows if row.get("g")
            }), context=self.context,
        )


def choose_web_qa(context: ConversationContext, *,
                  dataset: str | None = None,
                  graph: str | None = None,
                  resolved: tuple[DatasetInfo, str | None] | None = None) -> QASelection:
    # The caller may already have validated this exact selection; don't
    # query Fuseki a second time during status refresh.
    info, selected_graph = resolved if resolved is not None else resolve_selection(dataset, graph)
    if info.name == PRODUCTION_DATASET and (
        selected_graph is None or selected_graph in info.v3_source_graphs
    ):
        selection = create_web_qa(context)
        if selected_graph:
            idx = selection.service._graph_index()
            if selected_graph not in idx.dataset_books:
                # A valid Fuseki graph may be unrelated to this local PDF
                # manifest; never pretend it is a verified Global Success book.
                client = FusekiClient(
                    endpoint=FUSEKI_URL, dataset=info.name,
                    timeout=25, max_attempts=1,
                )
                return QASelection(
                    service=GenericRDFService(
                        client=client, context=context, info=info,
                        graph=selected_graph,
                    ),
                    backend="rdf-read-only", dataset=info.name,
                )
            idx.dataset_graphs = [selected_graph]
            idx.dataset_books = {selected_graph: idx.dataset_books[selected_graph]}
            idx.pages = {selected_graph: idx.pages[selected_graph]}
            idx.books = list(idx.dataset_books[selected_graph])
        return selection
    client = FusekiClient(
        endpoint=FUSEKI_URL, dataset=info.name, timeout=25, max_attempts=1,
    )
    return QASelection(
        service=GenericRDFService(
            client=client, context=context, info=info, graph=selected_graph,
        ),
        backend="rdf-read-only" if info.ready else "empty-read-only",
        dataset=info.name,
    )
