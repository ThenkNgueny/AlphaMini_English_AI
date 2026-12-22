"""Read-only, source-bound speaker descriptions from visually reviewed PDF dialogue.

OCR alone does not identify the person at a speech-bubble tail. A review
record ties an exact text block to the original PDF image and a visible
character description. No guessed personal names or cross-book matching.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SOURCE_RE = re.compile(r"^urn:alphamini:kb-v3:source:([a-f0-9]{64})$")


def reviewed_picture_dialogue(profile: dict, pages: dict) -> tuple[list[str], list[dict]]:
    """Return a complete reviewed dialogue only when every SourceBlock matches."""
    matched = _SOURCE_RE.fullmatch(str(profile.get("source_graph") or ""))
    if not matched:
        return [], []
    source_sha = matched.group(1)
    path = _ROOT / "data" / "reviewed" / "picture_dialogue_speakers_v1" / (source_sha + ".json")
    if not path.is_file():
        return [], []
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record.get("source_sha256") != source_sha
                or record.get("visual_review") != "pdf_original_image_checked_not_printed_name"
                or any(int(record[key]) != int(profile[key]) for key in ("grade", "volume", "unit"))):
            return [], []
        page = int(record["page"])
        source_rows = {str(row["block"]): row for _, row in pages.get(page, ())}
        section = str(record["activity"])
        if not any(row["label"].strip() == section for row in source_rows.values()):
            return [], []
        entries = record["turns"]
        if not isinstance(entries, list) or not 2 <= len(entries) <= 12:
            return [], []
        rendered, proofs = [], []
        seen = set()
        for item in entries:
            bid = str(item["block"])
            row = source_rows.get(bid)
            speaker = str(item["speaker_description"]).strip()
            scene = str(item["scene"]).strip()
            text = str(item["text"]).strip()
            if (not row or row.get("label") != text or bid in seen
                    or not re.fullmatch(r"[\wÀ-ỹ .,\-]{4,60}", speaker)
                    or not re.fullmatch(r"Tranh [1-9]", scene)
                    or not re.search(r"[A-Za-z]", text)):
                return [], []
            seen.add(bid)
            rendered.append(f"- **{scene} · {speaker}:** {text}")
            proofs.append(row)
        track = record.get("track")
        if track is not None:
            if (type(track) is not int or not 1 <= track <= 999
                    or not any(row["label"].strip() == str(track)
                               for row in source_rows.values())
                    or not any(row["label"].strip().casefold() == "track"
                               for row in source_rows.values())):
                return [], []
        track_label = f", Track {track}" if track is not None else ""
        heading = f"**Hội thoại theo tranh — {section.rstrip('.!?')} (trang PDF {page}{track_label})**"
        lines = [heading, "**Nhân vật:** Phân biệt theo hình minh họa; sách không ghi tên riêng.", *rendered]
        return lines, proofs
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], []
