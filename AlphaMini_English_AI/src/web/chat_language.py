"""Ollama is an optional LANGUAGE assistant, never a factual QA source.

It may choose controlled Markdown spacing only; never prepend filler. It cannot generate definitions, translations, IPA, textbook
claims, citations, or replace KB/RAG answers. The factual answer body remains
byte-for-byte unchanged; invalid/timeout replies fall back silently.
"""
from __future__ import annotations

import json
import re
from typing import Callable
from urllib import request

_STYLES = {"concise", "student", "comparison"}


def _format_verified_answer(answer: str, style: str) -> str:
    """Formatting only: zero new words, sentences, translations or sources."""
    # Blank lines around existing headings improve readability without adding
    # any sentence or changing KB/RAG facts. Ollama selects style, not content.
    if style == "student":
        return re.sub(
            r"(?m)(?<!\n)\n(?=\*\*(?:Chủ đề|Trọng tâm|Từ vựng|Mẫu câu|"
            r"Ví dụ|Kỹ năng|Nội dung|Hoạt động)\b)",
            "\n\n", answer,
        )
    if style == "comparison":
        return re.sub(r"\n{3,}", "\n\n", answer)
    return answer
_SYSTEM = (
    "Only select a language presentation style. "
    "Return JSON with key style, one of concise, student, comparison. "
    "Do not generate facts, definitions, translations, or a new answer."
)


def _ollama_style(query: str, source_mode: str) -> str:
    data = json.dumps({
        "model": "qwen3:0.6b",
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 90},
        "format": {
            "type": "object",
            "properties": {"style": {"type": "string", "enum": sorted(_STYLES)}},
            "required": ["style"], "additionalProperties": False,
        },
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": json.dumps({
                "question": query[:600], "source_mode": source_mode,
            }, ensure_ascii=False)},
        ],
    }, ensure_ascii=False).encode("utf8")
    req = request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=12) as response:
        message = json.load(response).get("message") or {}
    raw = str(message.get("content") or "").strip()
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return ""  # reject arbitrary prose from the model
    if not isinstance(obj, dict) or set(obj) != {"style"}:
        return ""
    return str(obj["style"]) if obj["style"] in _STYLES else ""


def language_assist(
    answer: str,
    *,
    question: str,
    source_mode: str,
    enabled: bool,
    has_evidence: bool = True,
    inference: Callable[[str, str], str] | None = None,
) -> tuple[str, dict]:
    telemetry = {
        "enabled": enabled, "role": "language_only",
        "called": False, "used": False, "status": "disabled",
    }
    if not enabled:
        return answer, telemetry
    if source_mode == "off" or not answer or not has_evidence:
        telemetry["status"] = "no_evidence"
        return answer, telemetry
    telemetry["called"] = True
    try:
        style = (inference or _ollama_style)(question, source_mode)
        if style not in _STYLES:
            telemetry["status"] = "rejected_invalid_language_output"
            return answer, telemetry
        # The model never writes a preface or factual answer: it only chooses
        # safe whitespace formatting for the existing evidence-backed answer.
        formatted = _format_verified_answer(answer, style)
        telemetry.update({
            "used": formatted != answer, "status": "applied",
            "style": style, "changed": formatted != answer,
        })
        return formatted, telemetry
    except (OSError, TimeoutError, ValueError, KeyError, TypeError):
        telemetry["status"] = "unavailable"
        return answer, telemetry
