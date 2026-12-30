"""Bounded request-local dataset cache cannot reuse changed or wrong-identity data."""
import json
from pathlib import Path
from src.rag.kb_adapter import KBDataReader,KBSource
import pytest
def make(tmp_path,n,word):
    sha=f"{n:064x}"
    did="ds-"+sha[:16]
    p=tmp_path/f"source-{n}.json"
    p.write_text(json.dumps({"dataset_id":did,"source_sha256":sha,"pages":[{"page_number":1,"blocks":[{"normalized_text":word}]}]}),encoding="utf8")
    return KBSource(did,sha,4,1,p)
def test_cache_reuses_same_source_and_evicts(tmp_path,monkeypatch):
    r=KBDataReader(tmp_path)
    books=[make(tmp_path,n,str(n)) for n in range(1,4)]
    reads=[]
    original=Path.read_text
    def count(self,*a,**kw):
        reads.append(self)
        return original(self,*a,**kw)
    monkeypatch.setattr(Path,"read_text",count)
    for s in (books[0],books[0],books[1],books[2],books[0]):
        assert r._dataset(s)["pages"]
    assert len(reads)==4
    assert len(r._dataset_cache)==2
def test_cache_invalidates_changed_file_and_verifies_identity(tmp_path):
    r=KBDataReader(tmp_path)
    s=make(tmp_path,1,"book")
    assert r._dataset(s)["pages"][0]["blocks"][0]["normalized_text"]=="book"
    make(tmp_path,1,"washing machine")
    assert r._dataset(s)["pages"][0]["blocks"][0]["normalized_text"]=="washing machine"
    s.dataset_path.write_text(json.dumps({"dataset_id":"wrong","source_sha256":s.source_sha256,"pages":[]}),encoding="utf8")
    with pytest.raises(ValueError,match="định danh"):
        r._dataset(s)
def test_cache_is_reader_local(tmp_path):
    s=make(tmp_path,2,"bike")
    a,b=KBDataReader(tmp_path),KBDataReader(tmp_path)
    assert a._dataset(s) is not b._dataset(s)
