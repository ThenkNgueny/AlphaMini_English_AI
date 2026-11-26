"""Deterministic 240-case multilingual QA sweep cannot cherry-pick QA success."""
from pathlib import Path
from src.ingestion.grade_collections import build_collections
from scripts.qa_v3_bilingual_page_sweep import select_stratified_pages


def test_stratified_source_pages_cover_all_8_books_without_duplicates():
    cat=build_collections()
    seen=0
    for grade in cat["collections"]:
        for child in grade["children"]:
            folder=Path("data/datasets")/child["dataset_id"]
            pages=select_stratified_pages(folder,per_book=15)
            assert len(pages)==len(set(pages))==15
            assert all(p in child["processed_pages"] for p in pages)
            assert pages==sorted(pages)
            seen+=2*len(pages)
    # Original 8-source Grade 1-5 corpus used 240 questions; with 8 newly
    # ingested Grade 6-12 sources, stratification covers 16 physical PDFs.
    assert seen == 2 * 15 * sum(len(c['children']) for c in cat['collections'])
    assert seen == 480


def test_repeated_selection_is_input_deterministic():
    p=Path("data/datasets/ds-0d20233d637d6d93")
    assert select_stratified_pages(p)==select_stratified_pages(p)
