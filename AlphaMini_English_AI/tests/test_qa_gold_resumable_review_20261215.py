"""QA Gold importer must be resumable and never forge Gold signatures."""
import copy
import pytest
from scripts import competency_gold_review_import_v1 as qa


def test_qa_partial_approval_replay_is_idempotent_and_source_pinned():
    fixture=qa.read_fixture(qa.CANDIDATES)
    rows=qa.export_rows(fixture)
    rows[0].update(review_decision='APPROVED',pdf_checked='True',
      reviewer='Example QA Reviewer',review_note='In-memory fixture regression; no real teacher signed this.')
    first,count=qa.check_import(fixture,rows)
    assert count==1
    assert first['cases'][0]['review_status']=='APPROVED'
    assert first['cases'][0]['human_gold'] is True
    again,replayed=qa.check_import(first,rows)
    assert replayed==0
    assert again['cases'][0]['reviewed_at']==first['cases'][0]['reviewed_at']
    # Another batch can be submitted with the old approved row empty.
    second=qa.export_rows(first)
    second[1].update(review_decision='APPROVED',pdf_checked='True',
      reviewer='Example QA Reviewer',review_note='In-memory second QA fixture review; test only.')
    after,increment=qa.check_import(first,second)
    assert increment==1
    assert after['cases'][0]['review_status']=='APPROVED'
    assert after['cases'][1]['review_status']=='APPROVED'
    rows[0]['reviewer']='Different Reviewer'
    with pytest.raises(ValueError,match='ALREADY_REVIEWED_REQUIRES_REVISION'):
        qa.check_import(first,rows)


def test_qa_missing_attestation_cannot_be_approved():
    fixture=qa.read_fixture(qa.CANDIDATES)
    rows=qa.export_rows(fixture)
    rows[0]['review_decision']='APPROVED'
    with pytest.raises(ValueError,match='INCOMPLETE_INDEPENDENT_REVIEW_ATTESTATION'):
        qa.check_import(fixture,rows)
