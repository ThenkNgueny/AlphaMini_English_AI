"""Ontology-grounded natural-language QA: model -> checked query plan -> read-only SPARQL.

No question-to-answer fixtures or free-form model-generated SPARQL. The model only
selects declared ontology terms and graph scopes; the compiler owns every query
token. Without a configured model, the existing verified QA remains operational.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from rdflib import RDF, RDFS, OWL, URIRef

from src.ontology.loader import ONTOLOGY_NS, load_ontology
from .graph_scope import CATALOGUE_GRAPH, GraphIndex
from .intent_classifier import IntentDecision
from .entity_linker import link_entities
from .query_planner import PlannedQuery
from .service import QAResult

OVERLAY_GRAPH = "urn:alphamini:kb-v3:lesson-source-knowledge"
_ID = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,29}$")
_LOCAL = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_SCOPE = {"catalogue", "source", "evidence"}
_OPERATORS = {"eq", "ne", "contains", "prefix", "gte", "lte"}
_MAX_NODES, _MAX_EDGES, _MAX_CONDITIONS = 8, 14, 14


class PlanningError(ValueError):
    """The proposed semantic query is ungrounded, ambiguous, or unsafe."""


@dataclass(frozen=True)
class SchemaTerm:
    local: str
    label: str
    domain: str = ""
    range: str = ""


class OntologyRegistry:
    """Load *actual* OWL terms, not a manually maintained set of QA intents."""

    def __init__(self) -> None:
        graph = load_ontology()
        self.classes: dict[str, SchemaTerm] = {}
        self.objects: dict[str, SchemaTerm] = {}
        self.datatypes: dict[str, SchemaTerm] = {}
        for rdf_type, destination in (
            (OWL.Class, self.classes),
            (OWL.ObjectProperty, self.objects),
            (OWL.DatatypeProperty, self.datatypes),
        ):
            for uri in graph.subjects(RDF.type, rdf_type):
                local = self._local(uri)
                if not local:
                    continue
                label = str(next(iter(graph.objects(uri, RDFS.label)), local))
                domain = self._local(next(iter(graph.objects(uri, RDFS.domain)), ""))
                target = self._local(next(iter(graph.objects(uri, RDFS.range)), ""))
                destination[local] = SchemaTerm(local, label, domain, target)
        # RDFS label is a standard queryable field and is not an ex: property.
        self.datatypes["rdfs:label"] = SchemaTerm("rdfs:label", "human label", "Thing", "string")

    @staticmethod
    def _local(uri: object) -> str:
        value = str(uri)
        return value[len(ONTOLOGY_NS):] if value.startswith(ONTOLOGY_NS) else ""

    def add_live_evidence_terms(self, client: Any) -> None:
        """Discover source-evidence terms from its published graph, read-only.

        Evidence vocabulary may be created at publishing time rather than
        declared in education.ttl; never infer those classes from user text.
        """
        queries = [
            ("class", "SELECT DISTINCT ?term WHERE { GRAPH <" + OVERLAY_GRAPH
             + "> { ?term a <http://www.w3.org/2002/07/owl#Class> } } LIMIT 160"),
            ("property", "SELECT DISTINCT ?term WHERE { GRAPH <" + OVERLAY_GRAPH
             + "> { ?s ?term ?o } } LIMIT 180"),
        ]
        for kind, query in queries:
            try:
                raw = client.query(query)
            except Exception:
                continue  # Existing OWL schema is still usable.
            for item in raw.get("results", {}).get("bindings", []):
                local = self._local(item.get("term", {}).get("value", ""))
                if not local or not _LOCAL.fullmatch(local):
                    continue
                if kind == "class":
                    self.classes.setdefault(local, SchemaTerm(local, local))
                elif local not in self.objects and local not in self.datatypes:
                    # Undeclared source evidence property: allow literals or links
                    # but do not claim a formal object-property range.
                    self.datatypes[local] = SchemaTerm(local, local)

    def description(self) -> dict[str, list[dict[str, str]]]:
        def items(terms: dict[str, SchemaTerm]) -> list[dict[str, str]]:
            return [{"id": t.local, "label": t.label, "domain": t.domain, "range": t.range}
                    for t in sorted(terms.values(), key=lambda x: x.local)]
        return {"classes": items(self.classes),
                "object_properties": items(self.objects),
                "value_properties": items(self.datatypes)}

    def uri(self, name: str, *, kind: str) -> str:
        pool = {"class": self.classes, "object": self.objects, "value": self.datatypes}[kind]
        if not isinstance(name, str) or name not in pool:
            raise PlanningError("Ontology does not declare " + kind + " term: " + str(name)[:80])
        return name if name == "rdfs:label" else "ex:" + name


def _literal(value: object) -> str:
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int and abs(value) <= 1000000:
        return str(value)
    if type(value) is float and abs(value) <= 1000000:
        return str(value)
    if isinstance(value, str) and len(value) <= 120:
        return json.dumps(value, ensure_ascii=True)
    raise PlanningError("Unsupported or oversized filter literal")


def _safe_name(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PlanningError("Invalid query variable")
    return value


def _scope(value: object) -> str:
    if value not in _SCOPE:
        raise PlanningError("Unknown graph scope: " + str(value))
    return str(value)


def _graph_values(index: GraphIndex, *, grade: int | None = None,
                  volume: int | None = None) -> dict[str, list[str]]:
    # Graph names and book identity are trusted published index metadata.
    source = sorted({g for g in index.dataset_graphs
                     if g.startswith("urn:alphamini:kb:") or
                     g.startswith("urn:alphamini:kb-v3:source:")})
    if grade is not None or volume is not None:
        source = [g for g in source if any(
            (grade is None or book.grade == grade) and
            (volume is None or book.volume == volume)
            for book in index.dataset_books.get(g, []))]
    return {
        "catalogue": [index.catalogue_graph or CATALOGUE_GRAPH],
        "source": source[:32],
        "evidence": [OVERLAY_GRAPH],
    }


def _validate_class_property(schema: OntologyRegistry, node_type: str,
                             name: str, *, object_property: bool) -> str:
    token = schema.uri(name, kind="object" if object_property else "value")
    term = (schema.objects if object_property else schema.datatypes)[name]
    # The universal Thing domain does not restrict the subject class.
    # OWL rdfs:domain is an inference, not a closed-world subject constraint.
    # In existing page RDF, ex:pageNumber occurs on SourcePage although its
    # published domain also names SourceBlock; do not reject observed facts.
    return token


def compile_dynamic_plan(spec: dict[str, Any], schema: OntologyRegistry,
                         index: GraphIndex, *, grade: int | None = None,
                         volume: int | None = None) -> tuple[str, list[str], dict[str, Any]]:
    """Compile a bounded typed graph-query IR, never raw LLM SPARQL."""
    if not isinstance(spec, dict) or spec.get("status") != "query":
        raise PlanningError("No executable grounded query plan")
    operation = spec.get("operation", "list")
    if operation not in {"list", "count"}:
        raise PlanningError("Only read-only list/count operations are supported")
    nodes = spec.get("nodes")
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= _MAX_NODES:
        raise PlanningError("Invalid number of query entities")
    named: dict[str, tuple[str, str]] = {}
    for node in nodes:
        if not isinstance(node, dict):
            raise PlanningError("Malformed node")
        name = _safe_name(node.get("id"))
        kind, place = node.get("class"), _scope(node.get("scope"))
        schema.uri(kind, kind="class")
        if name in named:
            raise PlanningError("Duplicate variable")
        named[name] = (kind, place)
    selections = spec.get("select", [nodes[0]["id"]])
    if not isinstance(selections, list) or not selections or len(selections) > 12:
        raise PlanningError("Invalid selection")
    for selection in selections:
        if selection not in named:
            raise PlanningError("Unknown output node")
    graph_map = _graph_values(index, grade=grade, volume=volume)
    used_scopes: set[str] = set()
    parts: list[str] = []
    def add(subject: str, predicate: str, obj: str, place: str) -> None:
        used_scopes.add(place)
        parts.append("GRAPH ?g_" + place + " { " + subject + " " + predicate
                     + " " + obj + " . }")
    for name, (kind, place) in named.items():
        add("?" + name, "a", schema.uri(kind, kind="class"), place)
    edges = spec.get("edges", [])
    if not isinstance(edges, list) or len(edges) > _MAX_EDGES:
        raise PlanningError("Too many links")
    for edge in edges:
        if not isinstance(edge, dict):
            raise PlanningError("Invalid graph link")
        subject, target = edge.get("from"), edge.get("to")
        if subject not in named or target not in named:
            raise PlanningError("Link refers to missing node")
        predicate = edge.get("property")
        term = schema.objects.get(predicate)
        if term is None:
            raise PlanningError("Unrecognized object relation")
        if term.domain not in ("", "Thing", named[subject][0]):
            raise PlanningError("Link domain contradicts Ontology")
        if term.range not in ("", "Thing", named[target][0]):
            raise PlanningError("Link range contradicts Ontology")
        place = _scope(edge.get("scope", named[subject][1]))
        add("?" + subject, schema.uri(predicate, kind="object"), "?" + target, place)

    conditions = spec.get("filters", [])
    if not isinstance(conditions, list) or len(conditions) > _MAX_CONDITIONS:
        raise PlanningError("Too many constraints")
    matched_filters: list[tuple[str, object]] = []
    for i, item in enumerate(conditions):
        if not isinstance(item, dict) or item.get("node") not in named:
            raise PlanningError("Invalid attribute constraint")
        name, predicate = item["node"], item.get("property")
        op = item.get("op", "eq")
        if op not in _OPERATORS:
            raise PlanningError("Unsupported filter operation")
        token = _validate_class_property(schema, named[name][0], predicate,
                                         object_property=False)
        value = item.get("value")
        value_token = _literal(value)
        if op in ("contains", "prefix") and not isinstance(value, str):
            raise PlanningError("String filter needs a string")
        if op in ("gte", "lte") and (type(value) not in (int, float)):
            raise PlanningError("Numeric comparison needs a number")
        temp = "?f_" + str(i)
        place = _scope(item.get("scope", named[name][1]))
        add("?" + name, token, temp, place)
        expression = {
            "eq": temp + " = " + value_token,
            "ne": temp + " != " + value_token,
            "gte": temp + " >= " + value_token,
            "lte": temp + " <= " + value_token,
            "contains": "CONTAINS(LCASE(STR(" + temp + ")), LCASE(" + value_token + "))",
            "prefix": "STRSTARTS(LCASE(STR(" + temp + ")), LCASE(" + value_token + "))",
        }[op]
        parts.append("FILTER(" + expression + ")")
        matched_filters.append((predicate, value))
    fields = spec.get("fields", [])
    if not isinstance(fields, list) or len(fields) > 12:
        raise PlanningError("Too many returned fields")
    projected = ["?" + name for name in selections]
    for i, field in enumerate(fields):
        if not isinstance(field, dict) or field.get("node") not in named:
            raise PlanningError("Invalid projected attribute")
        name, predicate = field["node"], field.get("property")
        token = _validate_class_property(schema, named[name][0], predicate,
                                         object_property=False)
        alias = _safe_name(field.get("as", "value" + str(i)))
        if alias in named or ("?" + alias) in projected:
            raise PlanningError("Duplicate output column")
        place = _scope(field.get("scope", named[name][1]))
        used_scopes.add(place)
        parts.append("OPTIONAL { GRAPH ?g_" + place + " { ?" + name + " "
                     + token + " ?" + alias + " . } }")
        projected.append("?" + alias)
    comparisons = spec.get("comparisons", [])
    if not isinstance(comparisons, list) or len(comparisons) > 8:
        raise PlanningError("Invalid variable comparisons")
    for comparison in comparisons:
        if not isinstance(comparison, dict):
            raise PlanningError("Invalid comparison")
        a, b, op = comparison.get("left"), comparison.get("right"), comparison.get("op")
        if a not in named or b not in named or op not in ("eq", "ne"):
            raise PlanningError("Only equal/not-equal comparisons between nodes are allowed")
        parts.append("FILTER(?" + a + (" = ?" if op == "eq" else " != ?") + b + ")")
    for place in sorted(used_scopes):
        graphs = graph_map[place]
        if not graphs:
            raise PlanningError("No indexed named graphs for scope " + place)
        # A graph URI is never taken from the language model or the user.
        if any(not re.fullmatch(r"[A-Za-z0-9:/#._~-]+", graph) for graph in graphs):
            raise PlanningError("Unsafe graph identifier")
        parts.insert(0, "VALUES ?g_" + place + " { " +
                     " ".join("<" + graph + ">" for graph in graphs) + " }")
    maximum = spec.get("limit", 20)
    if type(maximum) is not int or not 1 <= maximum <= 50:
        raise PlanningError("Response limit outside safe bounds")
    if operation == "count":
        projection = "(COUNT(DISTINCT ?" + selections[0] + ") AS ?count)"
    else:
        projection = " ".join(dict.fromkeys(projected + [
            "?g_" + place for place in sorted(used_scopes) if place != "evidence"
        ]))
    sparql = ("PREFIX ex: <" + ONTOLOGY_NS + ">\n"
              "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"
              "SELECT " + ("DISTINCT " if operation == "list" else "")
              + projection + " WHERE {\n  " + "\n  ".join(parts)
              + "\n}\nLIMIT " + str(maximum))
    return sparql, sorted(used_scopes), {
        "operation": operation, "nodes": named, "fields": fields,
        "filters": matched_filters, "limit": maximum,
    }


def _observed_profile(client: Any, index: GraphIndex) -> dict[str, dict[str, list[str]]]:
    """Read which schema terms are ACTUALLY populated, separately by graph kind.

    The ontology contains more classes than any one graph. For example the v3
    grade catalogue stores SourceDataset, not Unit; source PDFs store Unit.
    This inspection prevents the semantic planner from assuming otherwise.
    """
    observed: dict[str, dict[str, list[str]]] = {}
    for place, graphs in _graph_values(index).items():
        observed[place] = {"classes": [], "properties": []}
        if not graphs:
            continue
        values = " ".join("<" + graph + ">" for graph in graphs)
        for key, pattern in (
            ("classes", "?s a ?term ."),
            ("properties", "?s ?term ?o ."),
        ):
            sparql = ("SELECT DISTINCT ?term WHERE { VALUES ?g { " + values +
                      " } GRAPH ?g { " + pattern + " } } LIMIT 200")
            try:
                response = client.query(sparql)
            except Exception:
                continue  # Don't fail QA solely because profiling is unavailable.
            found = set()
            for row in response.get("results", {}).get("bindings", []):
                value = row.get("term", {}).get("value", "")
                if value.startswith(ONTOLOGY_NS):
                    found.add(value[len(ONTOLOGY_NS):])
                elif value == str(RDFS.label):
                    found.add("rdfs:label")
            observed[place][key] = sorted(found)
    return observed


def _model_response(question: str, schema: OntologyRegistry, index: GraphIndex,
                    context: object, client: Any | None = None) -> dict[str, Any]:
    """Ask an explicitly configured model for *typed JSON only*."""
    # Small local Ollama models require a compact ontology prompt and a
    # non-thinking JSON response. Keep the default OpenAI-compatible path
    # unchanged for any previously configured provider.
    if os.getenv("ALPHAMINI_NL2SPARQL_ENGINE", "").lower() == "ollama":
        from .local_llm_v3 import query_local_planner
        return query_local_planner(question, schema, context)
    model = os.getenv("ALPHAMINI_NL2SPARQL_MODEL", "").strip()
    root = os.getenv("ALPHAMINI_NL2SPARQL_BASE_URL", "").strip()
    if not model or not root:
        raise PlanningError("Semantic model not configured")
    address = urlsplit(root)
    if address.scheme not in ("https", "http") or (
        address.scheme == "http" and address.hostname not in
        ("localhost", "127.0.0.1", "::1")
    ):
        raise PlanningError("Semantic model endpoint must use HTTPS or local HTTP")
    endpoint = root.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions" if endpoint.endswith("/v1") else "/v1/chat/completions"
    context_dict = {key: getattr(context, key, None)
                    for key in ("grade", "volume", "unit", "lesson", "lexical_term")}
    # Use only typed state from previous *executed, source-grounded* turns:
    # never feed assistant prose or ask the model to hallucinate references.
    previous_graph_plan = getattr(context, "semantic_plan", None)
    lexical_selection = {
        "verified_batch": [
            str(row.get("word", "")) for row in
            (getattr(context, "lexical_batch", []) or [])[:40]
        ],
        "count": getattr(context, "lexical_count", None),
        "initial": getattr(context, "lexical_initial", None),
        "grade": getattr(context, "lexical_filter_grade", None),
        "volume": getattr(context, "lexical_filter_volume", None),
    }
    prompt = {
        "question": question,
        "previous_context": context_dict,
        "previous_ontology_query": previous_graph_plan,
        "previous_source_vocabulary_selection": lexical_selection,
        "response_protocol": {
            "route": "ontology|vocabulary",
            "status": "query|modify|clarify|unsupported",
            "ontology_new_query": "Use the existing plan_format as the JSON output, optionally with route=ontology",
            "ontology_followup": {
                "route": "ontology", "status": "modify",
                "patch": {"set_filters": [{"node": "priorNode", "property": "ontologyProperty", "op": "eq|prefix|contains|gte|lte|ne", "value": "newValue"}],
                          "remove_filters": [{"node": "priorNode", "property": "ontologyProperty"}],
                          "limit": 20, "operation": "list|count"}
            },
            "source_vocabulary": {
                "route": "vocabulary", "status": "query",
                "inherit": True,
                "updates": {"mode": "sample|next|previous|referent",
                            "count": 10, "initial": "single lowercase English letter or null",
                            "grade": 5, "volume": 1,
                            "facet": "entry|meaning|pronunciation"}
            },
        },
        "graph_scopes": {
            "catalogue": "grade/volume source index; check populated_in_graphs before assuming any Book or Unit exists", 
            "source": "source PDF dataset: SourcePage/SourceBlock and lesson structures",
            "evidence": "verified-published source evidence overlay (NOT reviewed answer keys)",
        },
        "ontology_schema": schema.description(),
        "populated_in_graphs": _observed_profile(client, index) if client is not None else {},
        "plan_format": {
            "status": "query|clarify|unsupported",
            "operation": "list|count",
            "nodes": [{"id": "descriptiveVariable", "class": "EXACT_CLASS", "scope": "catalogue|source|evidence"}],
            "edges": [{"from": "nodeId", "property": "EXACT_OBJECT_PROPERTY", "to": "nodeId",
                       "scope": "catalogue|source|evidence"}],
            "filters": [{"node": "nodeId", "property": "EXACT_VALUE_PROPERTY",
                         "op": "eq|ne|contains|prefix|gte|lte", "value": "literal"}],
            "fields": [{"node": "nodeId", "property": "EXACT_VALUE_PROPERTY", "as": "columnName"}],
            "select": ["nodeId"], "comparisons": [{"left": "nodeId", "op": "ne", "right": "nodeId"}],
            "limit": 20, "explanation": "short reasoning about the retrieval goal",
        },
    }
    instructions = (
        "You are a semantic planner for a Vietnamese/English school-book Knowledge Graph. "
        "Produce one JSON object only, never SPARQL, markdown or answers. "
        "Interpret the user's intent and compose relations; do not match a fixed QA pattern. "
        "Use only exact classes and property IDs listed in ontology_schema, with compatible "
        "domain and range. Every node and edge has a named graph scope. "
        "Check populated_in_graphs: a class may exist in OWL yet have zero instances in a "
        "specific graph. Source PDFs often contain Units while the grade catalogue may not. "
        "Do not invent relations or assert data that the graph might not hold. "
        "Preserve all explicit constraints (grade, volume, unit, page, count, topic). "
        "If the schema cannot represent the request, return status 'unsupported' with explanation; "
        "if reference or scope is genuinely ambiguous return status 'clarify' with explanation. "
        "Select nodes representing the requested answers; add fields for readable labels/pages. "
        "Only list/count are supported for arbitrary ontology queries. "
        "Use the response_protocol to distinguish the two safe execution routes. "
        "Interpret each utterance as a COMPLETE request or a DELTA to the last "
        "successful typed task. For a follow-up that changes only one or more "
        "attributes, preserve every other compatible previously grounded constraint; "
        "do NOT reproduce any preceding sentence or choose an intent template. "
        "For ontology follow-ups use status=modify with patch.set_filters and "
        "patch.remove_filters using ACTUAL ontology property IDs, not an entire "
        "rewritten query. If the requested relation or entity structure changes, "
        "produce a new full query plan (status=query). "
        "For verified source vocabulary selection, return route=vocabulary with "
        "only changed typed slots under updates and inherit=true for contextual "
        "requests; select mode=sample for new selection, next for additional "
        "non-repeating words, previous to read back the existing verified batch "
        "in the requested facet, referent to describe which list is being discussed. "
        "The application validates range and provenance independently; never put "
        "headwords, translations or IPA in your response. "
        "Never claim to have understood or verified a query if the stored state "
        "does not support it. Return clarify for genuinely ambiguous references. "
        "Carry context across turns only when a compatible previous query exists."
    )
    body = {"model": model, "temperature": 0,
            "messages": [{"role": "system", "content": instructions},
                         {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}],
            "response_format": {"type": "json_object"}}
    key = os.getenv("ALPHAMINI_NL2SPARQL_API_KEY", "").strip()
    request = Request(endpoint, data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json",
                               **({"Authorization": "Bearer " + key} if key else {})},
                      method="POST")
    try:
        with urlopen(request, timeout=18) as response:
            envelope = json.loads(response.read(250000))
        content = envelope["choices"][0]["message"]["content"]
        result = json.loads(content) if isinstance(content, str) else content
    except Exception as exc:
        raise PlanningError("Semantic planner unavailable or returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise PlanningError("Semantic model response is not a JSON object")
    return result


def semantic_model_enabled() -> bool:
    return bool(os.getenv("ALPHAMINI_NL2SPARQL_MODEL", "").strip() and
                os.getenv("ALPHAMINI_NL2SPARQL_BASE_URL", "").strip())


def answer_dynamic(service: Any, question: str,
                   *, proposed: dict[str, Any] | None = None) -> QAResult:
    """One end-to-end read-only route; proposed JSON enables isolated unit tests."""
    entities = link_entities(question)
    intent = IntentDecision("ONTOLOGY_DYNAMIC", 0.8, "ontology-grounded semantic plan",
                            action="lookup", content_type="knowledge")
    def result(message: str, error: str, sparql: str | None = None,
               rows: list[dict[str, str]] | None = None,
               graphs: list[str] | None = None,
               planned: PlannedQuery | None = None) -> QAResult:
        return QAResult(question=question, intent=intent, entities=entities,
                        planned=planned, sparql_query=sparql, rows=rows or [],
                        answer_text=message, error=error or None, graphs=graphs or [],
                        context=service.context)
    try:
        index = service._graph_index()
        schema = OntologyRegistry()
        schema.add_live_evidence_terms(service.fuseki)
        specification = (proposed if proposed is not None else
                         _model_response(question, schema, index, service.context,
                                         service.fuseki))
        if specification.get("status") != "query":
            explanation = str(specification.get("explanation") or "Yêu cầu chưa đủ rõ.")[:400]
            return result("Không thể lập truy vấn có căn cứ: " + explanation,
                          "semantic_plan_" + str(specification.get("status", "invalid")))
        grade = (entities.grades[0] if len(entities.grades) == 1 else
                 getattr(service.context, "grade", None) if not entities.grades else None)
        volume = (entities.volumes[0] if len(entities.volumes) == 1 else
                  getattr(service.context, "volume", None)
                  if not entities.grades and not entities.volumes else None)
        sparql, scopes, meta = compile_dynamic_plan(
            specification, schema, index, grade=grade, volume=volume)
        # Independent scope guard: a model cannot silently discard numerically
        # explicit grade/volume/unit/page constraints from the user's question.
        mentioned = {
            "grade": (entities.grades, {"gradeNumber", "sourceBookGrade", "gradeCollectionNumber"}),
            "volume": (entities.volumes, {"bookNumber", "volumeIndex", "sourceBookVolume"}),
            "unit": (entities.units, {"unitNumber"}),
            "page": (entities.pages, {"pageNumber", "sourcePageNumber"}),
        }
        constraints = meta["filters"]
        narrowed = _graph_values(index, grade=grade, volume=volume)["source"]
        book_scoped = set(scopes) == {"source"} and bool(narrowed)
        for dimension, (numbers, properties) in mentioned.items():
            indexed_scope_proves_book = (book_scoped and dimension in {"grade", "volume"})
            if numbers and not indexed_scope_proves_book and not any(
                prop in properties and value in numbers for prop, value in constraints
            ):
                raise PlanningError("Missing explicit " + dimension + " constraint")
        data = service.fuseki.query(sparql)
        bindings = data.get("results", {}).get("bindings", [])
        rows = service._bindings_to_rows(bindings)
        selected_graphs = _graph_values(index, grade=grade, volume=volume)
        graphs = sorted({g for s in scopes for g in selected_graphs[s]})
        planned = PlannedQuery(sparql=sparql, template_id="ontology_dynamic_compiled",
                               confidence=0.8, params=meta, description="Schema-grounded SELECT",
                               graphs=graphs)
        if not rows or (meta["operation"] == "count" and
                        rows[0].get("count") == "0"):
            return result("Không tìm thấy bằng chứng phù hợp trong các graph đã truy vấn. "
                          "Điều này không chứng minh sách hoàn toàn không có nội dung đó.",
                          "no_grounded_rows", sparql, rows, graphs, planned)
        if meta["operation"] == "count":
            answer = "Kết quả đếm từ Knowledge Graph: " + str(rows[0].get("count", "?"))
        else:
            lines = ["Đã truy xuất " + str(len(rows)) + " kết quả từ Knowledge Graph:"]
            for i, row in enumerate(rows, 1):
                source_graph = row.get("g_source", "")
                books = index.dataset_books.get(source_graph, [])
                identity = (f"Lớp {books[0].grade}, tập {books[0].volume}"
                            if len(books) == 1 else "")
                readable = [str(k) + ": " + str(v) for k, v in row.items()
                            if not k.startswith("g_") and not
                            str(v).startswith("https://alphamini.edu.vn/resource/")]
                if not readable:
                    readable = [str(k) + ": " + str(v) for k, v in row.items()
                                if not k.startswith("g_")]
                description = " | ".join(([identity] if identity else []) + readable)
                lines.append(str(i) + ". " + description +
                             ("\n   Nguồn graph: " + source_graph if source_graph else ""))
            answer = "\n".join(lines)
        answer += ("\nNguồn: " + ", ".join(graphs[:8]) +
                   ("\nLưu ý: dữ liệu PDF/OCR chưa mặc nhiên là đáp án đã thẩm định."
                    if "evidence" in scopes or "source" in scopes else ""))
        if service.context is not None:
            if len(entities.grades) == 1:
                service.context.grade = entities.grades[0]
                if not entities.volumes:
                    service.context.volume = None
            if len(entities.volumes) == 1:
                service.context.volume = entities.volumes[0]
            if len(entities.units) == 1:
                service.context.unit = entities.units[0]
            elif entities.grades or entities.volumes:
                service.context.unit = None
        return result(answer, "", sparql, rows, graphs, planned)
    except PlanningError as exc:
        return result("Chưa thể tạo truy vấn Ontology an toàn: " + str(exc),
                      "semantic_plan_invalid")
    except Exception:
        # Do not leak HTTP response bodies or provider credentials to web users.
        return result("Không thể truy vấn tri thức lúc này; kiểm tra kết nối và "
                      "cấu hình bộ lập kế hoạch ngữ nghĩa.", "semantic_query_failed")
