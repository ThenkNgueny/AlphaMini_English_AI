"""Promotion gate / SHACL / staging / rollback tests.

All 'human approvals' in this file are synthetic TEST FIXTURES in temp dirs.
They are never written to the 774 real review records or production Fuseki.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import pytest
from rdflib import Graph

from src.ingestion import reviewed_vocab_promotion_v1 as core
from scripts import promote_reviewed_vocab_v1 as promotion


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    sha_bytes = b"synthetic-pdf-fixture-nonproduction"
    sha = hashlib.sha256(sha_bytes).hexdigest()
    source_pdf = (tmp_path/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf")
    source_pdf.parent.mkdir(parents=True)
    source_pdf.write_bytes(sha_bytes)
    canonical = source_pdf.parent.parent/"canonical.json"
    canonical.write_text(json.dumps({"book":{"source_sha256":sha},"pages":[],
                                      "blocks":[]},ensure_ascii=False),encoding="utf8")
    dataset = tmp_path/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
    dataset.parent.mkdir(parents=True)
    data={"dataset_id":"ds-"+sha[:16],"source_sha256":sha,"version":"2.0",
          "pages":[
              {"page_number":5,"blocks":[{"block_id":"unit-b1",
                   "normalized_text":"This is my book."}]},
              {"page_number":19,"blocks":[
                  {"block_id":"wordlist-b2","normalized_text":"book"},
                  {"block_id":"wordlist-meaning","normalized_text":"quyn sach"}]},
          ]}
    dataset.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
    profile=tmp_path/"data/working/unit_profiles_v1"/sha/"unit-01.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps({
        "grade":3,"volume":1,"unit":1,"source_graph":core.SOURCE_GRAPH+sha,
        "pdf_pages":{"start":4,"exclusive_end":7},
        "content_sha256":"b"*64,
    },ensure_ascii=False),encoding="utf8")
    source=tmp_path/core.REVIEW_SOURCE
    source.parent.mkdir(parents=True)
    row={
        "grade":"3","volume":"1","unit":"1","word_en":"book",
        "original_pdf_sha256":sha,"unit_source_page":"5",
        "unit_source_block":"unit-b1","wordlist_page":"19",
        "wordlist_block":"wordlist-b2","printed_ocr_vi":"quyn sach",
        "context_sentence":"This is my book.",
        "model_draft_vi":"quyển sách",
        "machine_output_decision":"REVIEW_REQUIRED_OCR_DRIFT",
    }
    with source.open("w",encoding="utf-8-sig",newline="") as fh:
        writer=csv.DictWriter(fh,fieldnames=list(core.REVIEW_FIELDS))
        writer.writeheader()
        writer.writerow({k:row.get(k,"") for k in core.REVIEW_FIELDS})
    monkeypatch.setattr(core,"REVIEW_SOURCE",core.REVIEW_SOURCE)
    approval=tmp_path/core.APPROVAL_CSV
    approval.parent.mkdir(parents=True)
    for file in ("education_shapes.ttl",):
        target=tmp_path/"ontology"/file
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(core.ROOT/"ontology"/file,target)
    extension = tmp_path/core.SHAPE
    extension.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(core.ROOT/core.SHAPE, extension)
    return tmp_path,row,source,approval,dataset,canonical


def _set_approval(corpus, **modifications):
    root,row,source,approval,*_=corpus
    record={k:row.get(k,"") for k in core.REVIEW_FIELDS}
    record.update({
        "approved_meaning_vi":"quyển sách",
        "reviewer":"Synthetic test reviewer",
        "reviewed_at_utc":"2026-11-23T10:00:00+00:00",
        "pdf_checked":"YES",
        "independent_human_confirmation":"YES",
        "decision":core.STATUS,
        "review_note":"Test-only PDF inspection fixture, not a human Gold claim",
    })
    record.update(modifications)
    with approval.open("w",encoding="utf-8-sig",newline="") as fh:
        writer=csv.DictWriter(fh,fieldnames=list(core.REVIEW_FIELDS))
        writer.writeheader();writer.writerow(record)
    return approval


def test_template_creates_pending_unapproved_rows_without_promoting(corpus):
    root,row,source,approval,dataset,canonical=corpus
    assert core.prepare_review_template(root=root)["status"]=="TEMPLATE_CREATED_ALL_PENDING"
    before=(dataset.read_bytes(),canonical.read_bytes())
    result=promotion.stage(root=root)
    assert result["status"]=="BLOCKED_NO_INDEPENDENTLY_APPROVED_VOCABULARY"
    assert result["approved_assertions"]==0
    assert (dataset.read_bytes(),canonical.read_bytes())==before
    assert core.prepare_review_template(root=root)["status"]=="TEMPLATE_EXISTS_UNCHANGED"


@pytest.mark.parametrize("field,value",[
    ("reviewer","ollama"),("reviewer",""),("pdf_checked","NO"),
    ("independent_human_confirmation",""),("review_note",""),
    ("approved_meaning_vi","<script>alert(1)</script>"),
    ("reviewed_at_utc","2099-01-01T00:00:00+00:00"),
])
def test_review_requires_explicit_human_pdf_signoff_and_safe_meaning(corpus,field,value):
    root,*_=corpus
    _set_approval(corpus, **{field:value})
    with pytest.raises(core.PromotionGateError):
        core.validate_approvals(root=root)


def test_original_review_identity_is_immutable(corpus):
    root,row,*_=corpus
    _set_approval(corpus,word_en="fakeword")
    with pytest.raises(core.PromotionGateError,match="frozen"):
        core.validate_approvals(root=root)


def test_pdf_source_hash_and_block_must_match(corpus):
    root,row,source,approval,dataset,canonical=corpus
    _set_approval(corpus)
    records,n=core.validate_approvals(root=root)
    assert n==1 and records[0]["meaning_vi"]=="quyển sách"
    assert records[0]["source_block"]=="unit-b1"
    assert records[0]["wordlist_block"]=="wordlist-b2"
    source_pdf=root/"data/canonical"/("s-"+row["original_pdf_sha256"][:32])/"sources/original.pdf"
    source_pdf.write_bytes(b"tampered")
    with pytest.raises(core.PromotionGateError,match="SHA"):
        core.validate_approvals(root=root)


def test_sha_and_shacl_validated_staging_is_read_only(corpus):
    root,row,source,approval,dataset,canonical=corpus
    _set_approval(corpus)
    old_ds,old_can=dataset.read_bytes(),canonical.read_bytes()
    result=promotion.stage(root=root)
    assert result["status"]=="STAGED_SHACL_VALID_NOT_PROMOTED"
    assert result["approved_assertions"]==1
    assert result["new_dataset_assertions"]==1
    assert result["shacl"]["conforms"] and result["shacl"]["triple_count"]>=14
    assert (dataset.read_bytes(),canonical.read_bytes())==(old_ds,old_can)
    for f in result["files"]:
        staged=json.loads((root/f["staged"]).read_text("utf8"))
        assert staged["reviewed_vocabulary_assertions"][0]["meaning_vi"]=="quyển sách"
    manifest=(root/promotion.RUNS/result["run_id"]/"manifest.json")
    assert manifest.exists()


def test_shacl_rejects_assertion_without_required_verified_translation(corpus):
    root,*_=corpus
    _set_approval(corpus)
    approved,_=core.validate_approvals(root=root)
    approved[0]["meaning_vi"]=""
    report=core.validate_rdf(approved,root=root)
    assert not report["conforms"]


def test_canonical_dataset_assertion_append_idempotent_and_no_ocr_rewrites(corpus):
    root,row,*_=corpus
    _set_approval(corpus)
    approved,_=core.validate_approvals(root=root)
    document={"dataset_id":"x","pages":[{"blocks":[{"raw_text":"original OCR"}]}]}
    first,added=promotion._stage_document(document,approved)
    assert added==1 and first["pages"]==document["pages"]
    second,count=promotion._stage_document(first,approved)
    assert count==0 and second==first
    conflict=[{**approved[0],"meaning_vi":"incorrect"}]
    with pytest.raises(core.PromotionGateError):
        promotion._stage_document(first,conflict)


def test_apply_rejects_without_confirm_and_no_approved(corpus):
    root,row,source,approval,dataset,canonical=corpus
    core.prepare_review_template(root=root)
    with pytest.raises(core.PromotionGateError,match="confirm"):
        promotion.apply(root=root)
    result=promotion.apply(root=root,confirm_production=True)
    assert result["approved_assertions"]==0
    assert not result["fuseki_updated"]


def test_readonly_fuseki_rdf_graph_is_correctly_anchored(corpus):
    root,*_=corpus
    _set_approval(corpus)
    records,_=core.validate_approvals(root=root)
    g=core.graph_from_assertions(records)
    assert any(str(o).endswith(":block:unit-b1") for s,p,o in g)
    assert all(str(s).startswith("urn:alphamini:reviewed-vocabulary:")
               for s,p,o in g)

class _FakeFuseki:
    """Isolated in-memory graph store; NEVER contacts production Fuseki."""
    def __init__(self):
        self.graphs = {}
        self.upload_calls = 0
        self.delete_calls = 0

    def upload_turtle(self, text, graph, replace=False):
        assert not replace
        from rdflib import Graph
        proposed=Graph().parse(data=text,format="turtle")
        self.graphs.setdefault(graph,Graph()).__iadd__(proposed)
        self.upload_calls+=1
        return 200

    def update(self, sparql):
        import re
        match=re.fullmatch(r"DELETE DATA \{ GRAPH <([^>]+)> \{\s*(.*)\s*\} \}",
                           sparql,flags=re.S)
        assert match,repr(sparql[:150])
        graph,triples=match.groups()
        delete=Graph().parse(data=triples,format="nt")
        for triple in delete:
            self.graphs.setdefault(graph,Graph()).remove(triple)
        self.delete_calls+=1
        return 200


def test_simulated_approval_can_commit_to_mock_fuseki_and_fake_dataset(corpus,monkeypatch):
    root,row,source,approval,dataset,canonical=corpus
    _set_approval(corpus)
    old_dataset=json.loads(dataset.read_text("utf8"))
    old_canonical=json.loads(canonical.read_text("utf8"))
    fake=_FakeFuseki()
    monkeypatch.setattr(promotion,"_source_block_in_fuseki",
                        lambda client,row:True)
    monkeypatch.setattr(promotion,"_graph_from_fuseki",
                        lambda client,uri:fake.graphs.get(uri,Graph()))
    result=promotion.apply(root=root,confirm_production=True,client=fake)
    assert result["status"]=="COMMITTED" and result["dataset_updated"]
    assert result["canonical_updated"] and result["fuseki_updated"]
    assert fake.upload_calls==1
    assert len(fake.graphs)==1
    after_dataset=json.loads(dataset.read_text("utf8"))
    after_canonical=json.loads(canonical.read_text("utf8"))
    assert after_dataset["pages"]==old_dataset["pages"]
    assert after_canonical["blocks"]==old_canonical["blocks"]
    for item in (after_dataset,after_canonical):
        assert len(item["reviewed_vocabulary_assertions"])==1
        assert item["reviewed_vocabulary_assertions"][0]["meaning_vi"]=="quyển sách"
    again=promotion.apply(root=root,confirm_production=True,client=fake)
    assert again["status"]=="ALREADY_COMMITTED_IDEMPOTENT"
    assert fake.upload_calls==1


def test_simulated_partial_failure_rolls_back_own_graph_and_files(corpus,monkeypatch):
    root,row,source,approval,dataset,canonical=corpus
    _set_approval(corpus)
    old_ds=dataset.read_bytes()
    old_can=canonical.read_bytes()
    fake=_FakeFuseki()
    monkeypatch.setattr(promotion,"_source_block_in_fuseki",
                        lambda client,row:True)
    monkeypatch.setattr(promotion,"_graph_from_fuseki",
                        lambda client,uri:fake.graphs.get(uri,Graph()))
    real_replace=promotion._replace_from_staged
    calls=[0]
    def crash_after_first_write(root,row):
        real_replace(root,row)
        calls[0]+=1
        if calls[0]==1:
            raise RuntimeError("simulated filesystem failure after first file")
    monkeypatch.setattr(promotion,"_replace_from_staged",crash_after_first_write)
    with pytest.raises(RuntimeError,match="simulated"):
        promotion.apply(root=root,confirm_production=True,client=fake)
    assert dataset.read_bytes()==old_ds
    assert canonical.read_bytes()==old_can
    assert fake.upload_calls==1 and fake.delete_calls==1
    assert all(len(graph)==0 for graph in fake.graphs.values())
    run=list((root/promotion.RUNS).glob("*/manifest.json"))
    assert len(run)==1
    manifest=json.loads(run[0].read_text("utf8"))
    assert manifest["status"]=="ROLLED_BACK"


def test_changed_fuseki_graph_conflict_blocks_file_update(corpus,monkeypatch):
    root,row,source,approval,dataset,canonical=corpus
    _set_approval(corpus)
    initial_ds=dataset.read_bytes()
    fake=_FakeFuseki()
    approved,_=core.validate_approvals(root=root)
    uri=approved[0]["graph"]
    conflicting=core.graph_from_assertions(approved)
    from rdflib import Literal
    from src.ingestion.reviewed_vocab_promotion_v1 import EX
    subject=next(iter(set(conflicting.subjects())))
    conflicting.remove((subject,EX.translationVi,None))
    conflicting.add((subject,EX.translationVi,Literal("sai nghĩa",lang="vi")))
    fake.graphs[uri]=conflicting
    monkeypatch.setattr(promotion,"_source_block_in_fuseki",
                        lambda client,row:True)
    monkeypatch.setattr(promotion,"_graph_from_fuseki",
                        lambda client,uri:fake.graphs.get(uri,Graph()))
    with pytest.raises(core.PromotionGateError,match="Conflicting"):
        promotion.apply(root=root,confirm_production=True,client=fake)
    assert dataset.read_bytes()==initial_ds
    assert fake.upload_calls==0


def test_qa_reads_only_promoted_human_signoff_not_machine_shadow(corpus,monkeypatch):
    from src.question_answering import unit_approved_meanings_v1 as qa
    root,row,source,approval,dataset,canonical=corpus
    sha=row["original_pdf_sha256"]
    graph=core.SOURCE_GRAPH+sha
    profile=json.loads((root/"data/working/unit_profiles_v1"/sha/"unit-01.json").read_text("utf8"))
    term={"word":"book","source":{"graph":graph,"block":"unit-b1","page":5}}
    monkeypatch.setattr(qa,"ROOT",root)
    qa._verified_dataset.cache_clear()
    assert qa.approved_unit_word_meanings(profile,[term])=={}
    _set_approval(corpus)
    fake=_FakeFuseki()
    monkeypatch.setattr(promotion,"_source_block_in_fuseki",lambda *_:True)
    monkeypatch.setattr(promotion,"_graph_from_fuseki",
                        lambda client,uri:fake.graphs.get(uri,Graph()))
    promotion.apply(root=root,confirm_production=True,client=fake)
    qa._verified_dataset.cache_clear()
    entries=qa.approved_unit_word_meanings(profile,[term])
    assert entries["book"]["meaning_vi"]=="quyển sách"
    assert entries["book"]["status"]=="INDEPENDENT_HUMAN_PDF_APPROVED"
    assert qa.approved_unit_word_meanings(profile,[{
        "word":"book","source":{"graph":graph,"block":"fake-source-block","page":5}
    }])=={}
    assert qa.approved_unit_word_meanings({
        **profile,"content_sha256":"f"*64
    },[term])=={}

