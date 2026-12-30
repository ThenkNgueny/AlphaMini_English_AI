"""Read-only, source-scoped supplement to the pedagogical grammar index.

Every display entry, heading and section marker is joined back to its current
registered SourceBlock. OCR-matched content is not independently Gold-approved.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from src.rag.kb_adapter import KBDataReader

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "data/derived/grammar_printed_source_enrichment_v1.jsonl"
READER = KBDataReader()


@lru_cache(maxsize=2)
def _index(mtime: int, size: int) -> dict:
    rows = [json.loads(line) for line in INDEX.read_text(encoding="utf8").splitlines() if line.strip()]
    ans = {r["unit_id"]: r for r in rows}
    return ans if len(rows) == len(ans) == 170 else {}


def read_verified_enrichment(profile: dict, reader=None):
    """Resolve every stored proof to the exact current canonical block and Unit."""
    if not INDEX.is_file():
        return None
    if reader is None:
        reader = READER
    grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
    stat = INDEX.stat()
    data = _index(stat.st_mtime_ns, stat.st_size).get(f"gs-g{grade:02d}-v{volume}-u{unit:02d}")
    if not data or data["gold_approved"] is not False:
        return None
    book = reader.registered_source(grade, volume)
    if (data["source_sha256"] != book.source_sha256
            or data["source_graph"] != profile["source_graph"]
            or data["source_graph"] != "urn:alphamini:kb-v3:source:" + book.source_sha256
            or any(int(data["pdf_page_range"][k]) != int(profile["pdf_pages"][k])
                   for k in ("start", "exclusive_end"))
            or tuple(int(data[k]) for k in ("grade", "volume", "unit")) != (grade, volume, unit)):
        return None
    owner = reader._unit_pages(book)
    actual = {
        (int(page["page_number"]), str(b["block_id"])): b
        for page in reader._dataset(book)["pages"]
        if owner.get(int(page["page_number"])) == unit
        for b in page.get("blocks", []) if b.get("block_id")
    }
    def resolve(ref):
        key = int(ref["pdf_page"]), str(ref["source_block"])
        b = actual.get(key)
        t = ref["source_text"]
        if (not b or b.get("normalized_text") != t
                or hashlib.sha256(t.encode()).hexdigest() != ref["source_text_sha256"]
                or b.get("content_type") != ref["source_type"]
                or b.get("provenance", {}).get("source_sha256") != book.source_sha256
                or b.get("provenance", {}).get("method") != ref["extraction_method"]):
            return None
        return {"graph": data["source_graph"], "page": str(key[0]), "block": key[1],
                "label": t, "grade": str(grade), "volume": str(volume), "unit_number": str(unit),
                "source_type": "verified_source_block", "kind": ref["source_type"]}
    records = []
    for item in data.get("records", []):
        row = resolve(item["proof"])
        kind = item["kind"]
        if kind not in ("PRINTED_COMMUNICATION_PATTERN", "PRINTED_GRAMMAR_RULE", "PRINTED_GRAMMAR_EXAMPLE"):
            return None
        heading = resolve(item["grammar_heading"]) if "grammar_heading" in item else None
        if not row or (grade <= 5) != (kind == "PRINTED_COMMUNICATION_PATTERN"):
            return None
        if grade >= 6 and (heading is None or heading["page"] != row["page"]):
            return None
        if "visual_review" in item:
            additional = [resolve(ref) for ref in item["joined_proofs"]]
            marker = resolve(item["visual_section_marker"])
            if (item["visual_review"] != "AI_VISUAL_PDF_SOURCE_REVIEW_NOT_GOLD"
                    or not marker or any(not other for other in additional)
                    or marker["page"] != row["page"] or any(other["page"] != row["page"] for other in additional)
                    or not re.fullmatch(r"(?:remember\s*!?|a\s*closer\s*look\s*2)",marker["label"].strip(),re.I)
                    or re.sub(r"\s+","","".join(x["label"] for x in [row,*additional])).lstrip("-")
                       != re.sub(r"\s+","",item["display_text"]).lstrip("-")):
                return None
            row = {**row,"display_text":item["display_text"],"_additional_proofs":[*additional,marker]}
        elif grade >= 6 and heading["label"].strip().casefold() != "grammar":
            return None
        records.append((kind, row, heading))
    anchors = []
    for item in data.get("grammar_section_anchors", []):
        head, marker = resolve(item["heading"]), resolve(item["section_marker"])
        if (not head or not marker or head["page"] != marker["page"]
                or head["label"].strip().casefold() != "grammar"
                or not re.fullmatch(r"(?:remember\s*!?|a\s*closer\s*look\s*2)",marker["label"].strip(),re.I)):
            return None
        anchors.append((head, marker))
    return records, anchors


def is_broad_grammar_question(question_folded):
    """Only enrich broad Unit grammar answers; don't alter focused/negative tasks."""
    q = re.sub(r"\b(?:chi tiet|day du|tieu bieu|in detail|detailed|fully|complete)\b", "", question_folded.strip())
    if not q or not re.search(r"\bunit\s*\d+\b", q):
        return False
    if not re.search(r"\b(?:ngu phap|grammar|mau cau|sentence patterns?)\b",q):
        return False
    if re.search(r"\b(?:so sanh|compare|difference|khong|not|no|chi|only|vi du|example|dich|translate|bai tap|exercise|why|tai sao|how)\b",q):
        return False
    # Explicitly keep this broad: avoid appending unrelated content to focused grammar queries.
    residual = re.sub(r"\b(?:unit|lop|grade|class|tap|volume)\s*\d+\b", "", q)
    residual = re.sub(r"\b(?:cho|em|toi|minh|tui|hay|neu|liet ke|tong hop|toan bo|tat ca|nhung|cua|trong|sach|global success|ngu phap|grammar|mau cau|sentence patterns?|gi|nao|the|of|in|and|what|are|list|show|me|all|tell|please|explain|giai thich|is|on|from|for|has|does|have)\b", "", residual)
    if re.search(r"\w", residual):
        return False
    return True


def render_supplement(profile, question_folded):
    if not is_broad_grammar_question(question_folded):
        return [], []
    try:
        result = read_verified_enrichment(profile)
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
    if result is None:
        return [], []
    records, anchors = result
    lines, proofs = [], {}
    def add(row):
        if row:
            proofs[(row["page"], row["block"])] = row
    for kind, row, heading in records[:3]:
        label = {"PRINTED_COMMUNICATION_PATTERN":"Mẫu câu bổ sung trong sách",
                 "PRINTED_GRAMMAR_RULE":"Quy tắc in trong sách",
                 "PRINTED_GRAMMAR_EXAMPLE":"Ví dụ in trong sách"}[kind]
        value = re.sub(r"^Example\s*:\s*","",row.get("display_text",row["label"]),flags=re.I)
        lines.append(f"- **{label} (PDF trang {row['page']}):** {value}")
        add({k:v for k,v in row.items() if k not in ("display_text","_additional_proofs")})
        for extra in row.get("_additional_proofs",[]):
            add(extra)
        add(heading)
    if anchors:
        pages = sorted({int(head["page"]) for head, _ in anchors})
        lines.append("- **Phần ngữ pháp trong sách:** PDF trang " + ", ".join(map(str,pages)) + ".")
        for head, marker in anchors:
            add(head)
            add(marker)
    return lines, list(proofs.values())

