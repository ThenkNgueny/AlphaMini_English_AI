"""Fresh-process OCR supervisor: no duplicates and fail-closed retry behavior."""
from scripts.resume_corpus_supervised import page_windows, _one_window
from src.ingestion.grade_collections import build_collections


def test_windows_are_unique_and_cover_exact_missing_pages():
    catalogue=build_collections()
    batches=page_windows(catalogue,window_pages=12)
    # Live OCR reduces the number of remaining windows over time;
    # never assert a fixed count for a moving source dataset.
    assert len(batches) == sum(
        (len(b["missing_pages"]) + 11) // 12
        for grade in catalogue["collections"] for b in grade["children"]
    )
    for grade in catalogue["collections"]:
        for child in grade["children"]:
            jobs=[j for j in batches if j["dataset_id"]==child["dataset_id"]]
            flattened=[page for j in jobs for page in j["page_numbers"]]
            assert flattened==child["missing_pages"]
            assert len(flattened)==len(set(flattened))
            assert all(len(j["page_numbers"])<=12 for j in jobs)


def test_supervisor_retries_fresh_worker_then_checks_json(monkeypatch,tmp_path):
    window={"grade":3,"volume":1,"dataset_id":"ds-abc","source_sha256":"a"*64,"page_numbers":[59,60]}
    remaining=[59,60]
    calls=[]
    def invoke(_,pages,*,batch_size):
        calls.append(tuple(pages))
        if len(calls)==1:
            return 2,"OCR process crashed"
        remaining.clear()
        return 0,"written and validated"
    monkeypatch.setattr("scripts.resume_corpus_supervised._invoke_window",invoke)
    monkeypatch.setattr(
        "scripts.resume_corpus_supervised._remaining_for_window",
        lambda *_args,**_kwargs:list(remaining),
    )
    out=_one_window(window,source_root=tmp_path,datasets_root=tmp_path,batch_size=4,max_attempts=2)
    assert out["status"]=="COMPLETE"
    assert calls==[(59,60),(59,60)]


def test_supervisor_remains_failed_after_all_retries(monkeypatch,tmp_path):
    window={"grade":3,"volume":1,"dataset_id":"ds-abc","source_sha256":"a"*64,"page_numbers":[59,60]}
    monkeypatch.setattr(
        "scripts.resume_corpus_supervised._remaining_for_window",
        lambda *_args,**_kwargs:[59,60],
    )
    monkeypatch.setattr(
        "scripts.resume_corpus_supervised._invoke_window",
        lambda *_args,**_kwargs:(2,"OCR failed"),
    )
    out=_one_window(window,source_root=tmp_path,datasets_root=tmp_path,batch_size=4,max_attempts=2)
    assert out["status"]=="FAILED_PAGES_REMAIN"
    assert out["remaining"]==[59,60]
    assert len(out["attempts"])==6
