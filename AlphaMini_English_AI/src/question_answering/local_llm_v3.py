"""Small local Ollama language planner for Knowledge Base (NO RAG).

Architecture
  User utterance -> local Qwen (typed JSON intent/slots/graph plan only)
  -> semantic_turn_v3 -> ontology schema validator / source verifier
  -> SELECT SPARQL -> existing local Apache Jena Fuseki.

No model text or unvalidated SPARQL is used as a factual answer.
The Ollama server must be loopback-only. This module has no imports from
RAG, vector databases, embeddings, or document-generation code.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

_DEFAULT_MODEL = "qwen3:1.7b"
_DEFAULT_URL = "http://127.0.0.1:11434"
_MAX_RESPONSE_BYTES = 128 * 1024
_MODEL_NAME = re.compile(r"^[a-zA-Z0-9_.:/-]{1,100}$")

_SYSTEM_INSTRUCTIONS = (
    "You are a typed intent and ontology-query PLANNER for an English "
    "school-book Knowledge Base. Understand Vietnamese and English questions "
    "and their conversation context. You MUST return ONE JSON object only, "
    "no markdown, no thinking text, no explanation outside the object. "
    "NEVER answer from general knowledge, invent book facts, write SPARQL, "
    "or choose words/meanings/pronunciations yourself. The application will "
    "retrieve all facts from a validated RDF knowledge graph. "
    "Route=vocabulary for listing words, vocabulary meanings/IPA, or referring "
    "to the previously retrieved word list. If the request is a new word list, "
    "return {route:'vocabulary',status:'query',inherit:false,updates:{mode:'sample',"
    "count:N,initial:'g' or null,grade:N optional,volume:N optional}}. "
    "For a follow-up changing a condition of the previous verified word list "
    "use inherit:true and updates containing ONLY changed slots "
    "(such as initial,count,grade,volume). New list=mode sample. "
    "To change answer attribute of the same list use mode previous and "
    "facet meaning/pronunciation/entry. 'Other words' uses mode next. "
    "Route=ontology for books, grades, Units, lessons, pages, grammar, "
    "source blocks and other RDF relationships. Use only IDs from provided "
    "schema. For a NEW ontology query output a typed plan object: "
    "{route:'ontology',status:'query',operation:'list' or 'count',"
    "nodes:[{id:'n',class:'ExactOntologyClass',scope:'source' or 'catalogue'}],"
    "edges:[],filters:[],fields:[{node:'n',property:'labelEn',as:'label'}],"
    "select:['n'],limit:20}. For a follow-up that changes only values of "
    "a prior ontology query, return {route:'ontology',status:'modify',"
    "patch:{set_filters:[{node:'n',property:'...',op:'eq',value:'...'}],"
    "remove_filters:[]}}. Never invent ontology classes, properties or edges. "
    "If the query is too complex or ambiguous, return "
    "{status:'clarify',explanation:'short Vietnamese explanation'}. "
    "Only expose changes clearly implied by the current utterance. "
    "Prefer accuracy to plausible guesses. /no_think"
)


def _local_endpoint(base_url: str) -> str:
    """Reject remote, credential-bearing and arbitrary Ollama service URLs."""
    parsed = urlsplit(base_url)
    if (parsed.scheme != "http" or
            parsed.hostname not in ("127.0.0.1", "localhost", "::1") or
            parsed.username or parsed.password or
            parsed.query or parsed.fragment or
            (parsed.path not in ("", "/","/v1"))):
        raise ValueError("Ollama must run at an approved local HTTP endpoint")
    return parsed._replace(path="/api/chat", query="", fragment="").geturl()


def _config() -> tuple[str, str, int, int, int]:
    from src.llm.manager import config
    return config("qa")


def _number(key: str, default: int, low: int, high: int) -> int:
    value = os.getenv(key)
    try:
        result = int(value) if value else default
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid local inference parameter " + key) from exc
    if not low <= result <= high:
        raise ValueError("Local inference parameter out of range: " + key)
    return result


def compact_ontology_schema(schema: Any) -> dict[str, Any]:
    """Keep ontology IDs and valid domain/range while reducing token use.

    This is DATA-driven compression of the actual schema, not a hard-coded
    list of questions, relations, vocabulary, or source answers.
    """
    data = schema.description()
    return {
        "classes": [item["id"] for item in data["classes"]],
        "relations": [
            [item["id"], item["domain"], item["range"]]
            for item in data["object_properties"]
        ],
        "attributes": [
            [item["id"], item["domain"]]
            for item in data["value_properties"]
        ],
    }


def semantic_payload(question: str, schema: Any, context: Any) -> dict[str, Any]:
    """Small stable payload suitable for a 0.6B model / short KV cache."""
    vocabulary = [
        str(row["word"]) for row in
        (getattr(context, "lexical_batch", None) or [])[:16]
        if isinstance(row, dict) and isinstance(row.get("word"), str)
    ]
    prev = getattr(context, "semantic_plan", None)
    previous_plan = None
    if isinstance(prev, dict):
        # Preserve validated filter/node IDs and relation topology only.
        previous_plan = {key: prev.get(key) for key in
                         ("status", "operation", "nodes", "edges",
                          "filters", "fields", "select", "limit")}
    return {
        # Preserve every clause of long requests; intent planning must not
        # silently discard final 'vocabulary + grammar + culture' constraints.
        # The 7k safety bound is paired with a larger dynamic context below.
        "question": question[:7000],
        "previous": {
            "vocabulary": {
                "count": getattr(context, "lexical_count", None) or
                         (len(vocabulary) if vocabulary else None),
                "initial": getattr(context, "lexical_initial", None),
                "grade": getattr(context, "lexical_filter_grade", None),
                "volume": getattr(context, "lexical_filter_volume", None),
                "words": vocabulary,
            },
            "ontology_plan": previous_plan,
        },
        "schema": compact_ontology_schema(schema),
    }


def query_local_planner(question: str, schema: Any, context: Any) -> dict[str, Any]:
    """Query Ollama native JSON API in non-thinking mode; bounded and offline."""
    model, endpoint, context_tokens, output_tokens, timeout = _config()
    body = {
        "model": model,
        "stream": False,
        "format": "json",
        "think": False,
        "keep_alive": "5m",
        "options": {
            "temperature": 0,
            "num_ctx": max(
                context_tokens,
                8192 if len(question)>1200 else context_tokens,
            ),
            "num_predict": output_tokens,
            # Let Ollama automatically place as many layers as fit on GPU.
        },
        "messages": [
            {"role": "system", "content": _SYSTEM_INSTRUCTIONS},
            {"role": "user", "content": json.dumps(
                semantic_payload(question, schema, context),
                ensure_ascii=False, separators=(",", ":")
            ) + "\n/no_think"},
        ],
    }
    request = Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        # The server is local and must still obey a strict response size.
        raw = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ValueError("Local model response exceeds the size limit")
    envelope = json.loads(raw)
    message = envelope.get("message", {})
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("Local model returned no JSON content")
    # Non-thinking is mandatory for performance; if a model accidentally
    # emits chain-of-thought, do not display or parse it as an answer.
    if "<think>" in content or "</think>" in content:
        raise ValueError("Model emitted thinking text in JSON-only mode")
    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("Local semantic planner must return a JSON object")
    return parsed


def _configured_model_name():
    try:
        from src.llm.manager import model_for
        return model_for("qa")
    except (ValueError, OSError, TypeError):
        return _DEFAULT_MODEL


def local_model_status() -> dict[str, Any]:
    """Bounded model availability probe. Does not trigger costly generation."""
    try:
        name, endpoint, _, _, _ = _config()
        from src.llm import susu_bridge
        node = "susu" if name == susu_bridge.MODEL and susu_bridge._config() else "local"
        url = endpoint.rsplit("/", 1)[0] + "/tags"
        with urlopen(Request(url, method="GET"), timeout=2.0) as response:
            result = json.loads(response.read(40_000))
        names = {
            str(item.get("name") or item.get("model") or "")
            for item in result.get("models", []) if isinstance(item, dict)
        }
        return {
            "model": name,
            "inference_node": node,
            "model_connected": name in names,
            "ollama_running": True,
            "provider": "ollama",
            "local_only": True,
        }
    except Exception:
        return {
            "model": _configured_model_name(),
            "model_connected": False,
            "ollama_running": False,
            "provider": "ollama",
            "local_only": True,
        }
