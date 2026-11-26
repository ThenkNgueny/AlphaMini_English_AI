"""Rebuild the same RAG index search actually prefers; protect source boundaries."""
from dataclasses import dataclass
from pathlib import Path
from src.rag.pipeline_adapter import KBRagProvider

@dataclass
class FakeSource:
    dataset_id:str="ds-a"
    source_sha256:str="a"*64

class FakeReader:
    def registered_source(self, grade, volume):
        assert (grade,volume)==(5,1)
        return FakeSource()

class FakeService:
    def __init__(self,root,shared):
        self.root=root
        self.shared=shared
        self.calls=[]
        self.search_count=0
    def _index_dir(self, source, unit):
        return self.root/("all-units" if unit is None else f"unit-{unit:02d}")
    def search(self, question, *,grade,volume,unit,top_k):
        self.search_count+=1
        if self.search_count==1:
            raise ValueError("stale manifest")
        return ["source-anchored-hit"]
    def sync_from_kb(self,grade,volume,*,unit):
        self.calls.append((grade,volume,unit))

def _provider(tmp_path,has_shared):
    folder=tmp_path/"all-units"
    if has_shared:
        folder.mkdir()
        (folder/"manifest.json").write_text("{}")
    provider=object.__new__(KBRagProvider)
    provider.reader=FakeReader()
    provider.service=FakeService(tmp_path,has_shared)
    return provider

def test_stale_shared_manifest_rebuilds_shared_not_unit(tmp_path):
    provider=_provider(tmp_path,True)
    assert provider._kb_matches("question",5,1,2,5)==["source-anchored-hit"]
    assert provider.service.calls==[(5,1,None)]

def test_missing_shared_manifest_rebuilds_specific_unit(tmp_path):
    provider=_provider(tmp_path,False)
    assert provider._kb_matches("question",5,1,2,5)==["source-anchored-hit"]
    assert provider.service.calls==[(5,1,2)]
