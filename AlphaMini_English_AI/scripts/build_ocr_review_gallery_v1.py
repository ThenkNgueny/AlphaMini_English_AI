"""Offline P2/P4 review galleries; image paths are relative, no local server required."""
from __future__ import annotations
import csv
import hashlib
import html
import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, atomic_json, load

OBSERVED_UNIT_TITLES = {
    (1, 1, 26): (6, "In the classroom"),
    (1, 1, 43): (10, "At the zoo"),
    (1, 1, 68): (16, "At home"),
    (2, 1, 24): (5, "In the classroom"),
    (2, 1, 44): (10, "At the zoo"),
    (2, 1, 61): (14, "At home"),
    (4, 1, 12): (1, "My friends"),
    (4, 1, 70): (10, "Our summer holidays"),
    (5, 2, 13): (12, "Our Tet holiday"),
    (5, 2, 65): (20, "Our summer holidays"),
    (10, 1, 8): (1, "Family life"),
}

def read_csv(path):
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def h(value):
    return html.escape(str(value or ""), quote=True)

def build_observations() -> dict:
    q = load(ROOT / "data/qa_eval/gold_ocr_review_queue_v2.json")
    r = load(ROOT / "data/collections/official_sources.json")
    by_sha = {s["source_sha256"]: s for s in r["sources"]}
    out = []
    for row in q["all_direct_flagged_candidate_evidence"]:
        item = by_sha[row["source_sha256"]]
        key = (int(item["grade"]), int(item["volume"]), int(row["page"]))
        if key not in OBSERVED_UNIT_TITLES:
            raise ValueError("UNEXPECTED_VISUAL_SPOTCHECK_PDF_PAGE: " + str(key))
        unit, title = OBSERVED_UNIT_TITLES[key]
        extracted = row["source_block_text_excerpt"]
        whole_title = extracted.casefold() == title.casefold()
        if extracted.casefold() not in title.casefold():
            raise ValueError("VISUAL_TITLE_NOT_COMPATIBLE_WITH_OCR_BLOCK")
        out.append({
            "grade": item["grade"], "volume": item["volume"], "pdf_page": row["page"],
            "source_sha256": row["source_sha256"], "block_id": row["block_id"],
            "source_block_text": extracted, "visual_read_unit_number": unit,
            "visual_read_full_unit_title": title,
            "source_block_is_entire_title": whole_title,
            "finding": "TITLE_FRAGMENT_ACROSS_BLOCKS" if not whole_title
                       else "TEXT_VISIBLE_AND_MATCHES_PRINTED_UNIT_TITLE",
            "priority": "P0_TITLE_RECONSTRUCTION_REVIEW" if not whole_title else "P1_INDEPENDENT_REVIEW_REQUIRED",
            "human_pdf_checked": False,
            "independent_human_gold_approved": False,
        })
    if len(out) != 11:
        raise ValueError("DIRECT_VISUAL_CASE_COUNT_CHANGED")
    return {
        "status": "MODEL_ASSISTED_VISUAL_SPOTCHECK_NOT_HUMAN_OR_INDEPENDENT_GOLD",
        "basis": "Direct visual inspection of SHA-verified original PDF rendered page contact sheet; titles are machine-assisted observations requiring independent reviewer confirmation.",
        "direct_cases": len(out),
        "full_title_fragment_cases": sum(not x["source_block_is_entire_title"] for x in out),
        "cases": out,
        "no_source_or_gold_correction_applied": True,
    }

def build_multiblock_title_proposals(observations: dict) -> list[dict]:
    from scripts.execute_ocr_gold_audit_v3 import load
    official = load(ROOT / "data/collections/official_sources.json")
    by_sha = {s["source_sha256"]: s for s in official["sources"]}
    proposals = []
    for row in observations["cases"]:
        if row["source_block_is_entire_title"]:
            continue
        sha = row["source_sha256"]
        book = by_sha[sha]
        dataset = load(ROOT / "data/datasets" / book["dataset_id"] / "dataset.json")
        page = next(p for p in dataset["pages"] if p["page_number"] == row["pdf_page"])
        blocks = page["blocks"]
        leading = next(b for b in blocks if b["block_id"] == row["block_id"])
        parent = leading.get("parent_block_id")
        siblings = [b for b in blocks if b.get("parent_block_id") == parent and
                    b["block_id"] != leading["block_id"]]
        number = next((b for b in siblings if str(b.get("normalized_text") or "").strip() ==
                       str(row["visual_read_unit_number"])), None)
        suffix = next((b for b in siblings if str(b.get("normalized_text") or "").casefold().strip() ==
                       "holidays"), None)
        if not number or not suffix or "summer" not in leading["normalized_text"].casefold():
            raise ValueError("TITLE_FRAGMENT_EVIDENCE_CHANGED: " + row["block_id"])
        proposals.append({
            "grade": row["grade"], "volume": row["volume"],
            "pdf_page": row["pdf_page"], "source_sha256": sha,
            "unit_number": row["visual_read_unit_number"],
            "proposed_full_unit_title": row["visual_read_full_unit_title"],
            "existing_block_texts": [leading["normalized_text"], number["normalized_text"],
                                     suffix["normalized_text"]],
            "existing_block_ids": [leading["block_id"], number["block_id"], suffix["block_id"]],
            "existing_reading_order": [leading.get("reading_order"),
                                       number.get("reading_order"), suffix.get("reading_order")],
            "problem": "MULTILINE_UNIT_TITLE_SPLIT_WITH_UNIT_NUMBER_INTERLEAVED",
            "proposed_action": "Create REVIEWED Unit-title reconstruction based on original PDF; preserve all original SourceBlocks and provenance.",
            "status": "PENDING_INDEPENDENT_HUMAN_PDF_REVIEW",
            "human_gold_approved": False,
        })
    if len(proposals) != 2:
        raise ValueError("EXPECTED_TWO_VISUAL_UNIT_TITLE_PROPOSALS")
    atomic_json(OUTPUT / "p2_unit_title_reconstruction_proposals_v1.json", {
        "schema_version": 1, "status": "PROPOSED_ONLY_NO_CANONICAL_KB_MUTATION",
        "proposals": proposals,
    })
    return proposals


def document(name, rows, sample=False):
    cards = []
    for i, row in enumerate(rows):
        pdf = f"../../canonical/s-{row['source_sha256'][:32]}/sources/original.pdf#page={row['page']}"
        pic = "pdf_pages/" + Path(row["original_pdf_render"]).name
        text = row.get("dataset_text") if sample else row.get("source_text")
        note = ""
        if not sample and (row.get("grade"), row.get("volume"), row.get("page")) in (
            ("4", "1", "70"), ("5", "2", "65")
        ):
            note = ('<p class="warning">Đã phát hiện tiêu đề Unit bị tách nhiều block: '
                    'khối này chỉ có “our summer”, PDF in “Our summer holidays”. '
                    'Cần duyệt ghép tiêu đề và thứ tự đọc, KHÔNG tự sửa Dataset.</p>')
        cards.append(f"""
        <article data-query="{h(str(row.get('grade')) + ' ' + str(row.get('volume')) + ' ' + str(row.get('page')) + ' ' + str(text))}">
          <h2>{i + 1}. Lớp {h(row["grade"])} / Cuốn {h(row["volume"])} — PDF trang {h(row["page"])}</h2>
          <p><b>Block:</b> <code>{h(row["block_id"])}</code></p>
          <p><b>Văn bản OCR:</b> <strong>{h(text)}</strong></p>
          <p><b>Loại kiểm tra:</b> {h(row.get("priority", row.get("sample_stratum")))}</p>
          {note}
          <div><a href="{h(pdf)}" target="_blank">Mở PDF gốc tại trang này</a>
               &nbsp;·&nbsp; <a href="{h(pic)}" target="_blank">Mở ảnh trang</a></div>
          <a href="{h(pdf)}" target="_blank"><img loading="lazy" src="{h(pic)}" alt="Ảnh trang PDF gốc" /></a>
        </article>""")
    csvname = "p4_stratified_ground_truth.csv" if sample else "p2_gold_95_review.csv"
    heading = "P4 – 192 mẫu OCR độc lập" if sample else "P2 – 95 SourceBlocks Gold"
    page = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{h(heading)}</title>
    <style>
      body{{background:#f3f5f8;color:#222;margin:0;font-family:system-ui,Arial,sans-serif}}
      header{{position:sticky;top:0;background:white;padding:12px 20px;box-shadow:0 2px 5px #ccd;z-index:3}}
      h1{{font-size:22px;margin:0 0 8px}}p{{line-height:1.5}}
      input{{padding:10px;font-size:16px;width:min(600px,90%);box-sizing:border-box}}
      main{{padding:16px;display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}}
      article{{border:1px solid #d1d5db;background:white;padding:15px;border-radius:12px;min-width:0}}
      article h2{{font-size:16px}}code{{overflow-wrap:anywhere}}article img{{width:100%;max-height:540px;object-fit:contain;margin-top:12px}}
      .warning{{background:#fff2d8;padding:9px;border-left:3px solid #b85e00}}
      .notice{{margin:8px 0;color:#753d09}}
      a{{color:#1855a6}}
    </style></head><body>
    <header><h1>{h(heading)}</h1>
    <div class="notice">Đây là công cụ kiểm tra thủ công, KHÔNG phải dữ liệu Gold đã duyệt.</div>
    <p>Chọn ảnh/PDF gốc, đối chiếu chữ in và cập nhật file
      <a href="{h(csvname)}">{h(csvname)}</a> bằng Excel/CSV. Không tự duyệt.
    </p><input id="filter" placeholder="Tìm lớp, trang, từ hoặc cụm từ"
            oninput="document.querySelectorAll('article').forEach(x=>x.hidden=!x.dataset.query.toLowerCase().includes(this.value.toLowerCase()))"></header>
    <main>{''.join(cards)}</main></body></html>"""
    (OUTPUT / name).write_text(page, encoding="utf8")
    return {"file": str((OUTPUT / name).relative_to(ROOT)), "cards": len(cards)}

def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    report = build_observations()
    atomic_json(OUTPUT / "p2_direct_11_visual_observations.json", report)
    proposals = build_multiblock_title_proposals(report)
    p2 = read_csv(OUTPUT / "p2_gold_95_review.csv")
    p4 = read_csv(OUTPUT / "p4_stratified_ground_truth.csv")
    output = [document("p2_review_gallery.html", p2),
              document("p4_review_gallery.html", p4, sample=True)]
    print(json.dumps({
        "machine_visual_status": report["status"],
        "source_pdf_pages_spotchecked": report["direct_cases"],
        "multiline_title_fragments": report["full_title_fragment_cases"],
        "title_reconstruction_proposals_unapplied": len(proposals),
        "galleries": output,
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
