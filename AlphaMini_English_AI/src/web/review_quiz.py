"""Source-grounded vocabulary quiz engine for the native AlphaMini review UI.

The single registered KB Dataset is authoritative. Only source-image checked
glossary rows with exact source anchors are eligible; never infer missing
Vietnamese meanings with an LLM or trust unreviewed OCR for scoring.

Quiz state is an attempt snapshot, NOT a second knowledge base. Answer keys
are never served before the student responds. Results are server-graded.
"""
from __future__ import annotations

import json
from contextlib import closing
import random
import re
import secrets
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

from src.data_source import datasets_root
from .review_sources import selected_book
from .review_source_cloze import candidates as source_cloze_candidates, source_question_bank
from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term,
    _visually_checked_overrides,
)

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "web" / "review.db"
_ID = re.compile(r"^[a-zA-Z0-9_-]{25,80}$")
_UNIT = re.compile(r"^Unit\s+(\d{1,2})$", re.I)
_WORD = re.compile(r"^[A-Za-z][A-Za-z '\-’()]{0,65}$")
_rng = random.SystemRandom()


class QuizError(ValueError):
    pass


def _conn(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("""CREATE TABLE IF NOT EXISTS review_attempt (
        id TEXT PRIMARY KEY, grade INTEGER NOT NULL, volume INTEGER NOT NULL,
        unit INTEGER, created_at REAL NOT NULL, finished_at REAL,
        payload TEXT NOT NULL)""")
    return conn


@lru_cache(maxsize=32)
def _verified_book(sha: str, filename: str, mtime_ns: int, size: int,
                   grade: int, volume: int, review_signature: tuple):
    """Cache only checked rows; invalidated when the registered Dataset changes."""
    data = json.loads(Path(filename).read_text(encoding="utf8"))
    if (data.get("source_sha256") != sha
            or data.get("dataset_id") != "ds-" + sha[:16]):
        raise QuizError("Dataset không khớp đăng ký trong KB.")
    raw = glossary_rows_for_term(data, None, grade=grade, volume=volume)
    valid = []
    for row in raw:
        meaning, _ipa, checked = _visually_checked_overrides(row)
        if not checked or not meaning:
            continue
        word = row.word.strip()
        meaning = " ".join(str(meaning).strip().split())
        if not _WORD.fullmatch(word) or not (2 <= len(meaning) <= 145):
            continue
        if any(x in meaning.casefold() for x in ("chưa đối chiếu", "chưa xác minh", "không rõ", "???")):
            continue
        match = _UNIT.fullmatch(str(row.unit_text or "").strip())
        unit = int(match.group(1)) if match else None
        anchor = next((bid for part,bid,_ in row.parts if part == "headword"), None)
        if not anchor or not 1 <= row.page <= 1000:
            continue
        valid.append({
            "word": word, "meaning": meaning, "unit": unit, "page": row.page,
            "source_sha256": sha, "source_block_id": anchor, "volume": volume,
        })
    # Ambiguous spellings cannot be graded by one Vietnamese gloss.
    meanings = {}
    for v in valid:
        meanings.setdefault(v["word"].casefold(), set()).add(v["meaning"].casefold())
    unique = {}
    for row in valid:
        word = row["word"].casefold()
        if len(meanings[word]) != 1: continue
        unique.setdefault(word, row)
    return tuple(unique.values())


def _book(grade: int, volume: int, subject: str | None = None,
          source_id: str | None = None):
    selected = selected_book(subject, grade, volume, source_id)
    sha = selected["source_sha256"]
    filename = datasets_root() / selected["dataset_id"] / "dataset.json"
    stat = filename.stat()
    # Only the physically published SHA-matching Dataset is used. When other
    # domains are ingested later, their own validated data can enter this
    # inventory without inventing answer keys from raw uploaded PDFs.
    ledgers = [
        ROOT / "data/reviewed/v3_glossary_source_checks.json",
        ROOT / "data/reviewed/wordlist_visual_rows" / (sha + ".json"),
        ROOT / "data/reviewed/wordlist_geometry" / (sha + ".json"),
    ]
    signature = tuple(
        (f.stat().st_mtime_ns, f.stat().st_size) if f.is_file() else (0, 0)
        for f in ledgers
    )
    return _verified_book(sha, str(filename.resolve()),
                          stat.st_mtime_ns, stat.st_size, grade, volume, signature)


def catalog(grade: int, volume: int, subject: str | None = None,
            source_id: str | None = None) -> dict:
    try:
        selected = selected_book(subject, grade, volume, source_id)
        verified = list(_book(grade, volume, selected["subject_id"], selected["dataset_id"]))
        verbatim = source_cloze_candidates(grade, volume, selected["subject_id"], selected["dataset_id"])
    except (ValueError, OSError) as exc:
        return {"grade": grade, "volume": volume, "total": 0,
                "units": [], "available": False,
                "message": str(exc), "subject": subject, "source_id": source_id}

    # One unreviewed translation never becomes an answer key. Source-cloze
    # requires exact character-level matches against the published SourceBlock.
    vocab_usable = (len(verified) >= 3
                    and len({r["meaning"].casefold() for r in verified}) >= 4)
    units = sorted(
        {r["unit"] for r in verbatim if r["unit"] is not None}
        | ({r["unit"] for r in verified if r["unit"] is not None} if vocab_usable else set())
    )
    unit_counts = []
    for unit in units:
        v = sum(r["unit"] == unit for r in verified) if vocab_usable else 0
        c = sum(r["unit"] == unit for r in verbatim)
        unit_counts.append({"unit": unit, "count": v + c, "vocabulary": v, "source_cloze": c})
    total_vocab = len(verified) if vocab_usable else 0
    total_cloze = len(verbatim)
    ready = total_vocab + total_cloze >= 3
    return {
        "grade": grade, "volume": volume, "subject": selected["subject_id"],
        "source_id": selected["dataset_id"], "source_label": selected["label"],
        "total": total_vocab + total_cloze,
        "vocabulary_count": total_vocab,
        "source_cloze_count": total_cloze,
        "question_types": (
            (["vocabulary_meaning"] if vocab_usable else [])
            + (["source_cloze"] if total_cloze >= 3 else [])
        ),
        "units": unit_counts, "available": ready,
        "message": (
            f"{total_vocab} từ–nghĩa đã đối chiếu; {total_cloze} câu trích "
            "có thể điền từ theo nguyên văn sách. Đoạn nguồn OCR chưa được "
            "giáo viên thẩm định độc lập."
            if ready else
            "Sách đã được đăng ký trong KB, nhưng chưa đủ câu hỏi nguồn "
            "đáng tin cậy để chấm điểm. Không tự tạo nghĩa hoặc đáp án."
        ),
    }


def _new_questions(grade: int, volume: int, unit: int | None, count: int,
                   subject: str | None = None, source_id: str | None = None):
    selected = selected_book(subject, grade, volume, source_id)
    book = list(_book(grade, volume, selected["subject_id"], selected["dataset_id"]))
    pool = [row for row in book if unit is None or row["unit"] == unit]
    meanings = {row["meaning"].casefold() for row in book}
    rng = random.SystemRandom()
    questions = []
    if len(pool) >= 3 and len(meanings) >= 4:
        rng.shuffle(pool)
        for row in pool:
            wrong = []
            seen = {row["meaning"].casefold()}
            others = book.copy()
            rng.shuffle(others)
            for other in others:
                value = other["meaning"]
                if value.casefold() in seen:
                    continue
                seen.add(value.casefold())
                wrong.append(value)
                if len(wrong) == 3:
                    break
            if len(wrong) < 3:
                continue
            options = [row["meaning"], *wrong]
            rng.shuffle(options)
            questions.append({
                "word": row["word"], "prompt": "Từ tiếng Anh này có nghĩa là gì?",
                "kind": "vocabulary_meaning",
                "options": options,
                "correct": options.index(row["meaning"]),
                "source_sha256": row["source_sha256"],
                "source_block_id": row["source_block_id"],
                "page": row["page"], "unit": row["unit"],
                "policy": "source_image_checked_not_teacher_gold",
            })
            if len(questions) >= count:
                break
    # When a grade has the textbook but no verified bilingual glossary
    # (7,9,11,12 currently), use *literal* source-cloze questions instead.
    # Also covers units outside the limited verified wordlist for grade 10.
    if len(questions) < count:
        quotes = source_question_bank(
            grade, volume, selected["subject_id"], selected["dataset_id"],
            unit, count - len(questions) if count - len(questions) >= 3 else 3,
        )
        questions.extend(quotes[:max(0, count - len(questions))])
    if len(questions) < 3:
        raise QuizError("Phạm vi này chưa có tối thiểu ba câu hỏi đủ bằng chứng từ sách.")
    rng.shuffle(questions)
    return questions


def _public(state: dict, include_feedback: bool = True) -> dict:
    index = len(state["answers"])
    complete = index == len(state["questions"])
    item = None if complete else state["questions"][index]
    awaiting_start = bool(item and state["expires_at"] is None)
    remaining = (state["time_limit"] if awaiting_start else
                 max(0, state["expires_at"] - time.time()) if item else 0)
    return {
        "attempt_id": state["attempt_id"],
        "grade": state["grade"], "volume": state["volume"],
        "subject": state.get("subject"), "source_id": state.get("source_id"),
        "unit": state["unit"], "question_count": len(state["questions"]),
        "index": index, "complete": complete,
        "awaiting_start": awaiting_start,
        "score": state["score"],
        "question": ({
            "word": item["word"], "options": item["options"],
            "prompt": item.get("prompt", "Chọn đáp án đúng theo nguồn sách."),
            "kind": item.get("kind", "vocabulary_meaning"),
            "source_page": item.get("page"),
            "seconds_left": round(remaining, 1),
            "time_limit": state["time_limit"],
        } if item else None),
        "feedback": (state["answers"] if include_feedback else []),
        "source_policy": (
            "mixed_source_checked_and_verbatim_ocr"
            if any(q.get("kind") == "source_cloze" for q in state["questions"])
            else "source_image_checked_not_teacher_gold"
        ),
    }


def _load(conn, attempt_id: str):
    if not _ID.fullmatch(attempt_id):
        raise QuizError("Mã lượt ôn tập không hợp lệ.")
    row = conn.execute("SELECT payload FROM review_attempt WHERE id=?",
                       (attempt_id,)).fetchone()
    if row is None:
        raise QuizError("Không tìm thấy lượt ôn tập.")
    return json.loads(row["payload"])


def start(grade: int, volume: int, unit: int | None,
          count: int, time_limit: int, *, subject: str | None = None,
          source_id: str | None = None, db_path: Path = DB_PATH):
    if not (1 <= grade <= 12 and 1 <= volume <= 2 and
            (unit is None or 1 <= unit <= 30)):
        raise QuizError("Phạm vi sách không hợp lệ.")
    if not (3 <= count <= 20) or time_limit not in {15, 20, 30}:
        raise QuizError("Cấu hình bài kiểm tra không hợp lệ.")
    selected = selected_book(subject, grade, volume, source_id)
    questions = _new_questions(grade, volume, unit, count, selected["subject_id"], selected["dataset_id"])
    now = time.time()
    state = {
        "attempt_id": secrets.token_urlsafe(27),
        "grade": grade, "volume": volume, "unit": unit,
        "subject": selected["subject_id"], "source_id": selected["dataset_id"],
        "subject_label": selected["subject"], "book_label": selected["label"],
        "questions": questions, "answers": [], "score": 0,
        "created_at": now, "expires_at": now + time_limit,
        "time_limit": time_limit, "finished_at": None,
    }
    with closing(_conn(db_path)) as conn:
        conn.execute("INSERT INTO review_attempt VALUES (?,?,?,?,?,?,?)", (
            state["attempt_id"], grade, volume, unit, now, None,
            json.dumps(state, ensure_ascii=False),
        ))
    return _public(state)


def get(attempt_id: str, *, db_path: Path = DB_PATH):
    with closing(_conn(db_path)) as conn:
        return _public(_load(conn, attempt_id))


def answer(attempt_id: str, index: int, choice: int | None,
           *, db_path: Path = DB_PATH):
    conn = _conn(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        state = _load(conn, attempt_id)
        if state["finished_at"] is not None:
            raise QuizError("Lượt kiểm tra đã hoàn thành.")
        if index != len(state["answers"]):
            raise QuizError("Câu hỏi đã được chấm hoặc thứ tự trả lời không hợp lệ.")
        question = state["questions"][index]
        if choice is not None and not (0 <= choice < len(question["options"])):
            raise QuizError("Lựa chọn không hợp lệ.")
        timely = time.time() <= state["expires_at"]
        correct = bool(timely and choice is not None and choice == question["correct"])
        earned = (100 + int(50 * max(0, state["expires_at"] - time.time())
                            / state["time_limit"])) if correct else 0
        state["score"] += earned
        feedback = {
            "index": index,
            "word": question["word"],
            "selected": choice,
            "correct_index": question["correct"],
            "correct_answer": question["options"][question["correct"]],
            "options": question["options"],
            "correct": correct,
            "timed_out": not timely or choice is None,
            "points": earned,
            "source_block_id": question["source_block_id"],
            "source_page": question.get("page"),
            "kind": question.get("kind", "vocabulary_meaning"),
            "policy": question.get("policy", "source_image_checked_not_teacher_gold"),
        }
        state["answers"].append(feedback)
        if len(state["answers"]) == len(state["questions"]):
            state["finished_at"] = time.time()
        else:
            # Hold the next question until the student finishes reading feedback.
            state["expires_at"] = None
        conn.execute("UPDATE review_attempt SET payload=?,finished_at=? WHERE id=?",
                     (json.dumps(state, ensure_ascii=False),
                      state["finished_at"], attempt_id))
        conn.commit()
        return {"result": feedback, **_public(state)}
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()



def next_question(attempt_id: str, index: int, *, db_path: Path = DB_PATH):
    conn = _conn(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        state = _load(conn, attempt_id)
        if state["finished_at"] is not None:
            raise QuizError("Lượt kiểm tra đã hoàn thành.")
        if index != len(state["answers"]):
            raise QuizError("Thứ tự câu hỏi không hợp lệ.")
        if state["expires_at"] is None:
            state["expires_at"] = time.time() + state["time_limit"]
            conn.execute("UPDATE review_attempt SET payload=? WHERE id=?",
                         (json.dumps(state, ensure_ascii=False), attempt_id))
        conn.commit()
        return _public(state)
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

def history(limit: int = 20, *, db_path: Path = DB_PATH):
    with closing(_conn(db_path)) as conn:
        rows = conn.execute(
            "SELECT payload FROM review_attempt ORDER BY created_at DESC LIMIT ?",
            (min(50, max(1, limit)),)).fetchall()
    result = []
    for row in rows:
        state = json.loads(row["payload"])
        result.append({
            "attempt_id": state["attempt_id"], "grade": state["grade"],
            "volume": state["volume"], "unit": state["unit"],
            "subject": state.get("subject"), "subject_label": state.get("subject_label"),
            "book_label": state.get("book_label"),
            "score": state["score"], "correct": sum(a["correct"] for a in state["answers"]),
            "answered": len(state["answers"]),
            "count": len(state["questions"]),
            "finished_at": state["finished_at"],
        })
    return result
