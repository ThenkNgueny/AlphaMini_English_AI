import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.structure.heading_detector import detect_headings  # noqa: E402


def blk(bid, page, ro, text):
    y = 100.0 + ro * 30.0
    return {
        "block_id": bid,
        "block_type": "TextBlock",
        "raw_text": text,
        "normalized_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "b" * 64,
        "quality": {"confidence": 0.9},
        "layout": {
            "reading_order": ro,
            "page_height": 1000.0,
            "bbox": [100.0, y, 900.0, y, 900.0, y + 20.0, 100.0, y + 20.0],
        },
    }


for t in ["Track", "Track 7", "TRACK 12", "Trock", "UNIT 10", "Lesson 1"]:
    ev = detect_headings([blk("b1", 12, 1, t)])
    print(f"{t!r:12s} -> {[(e.classification, e.block_id) for e in ev]}")
