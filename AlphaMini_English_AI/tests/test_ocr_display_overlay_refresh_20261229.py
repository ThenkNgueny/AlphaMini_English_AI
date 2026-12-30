from pathlib import Path
import json
from src.question_answering import ocr_visual_presentation_v2 as overlay

def row(raw="ab c",fixed="a bc"):
    return dict(source_sha256="a"*64,grade=4,volume=1,pdf_page=1,block_id="b1",
                raw_normalized_text=raw,corrected_display_text=fixed,review_level=overlay.ALLOWED_LEVEL)
def write(path,records):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(schema="alphamini-reviewed-ocr-inner-block-v2",records=records)),encoding="utf8")
    tmp.replace(path)
def get():
    return overlay.checked_ocr_display(source_sha256="a"*64,grade=4,volume=1,page=1,block_id="b1",original="ab c")
def test_overlay_reloads_atomic_update_and_fail_closed(tmp_path,monkeypatch):
    path=tmp_path/"review.json"
    monkeypatch.setattr(overlay,"PATH",path)
    overlay._checked_index.cache_clear()
    write(path,[row()]); assert get()=="a bc"
    write(path,[row(fixed="abc")]); assert get()=="abc"
    write(path,[row(fixed="AB C")]); assert get() is None
    write(path,[row(),row(fixed="abc")]); assert get() is None
    path.unlink(); assert get() is None
def test_exact_source_identity_and_raw_text_required(tmp_path,monkeypatch):
    path=tmp_path/"review.json"
    monkeypatch.setattr(overlay,"PATH",path)
    write(path,[row()])
    assert get()=="a bc"
    assert overlay.checked_ocr_display(source_sha256="b"*64,grade=4,volume=1,page=1,block_id="b1",original="ab c") is None
    assert overlay.checked_ocr_display(source_sha256="a"*64,grade=4,volume=1,page=1,block_id="b1",original="abc") is None
