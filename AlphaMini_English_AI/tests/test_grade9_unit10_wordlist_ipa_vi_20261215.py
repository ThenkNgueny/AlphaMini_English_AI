"""Grade 9 / Unit 10: 10/10 IPA + Vietnamese meanings, PDF-anchored.

Check both Unit overview and standalone list. A falsified or stale source
image SHA, PDF SHA, source headword or another Unit must fail closed.
"""
from __future__ import annotations
import json
from pathlib import Path
from shutil import copy2
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_scoped_learning_v1 import parse_learning
from src.question_answering.source_unit_vocabulary_v3 import verified_unit_vocabulary
from src.question_answering.unit_wordlist_display_fallback_v1 import display_wordlist_values
from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_meaning, learner_ipa
from src.web.app import app
from src.web import db


EXPECTED={
    "affect":"gây ảnh hưởng",
    "appreciate":"đánh giá cao",
    "droppings":"phân (động vật)",
    "essential":"vô cùng quan trọng",
    "ecological balance":"cân bằng sinh thái",
    "fertiliser":"phân bón",
    "harm":"làm hại",
    "observe":"quan sát, chú ý",
    "pole":"cực (Bắc/Nam)",
    "threat":"nỗi đe dọa",
}
NEW_IPA={
    "essential":"/ɪˈsenʃəl/",
    "ecological balance":"/ˌiːkəˈlɒdʒɪkəl ˈbæləns/",
    "fertiliser":"/ˈfɜːtəlaɪzə/",
}


@pytest.fixture(scope="module")
def lesson():
    reader=KBDataReader()
    source=reader.registered_source(9,1)
    profile=json.loads(
        (reader.profiles_root/source.source_sha256/"unit-10.json").read_text("utf8")
    )
    rows=fetch_unit_words(profile)
    assert len(rows)==10
    return reader,source,profile,rows


def test_pdf_review_restores_ten_meanings_and_ipa(lesson):
    reader,source,profile,published=lesson
    actual=display_wordlist_values(profile,published)
    assert {entry["word"] for entry in actual}==set(EXPECTED)
    for entry in actual:
        word=entry["word"]
        vi,_=learner_meaning(entry)
        ipa,_=learner_ipa(entry)
        assert vi==EXPECTED[word],word
        assert ipa and ipa.startswith("/") and ipa.endswith("/"),word
        if word in NEW_IPA:
            assert ipa==NEW_IPA[word]
            assert entry["display_ipa_origin"] == (
                "pdf_wordlist_visual_transcription_not_teacher_gold")
    pole=next(x for x in actual if x["word"]=="pole")
    assert pole["display_meaning_origin"]==(
        "pdf_wordlist_visual_transcription_not_teacher_gold")


def test_complete_lesson_answer_contains_all_ten_pairs(lesson):
    reader,source,profile,published=lesson
    result=verified_unit_vocabulary(
        profile,"Unit 10 lớp 9 gồm những từ vựng nào?",reader=reader)
    assert result is not None
    text,anchors=result
    assert len(anchors)==10
    for word,vi in EXPECTED.items():
        line=next((x for x in text.splitlines() if x.startswith("- **"+word+"**")),None)
        assert line and vi in line and line.count("/")>=2,(word,line)
    assert "IPA: chưa có nguồn đối chiếu" not in text
    assert "Nghĩa: OCR chưa đối chiếu" not in text


def test_unit_wordlist_always_asks_for_vi_and_ipa_by_default():
    request=parse_learning("Cho từ vựng của Unit 10 lớp 9 tập 1")
    assert request and request.grade==9 and request.unit==10
    assert request.meaning and request.ipa


def test_malformed_image_sha_cannot_override_ipa(lesson,tmp_path,monkeypatch):
    import src.question_answering.unit_wordlist_pdf_visual_overlay_v2 as overlay
    reader,source,profile,published=lesson
    origin=overlay.BASE/source.source_sha256
    dest=tmp_path/source.source_sha256
    dest.mkdir()
    doc=json.loads((origin/"unit-10.json").read_text("utf8"))
    src_img=origin/doc["evidence_image"]
    copy2(src_img,dest/src_img.name)
    doc["evidence_sha256"]="0"*64
    (dest/"unit-10.json").write_text(json.dumps(doc,ensure_ascii=False),"utf8")
    monkeypatch.setattr(overlay,"BASE",tmp_path)
    repaired=display_wordlist_values(profile,published)
    essential=next(x for x in repaired if x["word"]=="essential")
    assert learner_ipa(essential)[0] is None
    assert learner_meaning(next(x for x in repaired if x["word"]=="pole"))[0] is None


def test_visual_review_does_not_cross_unit(lesson):
    reader,source,profile,published=lesson
    altered={**profile,"unit":9}
    restored=display_wordlist_values(altered,published)
    essential=next(x for x in restored if x["word"]=="essential")
    assert learner_ipa(essential)[0] is None


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("question",[
    "Unit 10 lớp 9 tập 1 học gì?",
    "Cho từ vựng của Unit 10 lớp 9 tập 1",
])
def test_http_both_unit_paths_render_all_ipa_and_meaning(question,mode):
    kb,rag={"kb":(True,False),"rag":(False,True),
            "hybrid":(True,True)}[mode]
    sid="qa_ipa_20261215_"+uuid.uuid4().hex
    try:
        with TestClient(app) as client:
            response=client.post("/api/chat",json={
                "question":question,"session_id":sid,
                "kb_enabled":kb,"rag_enabled":rag,
                "ollama_enabled":False,"use_qwen3":False,
            })
            assert response.status_code==200,response.text
            out=response.json()
            assert out.get("error") is None,out
            answer=out["answer_text"]
            for word,vi in EXPECTED.items():
                line=next((x for x in answer.splitlines()
                           if "**"+word+"**" in x),None)
                assert line and vi in line,(mode,question,word,line)
                assert line.count("/")>=2,(mode,question,word,line)
            assert out.get("evidence"),out
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("DELETE FROM chat_session WHERE id=?",(sid,))
            connection.commit()
