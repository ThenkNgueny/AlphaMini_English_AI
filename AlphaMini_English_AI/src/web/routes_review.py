"""Review/Quiz REST, native to the one AlphaMini FastAPI application."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import review_quiz as engine
from .review_sources import inventory

router = APIRouter(prefix="/api/review", tags=["Review and quiz"])


def _require_local(request: Request, *, post: bool = False):
    if (request.client is None or request.client.host != "127.0.0.1"
            or request.headers.get("host") != "127.0.0.1:8000"):
        raise HTTPException(403, "Quiz chỉ phục vụ trên máy cục bộ.")
    origin = request.headers.get("origin")
    if origin and origin != "http://127.0.0.1:8000":
        raise HTTPException(403, "Nguồn truy cập không hợp lệ.")
    site = request.headers.get("sec-fetch-site", "")
    if site in ("cross-site", "same-site"):
        raise HTTPException(403, "Nguồn truy cập không hợp lệ.")
    if post and request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Chỉ chấp nhận JSON.")


class StartRequest(BaseModel):
    subject: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    source_id: str | None = Field(default=None, pattern=r"^ds-[a-f0-9]{16}$")
    grade: int = Field(ge=1, le=12)
    volume: int = Field(default=1, ge=1, le=2)
    unit: int | None = Field(default=None, ge=1, le=30)
    count: int = Field(default=10, ge=3, le=20)
    time_limit: int = Field(default=20)


class NextRequest(BaseModel):
    attempt_id: str = Field(min_length=25, max_length=80)
    index: int = Field(ge=0, le=20)


class AnswerRequest(BaseModel):
    attempt_id: str = Field(min_length=25, max_length=80)
    index: int = Field(ge=0, le=20)
    choice: int | None = Field(default=None, ge=0, le=3)


def _checked(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except engine.QuizError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(409, "Chưa có nguồn tri thức hợp lệ trong phạm vi này.") from exc


@router.get("/subjects")
def subjects(request: Request):
    _require_local(request)
    return _checked(inventory)


@router.get("/catalog")
def catalog(request: Request, grade: int = 1, volume: int = 1,
            subject: str | None = None, source_id: str | None = None):
    _require_local(request)
    if not 1 <= grade <= 12 or not 1 <= volume <= 2:
        raise HTTPException(422, "Khối lớp hoặc tập không hợp lệ.")
    return _checked(engine.catalog, grade, volume, subject, source_id)


@router.post("/start")
def start(request: Request, body: StartRequest):
    _require_local(request, post=True)
    return _checked(engine.start, body.grade, body.volume,
                    body.unit, body.count, body.time_limit,
                    subject=body.subject, source_id=body.source_id)


@router.get("/attempt/{attempt_id}")
def attempt(request: Request, attempt_id: str):
    _require_local(request)
    return _checked(engine.get, attempt_id)


@router.post("/answer")
def answer(request: Request, body: AnswerRequest):
    _require_local(request, post=True)
    return _checked(engine.answer, body.attempt_id, body.index, body.choice)


@router.post("/next")
def next_question(request: Request, body: NextRequest):
    _require_local(request, post=True)
    return _checked(engine.next_question, body.attempt_id, body.index)


@router.get("/history")
def history(request: Request):
    _require_local(request)
    return {"attempts": _checked(engine.history)}
