"""Grade 5 false Dialogue guard and faithful source punctuation."""
import json
from pathlib import Path

from src.mapping.entity_extractor import _extract_dialogue


def test_unit_banner_mislabelled_as_dialogue_is_not_dialogue():
    p=Path("data/datasets/ds-9d116addc2d7f578/dataset.json")
    data=json.loads(p.read_text(encoding="utf-8"))
    bid="d9d116addc2d7f578142c1b83-p0012-b0049"
    block=next(b for page in data["pages"] for b in page["blocks"] if b["block_id"]==bid)
    assert block["content_type"]=="dialogue"
    assert "Unit 1" in block["normalized_text"]
    assert _extract_dialogue(block,None) is None


def test_real_grade5_dialogue_preserves_terminal_full_stop():
    p=Path("data/datasets/ds-1d6dbee9a76bcd48/dataset.json")
    data=json.loads(p.read_text(encoding="utf-8"))
    bid="d1d6dbee9a76bcd48c5698f44-p0008-b0016"
    block=next(b for page in data["pages"] for b in page["blocks"] if b["block_id"]==bid)
    assert block["content_type"]=="dialogue"
    assert block["normalized_text"].endswith(".")
    ent=_extract_dialogue(block,None)
    assert ent is not None
    assert ent.label.endswith(".")
