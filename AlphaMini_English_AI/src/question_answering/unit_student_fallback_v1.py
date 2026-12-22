"""Human-friendly, evidence-bound backup renderer for short Unit lookup questions."""
from __future__ import annotations

import re
from .unit_topic_translator_v1 import translate_topic_title


def render_unit_student_fallback(profile: dict, source_rows: list[dict]):
    """Render only exact-Unit physical source facts; never invent a reading."""
    try:
        g, v, u = (int(profile[k]) for k in ("grade", "volume", "unit"))
        start = int(profile["pdf_pages"]["start"])
        stop = int(profile["pdf_pages"]["exclusive_end"])
    except (KeyError, ValueError, TypeError):
        return None
    graph = str(profile.get("source_graph") or "")
    if not re.fullmatch(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}", graph):
        return None
    rows = [r for r in source_rows
            if r.get("source_type") == "verified_source_block"
            and r.get("graph") == graph
            and str(r.get("grade")) == str(g)
            and str(r.get("volume")) == str(v)
            and str(r.get("unit_number")) == str(u)
            and start <= int(r.get("page") or -1) < stop
            and r.get("block")]
    if not rows:
        return None
    title = str(profile.get("title") or "").strip()
    translation = translate_topic_title(title)
    topic = (str(translation.get("text") or "") if isinstance(translation, dict)
             else str(translation or "")).strip() or title
    lines = [f"**Unit {u} – {title}** (Lớp {g}, tập {v})", "",
             f"**Chủ đề:** {topic}."]
    section_number = 0
    used = {}
    vocab = []
    for r in rows:
        text = str(r.get("label") or "").strip()
        if (r.get("kind") == "vocabulary"
                and re.fullmatch(r"[A-Za-z][A-Za-z '-]{1,35}", text)
                and text.casefold() not in {w.casefold() for w in vocab}):
            vocab.append(text)
            used[(r["page"], r["block"])] = r
            if len(vocab) >= 12:
                break
    if vocab:
        section_number += 1
        lines.extend(["",f"### {section_number}. Từ vựng",
                      ", ".join(f"**{w}**" for w in vocab) + "."])
    full_sentence = re.compile(r"^[A-Z][A-Za-z ,!?'.-]{5,130}[.!?]$")
    commands = re.compile(r"(?i)^(?:look|listen|read and|write|match|circle|"
                          r"point|complete|choose|tick|ask and|work in|unit)\b")
    examples, seen = [], set()
    for r in sorted(rows, key=lambda x: (int(x["page"]), str(x["block"]))):
        text = str(r.get("label") or "").strip()
        if full_sentence.fullmatch(text) and not commands.match(text) and text not in seen:
            examples.append((text, r))
            seen.add(text)
        if len(examples) >= 6:
            break
    if examples:
        section_number += 1
        lines.extend(["",f"### {section_number}. Mẫu câu và ngữ pháp thực hành"])
        for sentence, r in examples[:3]:
            lines.append(f"- {sentence} (trang PDF {r['page']})")
            used[(r["page"], r["block"])] = r
    if len(examples) >= 2:
        section_number += 1
        lines.extend(["",f"### {section_number}. Bài đọc và luyện đọc"])
        for sentence, r in examples[:4]:
            lines.append("> " + sentence)
            used[(r["page"], r["block"])] = r
    if used:
        pages = sorted({int(r["page"]) for r in used.values()})
        lines.extend(["", "**Nguồn:** PDF trang " + ", ".join(map(str, pages)) + "."])
    return "\n".join(lines), list(used.values())
