"""Minimal HTML renderer — Phase 11.

Lý do KHÔNG dùng Jinja2:
    - Zero dep (stdlib string.Template + html.escape)
    - 5 page templates, không có loop/filter phức tạp
    - Tránh thêm 1 dependency chỉ để render layout

Cú pháp template:
    - $name           — string.Template substitution
    - {{ content }}   — block substitution (raw HTML, không escape)
    - Mọi biến truyền qua context đều HTML-escape khi render
"""
from __future__ import annotations

import html
import re
import sys
from functools import lru_cache
from pathlib import Path
from string import Template

# PYTHONPATH guard
from . import _path  # noqa: F401

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


@lru_cache(maxsize=32)
def _read(name: str, mtime_ns: int) -> Template:
    p = TEMPLATES_DIR / name
    return Template(p.read_text(encoding="utf-8"))


_BLOCK_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def render(name: str, **ctx: object) -> str:
    """Render a template file.

    - String $vars are substituted and HTML-escaped (safe by default).
    - {{ block_name }} placeholders are filled from ctx['block_name'] (raw HTML).
    """
    tmpl = _read(name, (TEMPLATES_DIR / name).stat().st_mtime_ns)
    safe: dict[str, object] = {}

    # Pre-substitute {{ block }} placeholders with $BLOCK_xxx sentinels
    pre = tmpl.template
    block_keys: list[str] = []

    def _block_sub(match: re.Match[str]) -> str:
        key = match.group(1)
        block_keys.append(key)
        return f"$BLOCK_{key}"

    pre = _BLOCK_RE.sub(_block_sub, pre)
    partial = Template(pre)

    # Build substitution map:
    #   - $vars -> HTML-escaped (safe)
    #   - $BLOCK_xxx -> raw HTML (caller-trusted)
    final_map: dict[str, object] = {}
    for k, v in ctx.items():
        if isinstance(v, str):
            final_map[k] = html.escape(v)
        else:
            final_map[k] = html.escape(str(v)) if v is not None else ""
    for key in block_keys:
        raw = ctx.get(key, "")
        final_map[f"BLOCK_{key}"] = raw if raw is not None else ""

    out = partial.safe_substitute(final_map)
    return out
