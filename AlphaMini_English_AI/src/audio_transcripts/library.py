"""Read-only, source-hash-checked Global Success listening transcripts.

The Git commit contains TXT transcripts only, NOT original MP3/WAV audio.
The catalog and Fuseki store names, paths, hashes and scope metadata only.
Text is opened from src/audio_transcripts when a specific track is requested.
No textbook-PDF or human-Gold provenance is asserted by this source.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import re
import unicodedata

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "catalog.json"
COMMIT = "21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3"
GRAPH = f"urn:alphamini:audio-transcript-index:v1:{COMMIT}"
_SECTION = re.compile(r"\b(review|unit|starter)\s*0*(\d{1,2})?\b", re.I)
_TRACK = re.compile(r"\btrack\s*0*(\d{1,3})\b", re.I)
_GRADE = re.compile(r"\b(?:lop|grade|class)\s*0*(\d{1,2})\b", re.I)
_INTENT = re.compile(
    r"\b(?:audio|transcript|track|txt|bai nghe|doan nghe|luyen nghe|"
    r"noi dung nghe|ban nghe|file nghe|phien am nghe|nghe review|nghe unit)\b",
    re.I,
)


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
                   if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Request:
    grade: int | None
    section_kind: str | None
    section_number: int | None
    track: int | None


def parse_request(question: str, *, grade_scope: int | None = None,
                  unit_scope: int | None = None) -> Request | None:
    """Recognize ONLY clear listening/transcript questions, not general Unit QA."""
    norm = _fold(str(question or ""))
    if not _INTENT.search(norm):
        return None
    grades={int(x) for x in _GRADE.findall(norm)}
    sections={(kind.lower(),int(num) if num else None)
              for kind,num in _SECTION.findall(norm)}
    tracks={int(x) for x in _TRACK.findall(norm)}
    if len(grades)>1 or len(sections)>1 or len(tracks)>1:
        return Request(None,None,None,None)
    grade=next(iter(grades),grade_scope)
    if grade is not None and grade_scope is not None and grade!=grade_scope:
        return Request(None,None,None,None)
    if sections:
        kind,number=next(iter(sections))
    elif unit_scope is not None:
        kind,number="unit",unit_scope
    else:
        kind,number=None,None
    # A Review request cannot escape the active hard Unit lock.
    if unit_scope is not None and (kind!="unit" or number!=unit_scope):
        return Request(None,None,None,None)
    if grade is not None and not 1<=grade<=12:
        return Request(None,None,None,None)
    track=next(iter(tracks),None)
    return Request(grade,kind,number,track)


@lru_cache(maxsize=8)
def _catalog_read(modified_ns: int, size: int) -> tuple[dict,...]:
    data=json.loads(CATALOG.read_text("utf8"))
    if (data.get("schema")!="alphamini-audio-transcript-catalog-v1"
            or data.get("source_commit")!=COMMIT or data.get("transcript_count")!=1419
            or data.get("has_source_audio") is not False):
        raise ValueError("Audio transcript catalog metadata mismatch")
    entries=data.get("entries")
    if not isinstance(entries,list) or len(entries)!=1419:
        raise ValueError("Audio transcript catalog is incomplete")
    return tuple(entries)


def catalog() -> tuple[dict,...]:
    stat=CATALOG.stat()
    return _catalog_read(stat.st_mtime_ns,stat.st_size)


def matching(req: Request) -> list[dict]:
    if req.grade is None:
        return []
    return [entry for entry in catalog()
            if entry["grade"]==req.grade
            and (req.section_kind is None
                 or (entry["section_kind"]==req.section_kind
                     and entry["section_number"]==req.section_number))
            and (req.track is None or entry["track_number"]==req.track)]


def verified_transcript(entry: dict) -> str:
    """Read exact registered text only; validate filename, scope, SHA, size."""
    canonical=next((row for row in catalog() if row["id"]==entry.get("id")),None)
    if canonical is None or any(canonical.get(key)!=entry.get(key)
            for key in ("grade","section_kind","section_number","track_number",
                        "relative_path","sha256","bytes","source_commit")):
        raise ValueError("Audio transcript reference is not catalogued")
    path=(ROOT / canonical["relative_path"]).resolve()
    if not path.is_relative_to(ROOT.resolve()) or path.suffix.lower()!=".txt":
        raise ValueError("Audio transcript path escapes the local library")
    raw=path.read_bytes()
    if (len(raw)!=canonical["bytes"] or sha256(raw).hexdigest()!=canonical["sha256"]):
        raise ValueError("Audio transcript file SHA-256 mismatch")
    return raw.decode("utf-8-sig")


def evidence(entry: dict) -> dict:
    from .verified_catalog import provenance, SUPPORTED_ANCHORS
    verified=provenance(entry)
    source_fields={
        "pdf_verification_status":verified["status"],
        "transcript_content_verified":False,
        "audio_binary_verified":False,
    }
    if verified["status"] in SUPPORTED_ANCHORS:
        source_fields.update({
            "volume":verified["volume"],
            "pdf_page":verified["pdf_page"],
            "source_block_id":verified["source_block_id"],
            "source_sha256":verified["source_sha256"],
            "source_graph":verified["source_graph"],
            "unit_number":entry["section_number"] if entry["section_kind"]=="unit" else None,
        })
    return {
        "subject":entry["id"],"predicate":"audioTranscriptFile",
        "object":Path(entry["relative_path"]).name,
        "raw":{
            "source_type":"git_transcript_txt_not_pdf_verified",
            "source_commit":COMMIT,
            "grade":entry["grade"],
            "section_kind":entry["section_kind"],
            "section_number":entry["section_number"],
            "unit_number":entry["section_number"] if entry["section_kind"]=="unit" else None,
            "track_number":entry["track_number"],
            "relative_path":entry["relative_path"],
            "sha256":entry["sha256"],
            "file_name":Path(entry["relative_path"]).name,
            "audio_file_available":False,
            **source_fields,
        },
    }


def _label(entry: dict) -> str:
    section=("Starter" if entry["section_kind"]=="starter"
             else entry["section_kind"].title()+" "+str(entry["section_number"]))
    return f"Lớp {entry['grade']} — {section} — Track {entry['track_number']}"


@dataclass(frozen=True)
class Answer:
    intent: str
    answer: str
    error: str | None
    sources: tuple[dict,...]
    transcript: str = ""


def answer_request(req: Request) -> Answer:
    if req.grade is None:
        return Answer("AUDIO_TRANSCRIPT_CLARIFY",
                      "Vui lòng chọn hoặc nêu rõ một lớp Global Success (1–12) và bài Unit/Review phù hợp.",
                      None,())
    selected=matching(req)
    if not selected:
        return Answer("AUDIO_TRANSCRIPT_NOT_FOUND",
                      "Không tìm thấy tệp TXT cho lớp, Unit/Review hoặc Track đã yêu cầu "
                      "trong bộ transcript của commit đang sử dụng.", "audio_transcript_not_found",())
    if len(selected)!=1:
        if len(selected)>70:
            sections=sorted(set(
                f"{x['section_kind'].title()} {x['section_number']}"
                for x in selected
            ))
            return Answer("AUDIO_TRANSCRIPT_CLARIFY",
                          f"Đã có {len(selected)} bản TXT của lớp {req.grade}. "
                          "Hãy nêu Unit hoặc Review và số Track để chọn đúng: "
                          +", ".join(sections[:25])+".",None,())
        labels=", ".join(_label(x) for x in selected[:32])
        return Answer("AUDIO_TRANSCRIPT_SELECT_TRACK",
                      f"Tìm thấy {len(selected)} bản TXT phù hợp. "
                      f"Chọn một Track cụ thể: {labels}. "
                      "Dữ liệu hiện chỉ có TXT, chưa có file âm thanh gốc.",None,
                      tuple(selected))
    entry=selected[0]
    try:
        text=verified_transcript(entry)
    except (OSError,ValueError,UnicodeDecodeError):
        return Answer("AUDIO_TRANSCRIPT_INVALID",
                      "Tệp transcript không khớp SHA-256 hoặc không đọc được. "
                      "Không sử dụng nội dung chưa kiểm tra.", "audio_transcript_integrity_error",())
    heading=_label(entry)
    answer=(f"**Bản TXT bài nghe — {heading}**\n\n"
            + text.strip()
            + "\n\n*Nguồn: transcript TXT nhập từ commit "
            + COMMIT[:12]
            + ". Chưa đối chiếu độc lập với âm thanh/PDF gốc; "
            + "chưa có MP3 trong commit này.*")
    return Answer("GET_AUDIO_TRANSCRIPT",answer,None,(entry,),text.strip())


def source_from_evidence(evidence_rows: list[dict]) -> str | None:
    """Revalidate the source for speech; never speak model-generated text."""
    if len(evidence_rows)!=1:
        return None
    raw=evidence_rows[0].get("raw") or {}
    if (raw.get("source_type")!="git_transcript_txt_not_pdf_verified"
            or raw.get("source_commit")!=COMMIT):
        return None
    for entry in catalog():
        if (entry["grade"]==raw.get("grade")
                and entry["section_kind"]==raw.get("section_kind")
                and entry["section_number"]==raw.get("section_number")
                and entry["track_number"]==raw.get("track_number")
                and entry["relative_path"]==raw.get("relative_path")
                and entry["sha256"]==raw.get("sha256")):
            try:
                return verified_transcript(entry).strip()
            except (OSError,ValueError,UnicodeDecodeError):
                return None
    return None

def verify_fuseki_reference(entry: dict, *, timeout: float = 5.0) -> bool:
    """Verify a selected SHA/path reference in the isolated metadata graph.

    KB-only requires this proof. RAG-only never needs Fuseki. Never query
    source text from RDF or accept a matching filename in another book.
    """
    from urllib.parse import quote
    from urllib.request import Request as UrlRequest, urlopen
    row=next((x for x in catalog() if x["id"]==entry.get("id")),None)
    if row is None or row!=entry:
        return False
    subject="urn:alphamini:audio:transcript:"+row["id"]
    uri="urn:alphamini:audio:metadata#"
    sparql=(
        "ASK WHERE { GRAPH <"+GRAPH+"> { <"+subject+"> "
        "<"+uri+"relativePath> "+json.dumps(row["relative_path"],ensure_ascii=False)+" ; "
        "<"+uri+"sourceSHA256> "+json.dumps(row["sha256"])+" ; "
        "<"+uri+"sourceCommit> "+json.dumps(COMMIT)+" ; "
        "<"+uri+"grade> "+str(row["grade"])+" ; "
        "<"+uri+"trackNumber> "+str(row["track_number"])+" . } }"
    )
    target="http://127.0.0.1:3030/AlphaminiEnglishAi/sparql?query="+quote(sparql)
    request=UrlRequest(target,headers={"Accept":"application/sparql-results+json"})
    try:
        with urlopen(request,timeout=timeout) as response:
            payload=json.load(response)
        return payload.get("boolean") is True
    except (OSError,ValueError,TypeError,TimeoutError):
        return False
