"""SQLite persistence layer — Phase 11.

Lý do dùng stdlib sqlite3 thay vì SQLAlchemy:
    - Đã có sẵn trong Python, không cần pip install
    - Schema chỉ ~5 bảng, ORM overhead là quá mức cần thiết
    - FastAPI chạy sync handler trong threadpool → sqlite3 sync OK
    - "Sạch sẽ" đạt được qua: parameterized queries, FK ON, schema_version
      migration tracking, JSON1 cho payload linh hoạt.

File: data/web/app.db (auto-created).
"""
from __future__ import annotations

__version__ = "1.2.0"

import calendar
import json
import sqlite3
import sys
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

# PYTHONPATH guard — must run first so .venv/Lib/site-packages resolves before
# the Hermes-injected paths (cf. src/web/_path.py).
from . import _path  # noqa: F401

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "web" / "app.db"


# --- schema (versioned, applied in order) ---

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "phase11_initial_schema",
        """
        CREATE TABLE schema_version (
            version    INTEGER PRIMARY KEY,
            applied_at TEXT    NOT NULL,
            description TEXT
        );

        CREATE TABLE upload (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            filename    TEXT    NOT NULL,
            sha256      TEXT    NOT NULL UNIQUE,
            size_bytes  INTEGER NOT NULL,
            page_count  INTEGER,
            status      TEXT    NOT NULL DEFAULT 'RECEIVED',
            error       TEXT,
            stored_path TEXT    NOT NULL,
            created_at  TEXT    NOT NULL,
            updated_at  TEXT    NOT NULL
        );
        CREATE INDEX idx_upload_status  ON upload(status);
        CREATE INDEX idx_upload_created ON upload(created_at DESC);

        CREATE TABLE ingest_job (
            id              TEXT    PRIMARY KEY,
            upload_id       INTEGER NOT NULL REFERENCES upload(id) ON DELETE CASCADE,
            status          TEXT    NOT NULL,
            started_at      TEXT,
            finished_at     TEXT,
            duration_ms     INTEGER,
            error           TEXT,
            progress_events TEXT    NOT NULL DEFAULT '[]',
            created_at      TEXT    NOT NULL,
            updated_at      TEXT    NOT NULL
        );
        CREATE INDEX idx_job_upload ON ingest_job(upload_id);
        CREATE INDEX idx_job_status ON ingest_job(status);

        CREATE TABLE chat_session (
            id         TEXT PRIMARY KEY,
            title      TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE chat_message (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT    NOT NULL REFERENCES chat_session(id) ON DELETE CASCADE,
            role       TEXT    NOT NULL,
            content    TEXT    NOT NULL,
            meta       TEXT,
            created_at TEXT    NOT NULL
        );
        CREATE INDEX idx_msg_session ON chat_message(session_id, created_at);

        CREATE TABLE mapping_query (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            kind         TEXT    NOT NULL,
            identifier   TEXT    NOT NULL,
            result_count INTEGER NOT NULL,
            payload      TEXT,
            created_at   TEXT    NOT NULL
        );
        CREATE INDEX idx_mapping_kind ON mapping_query(kind, identifier);
        """,
    ),
    (
        2,
        "phase11_dedup_identity_columns",
        """
        -- Phase 11.6: dedup identity = (sha, page_selection, pipeline).
        -- pages_from / pages_to chỉ là field UI tiện dụng.
        -- page_selection lưu JSON list '[1,2,3]' hoặc literal 'ALL'.
        -- page_selection_fingerprint + pipeline_fingerprint để query dedup
        -- không cần parse JSON mỗi lần.
        --
        -- Backward-compat: ALTER TABLE ADD COLUMN nullable. Các row cũ có
        -- pipeline_fingerprint = NULL và page_selection = NULL — coi như
        -- 'legacy' để không vô tình khớp với request mới.
        ALTER TABLE ingest_job ADD COLUMN source_sha256              TEXT;
        ALTER TABLE ingest_job ADD COLUMN pages_from                 INTEGER;
        ALTER TABLE ingest_job ADD COLUMN pages_to                   INTEGER;
        ALTER TABLE ingest_job ADD COLUMN page_selection             TEXT;
        ALTER TABLE ingest_job ADD COLUMN page_selection_fingerprint TEXT;
        ALTER TABLE ingest_job ADD COLUMN pipeline_fingerprint       TEXT;

        CREATE INDEX idx_job_identity
            ON ingest_job(source_sha256, page_selection_fingerprint, pipeline_fingerprint);
        CREATE INDEX idx_job_upload_created
            ON ingest_job(upload_id, created_at DESC);
        """,
    ),
    (
        3,
        "phase11_kb_graph_uri_column",
        """
        -- Phase 11.7: lưu Fuseki named graph URI mỗi job upload lên sau khi
        -- run_pipeline. Cho phép UI/audit biết triples của file này nằm ở
        -- graph nào, đồng thời hỗ trợ dedup chính xác khi re-upload cùng file.
        ALTER TABLE ingest_job ADD COLUMN fuseki_graph_uri TEXT;

        CREATE INDEX idx_job_graph_uri
            ON ingest_job(fuseki_graph_uri) WHERE fuseki_graph_uri IS NOT NULL;
        """,
    ),
    (
        4,
        "phase12_ocr_backend_in_dedup_identity",
        """
        -- OCR engine is part of the dedup identity: text extracted by
        -- PaddleOCR must never be served from a job that ran RapidOCR
        -- (different engine -> different words, scores and boxes).
        -- NULL = legacy job, treated as "unknown engine" and never reused.
        ALTER TABLE ingest_job ADD COLUMN ocr_backend TEXT;

        CREATE INDEX idx_job_identity_ocr
            ON ingest_job(source_sha256, page_selection_fingerprint,
                          pipeline_fingerprint, ocr_backend);
        """,
    ),
    (
        5,
        "phase13_canonical_folder_in_db",
        """
        -- Phase 13: remember where the canonical.json for this job lives
        -- so audit / UI can navigate from job id to the on-disk folder
        -- without re-deriving it from source_sha256. Backward-compat:
        -- NULL = legacy job (caller never recorded it).
        ALTER TABLE ingest_job ADD COLUMN canonical_folder  TEXT;
        ALTER TABLE ingest_job ADD COLUMN canonical_dir_abs TEXT;

        CREATE INDEX idx_job_canonical_folder
            ON ingest_job(canonical_folder) WHERE canonical_folder IS NOT NULL;
        """,
    ),
    (
        6,
        "kb_sync_state_in_db",
        """
        -- KB sync bookkeeping: which Dataset content, which KB build and
        -- which named graph were published, plus the outcome of the
        -- validation.  NULL = legacy job (the KB was never synced through
        -- the stage pipeline).
        ALTER TABLE ingest_job ADD COLUMN kb_dataset_id         TEXT;
        ALTER TABLE ingest_job ADD COLUMN kb_dataset_fingerprint TEXT;
        ALTER TABLE ingest_job ADD COLUMN kb_version            TEXT;
        ALTER TABLE ingest_job ADD COLUMN kb_triple_count       INTEGER;
        ALTER TABLE ingest_job ADD COLUMN kb_shacl_conforms     INTEGER;
        ALTER TABLE ingest_job ADD COLUMN kb_last_sync_at       TEXT;

        CREATE INDEX idx_job_kb_dataset
            ON ingest_job(kb_dataset_id) WHERE kb_dataset_id IS NOT NULL;
        """,
    ),
    (
        7,
        "dataset_identity_in_db",
        """
        -- The Dataset identity of a job.  It is derived from the SHA-256
        -- of the source file ONLY (see src/ingestion/dataset_identity.py),
        -- so the page range never changes it.
        --
        -- ``kb_dataset_id`` is only written when the KB stage succeeded,
        -- so a job that FAILED before the publish (e.g. at the SHACL
        -- gate) has no link to the Dataset it was working on.  This
        -- column records the resolved Dataset as soon as it is known.
        ALTER TABLE ingest_job ADD COLUMN dataset_id TEXT;

        CREATE INDEX idx_job_dataset_id
            ON ingest_job(dataset_id) WHERE dataset_id IS NOT NULL;
        """,
    ),
    (
        8,
        "durable_chat_session_scope",
        """
        CREATE TABLE IF NOT EXISTS chat_session_state (
            session_id TEXT PRIMARY KEY REFERENCES chat_session(id) ON DELETE CASCADE,
            dataset TEXT NOT NULL DEFAULT 'AlphaminiEnglishAi',
            graph TEXT NOT NULL DEFAULT '',
            library_source TEXT NOT NULL DEFAULT '',
            grade_scope INTEGER,
            unit_scope INTEGER,
            surface TEXT NOT NULL DEFAULT 'legacy'
                CHECK(surface IN ('web','robot','legacy','test'))
        );
        CREATE INDEX IF NOT EXISTS idx_chat_state_scope
            ON chat_session_state(dataset, graph, library_source, surface);
        CREATE INDEX IF NOT EXISTS idx_chat_session_updated
            ON chat_session(updated_at DESC, id);
        CREATE INDEX IF NOT EXISTS idx_chat_message_session_id
            ON chat_message(session_id, id);
        -- Read existing conversations' recorded context. Do not delete or
        -- rewrite any message. Old robot/test sessions remain separate.
        WITH last_scope AS (
            SELECT s.id, CASE WHEN json_valid(m.meta) THEN m.meta ELSE '{}' END AS meta
            FROM chat_session s
            LEFT JOIN chat_message m ON m.id=(
                SELECT MAX(z.id) FROM chat_message z
                WHERE z.session_id=s.id AND z.role='assistant'
            )
        )
        INSERT OR IGNORE INTO chat_session_state(
            session_id,dataset,graph,library_source,grade_scope,unit_scope,surface)
        SELECT id,
            CASE WHEN json_extract(meta,'$.dataset') LIKE 'library:%'
                THEN 'AlphaminiEnglishAi'
                ELSE COALESCE(NULLIF(json_extract(meta,'$.dataset'),''),'AlphaminiEnglishAi') END,
            CASE WHEN json_extract(meta,'$.dataset') LIKE 'library:%' THEN ''
                ELSE COALESCE(json_extract(meta,'$.graph'),'') END,
            CASE WHEN json_extract(meta,'$.dataset') LIKE 'library:%'
                THEN substr(json_extract(meta,'$.dataset'),9) ELSE '' END,
            CASE WHEN json_type(meta,'$.grade_scope')='integer' AND
                json_extract(meta,'$.grade_scope') BETWEEN 1 AND 12
                THEN json_extract(meta,'$.grade_scope') ELSE NULL END,
            CASE WHEN json_type(meta,'$.unit_scope')='integer' AND
                json_extract(meta,'$.unit_scope') BETWEEN 1 AND 30
                THEN json_extract(meta,'$.unit_scope') ELSE NULL END,
            CASE WHEN id LIKE 'alp-recovery-regression-%' OR substr(id,1,5) IN ('test-','test_') THEN 'test'
                WHEN EXISTS(SELECT 1 FROM chat_message z WHERE z.session_id=last_scope.id
                    AND json_valid(z.meta) AND json_extract(z.meta,'$.robot_speech_status') IS NOT NULL)
                THEN 'robot' ELSE 'legacy' END
        FROM last_scope;
        UPDATE chat_session SET title=(
            SELECT substr(trim(replace(replace(z.content,char(13),' '),char(10),' ')),1,100)
            FROM chat_message z WHERE z.session_id=chat_session.id AND z.role='user'
            ORDER BY z.id LIMIT 1
        ) WHERE title IS NULL OR title='';
        """,
    ),
]


#: The schema version this build produces.  It is the highest migration
#: number; the tests use it instead of hard-coding the number, so a new
#: migration does not break them.
LATEST_SCHEMA_VERSION = max(version for version, _desc, _ddl in MIGRATIONS)


def _now_iso() -> str:
    """ISO-8601 UTC, second precision — comparable in SQL string compare."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- connection helper ---

@contextmanager
def connect(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a sqlite3 connection with FK + Row factory enabled.

    Usage:
        with connect() as con:
            con.execute(...)

    Commits on clean exit, rolls back on exception. Connection is closed
    in all cases.
    """
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db(db_path: Path | str | None = None) -> int:
    """Apply all pending migrations. Returns the current schema version.

    Idempotent — safe to call on every boot.
    """
    applied: set[int] = set()
    with connect(db_path) as con:
        # If schema_version table does not exist yet, current_version = 0
        try:
            rows = con.execute("SELECT version FROM schema_version").fetchall()
            applied = {r["version"] for r in rows}
        except sqlite3.OperationalError:
            applied = set()

        for version, description, ddl in MIGRATIONS:
            if version in applied:
                continue
            con.executescript(ddl)
            con.execute(
                "INSERT INTO schema_version (version, applied_at, description) VALUES (?, ?, ?)",
                (version, _now_iso(), description),
            )
            applied.add(version)

        cur = con.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_version").fetchone()
        return int(cur["v"])


# --- dataclass models (lightweight; rows map directly) ---

@dataclass(slots=True)
class Upload:
    id: int
    filename: str
    sha256: str
    size_bytes: int
    page_count: int | None
    status: str
    error: str | None
    stored_path: str
    created_at: str
    updated_at: str


@dataclass(slots=True)
class IngestJob:
    id: str
    upload_id: int
    status: str
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    error: str | None
    progress_events: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    # Phase 11.6: dedup identity columns
    source_sha256: str | None = None
    pages_from: int | None = None
    pages_to: int | None = None
    page_selection: str | None = None
    page_selection_fingerprint: str | None = None
    pipeline_fingerprint: str | None = None
    # Phase 11.7: Fuseki named graph URI chứa triples của job này
    fuseki_graph_uri: str | None = None
    # KB sync bookkeeping (schema v6): what was published and how it was
    # verified.  ``None`` = the job never went through the KB stage.
    kb_dataset_id: str | None = None
    kb_dataset_fingerprint: str | None = None
    kb_version: str | None = None
    kb_triple_count: int | None = None
    kb_shacl_conforms: bool | None = None
    kb_last_sync_at: str | None = None
    # The resolved Dataset identity (schema v7).  It is derived from the
    # source SHA-256 only, so it is the same for every job of the same
    # PDF — whatever page range was requested.
    dataset_id: str | None = None

    def event(self, **kw: Any) -> None:
        """Append a progress event with auto-stamped timestamp."""
        ev = {"ts": _now_iso(), **kw}
        self.progress_events.append(ev)


def _row_to_upload(row: sqlite3.Row) -> Upload:
    return Upload(
        id=row["id"],
        filename=row["filename"],
        sha256=row["sha256"],
        size_bytes=row["size_bytes"],
        page_count=row["page_count"],
        status=row["status"],
        error=row["error"],
        stored_path=row["stored_path"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_job(row: sqlite3.Row) -> IngestJob:
    return IngestJob(
        id=row["id"],
        upload_id=row["upload_id"],
        status=row["status"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        duration_ms=row["duration_ms"],
        error=row["error"],
        progress_events=json.loads(row["progress_events"] or "[]"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        source_sha256=row["source_sha256"],
        pages_from=row["pages_from"],
        pages_to=row["pages_to"],
        page_selection=row["page_selection"],
        page_selection_fingerprint=row["page_selection_fingerprint"],
        pipeline_fingerprint=row["pipeline_fingerprint"],
        fuseki_graph_uri=row["fuseki_graph_uri"] if "fuseki_graph_uri" in row.keys() else None,
        kb_dataset_id=row["kb_dataset_id"] if "kb_dataset_id" in row.keys() else None,
        kb_dataset_fingerprint=(
            row["kb_dataset_fingerprint"]
            if "kb_dataset_fingerprint" in row.keys() else None
        ),
        kb_version=row["kb_version"] if "kb_version" in row.keys() else None,
        kb_triple_count=(
            row["kb_triple_count"] if "kb_triple_count" in row.keys() else None
        ),
        kb_shacl_conforms=(
            bool(row["kb_shacl_conforms"])
            if "kb_shacl_conforms" in row.keys()
            and row["kb_shacl_conforms"] is not None
            else None
        ),
        kb_last_sync_at=(
            row["kb_last_sync_at"] if "kb_last_sync_at" in row.keys() else None
        ),
        dataset_id=row["dataset_id"] if "dataset_id" in row.keys() else None,
    )


# --- upload CRUD ---

def insert_upload(
    *,
    filename: str,
    sha256: str,
    size_bytes: int,
    stored_path: str,
    page_count: int | None = None,
    status: str = "RECEIVED",
    db_path: Path | str | None = None,
) -> int:
    """Insert a new upload row. Returns the new id.

    If sha256 already exists, returns the existing id (deduplication).
    """
    now = _now_iso()
    with connect(db_path) as con:
        existing = con.execute(
            "SELECT id FROM upload WHERE sha256 = ?", (sha256,)
        ).fetchone()
        if existing:
            return int(existing["id"])
        cur = con.execute(
            """
            INSERT INTO upload
                (filename, sha256, size_bytes, page_count, status, stored_path,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (filename, sha256, size_bytes, page_count, status, stored_path, now, now),
        )
        return int(cur.lastrowid)


def update_upload_status(
    upload_id: int,
    *,
    status: str | None = None,
    error: str | None = None,
    page_count: int | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Update status / error / page_count on an existing upload row.

    ``error`` is the *last* error of the upload.  A run that ends in
    ``SUCCESS`` therefore clears it: otherwise the row claims success
    while still showing the error of an earlier failed attempt, which
    makes the row self-contradictory for the operator and for the UI.
    """
    sets: list[str] = ["updated_at = ?"]
    vals: list[Any] = [_now_iso()]
    if status is not None:
        sets.append("status = ?")
        vals.append(status)
    if error is not None:
        sets.append("error = ?")
        vals.append(error)
    elif status == "SUCCESS":
        sets.append("error = NULL")
    if page_count is not None:
        sets.append("page_count = ?")
        vals.append(page_count)
    vals.append(upload_id)
    with connect(db_path) as con:
        con.execute(f"UPDATE upload SET {', '.join(sets)} WHERE id = ?", vals)


def get_upload(
    upload_id: int, db_path: Path | str | None = None
) -> Upload | None:
    """Read one upload row.

    ``db_path`` mirrors the rest of this module: without it the default
    database is read, so a test (or a second instance) would read the
    wrong rows.  This is the same defect that once affected
    :func:`get_job`.
    """
    with connect(db_path) as con:
        row = con.execute("SELECT * FROM upload WHERE id = ?", (upload_id,)).fetchone()
        return _row_to_upload(row) if row else None


def list_uploads(limit: int = 50, status: str | None = None) -> list[Upload]:
    with connect() as con:
        if status:
            rows = con.execute(
                "SELECT * FROM upload WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM upload ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row_to_upload(r) for r in rows]


# --- ingest_job CRUD ---

def insert_job(
    upload_id: int,
    *,
    source_sha256: str | None = None,
    pages_from: int | None = None,
    pages_to: int | None = None,
    page_selection: str | None = None,
    page_selection_fingerprint: str | None = None,
    pipeline_fingerprint: str | None = None,
    ocr_backend: str | None = None,
    dataset_id: str | None = None,
    db_path: Path | str | None = None,
) -> str:
    """Create a new job for an upload. Returns the new job id (uuid hex).

    Phase 11.6: dedup identity columns. Defaults are NULL để backward-compat
    với code cũ (test cũ không cần truyền).

    ``dataset_id`` is the resolved Dataset identity of the source file
    (schema v7).  It is derived from the SHA-256 only, so it does not
    depend on the requested page range.
    """
    job_id = uuid.uuid4().hex
    now = _now_iso()
    with connect(db_path) as con:
        con.execute(
            """
            INSERT INTO ingest_job
                (id, upload_id, status, progress_events,
                 source_sha256, pages_from, pages_to,
                 page_selection, page_selection_fingerprint, pipeline_fingerprint,
                 ocr_backend, dataset_id, created_at, updated_at)
            VALUES (?, ?, 'QUEUED', '[]',
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?)
            """,
            (job_id, upload_id,
             source_sha256, pages_from, pages_to,
             page_selection, page_selection_fingerprint, pipeline_fingerprint,
             ocr_backend, dataset_id, now, now),
        )
    return job_id


def find_succeeded_job(
    *,
    source_sha256: str,
    page_selection_fingerprint: str,
    pipeline_fingerprint: str,
    ocr_backend: str | None = None,
    db_path: Path | str | None = None,
) -> IngestJob | None:
    """Tìm job gần nhất SUCCESS/NEEDS_REVIEW cho cùng dedup identity.

    Identity = (source_sha256, page_selection_fingerprint,
    pipeline_fingerprint, ocr_backend). Trả về None nếu không có →
    caller phải insert_job mới.

    Chỉ match các job KHÔNG có fingerprint NULL (NULL ≠ NULL trong SQL).
    Job legacy (không fingerprint) không bao giờ cache-hit cho request mới.

    ``ocr_backend=None`` được chuẩn hoá thành chuỗi rỗng ở caller level, nên
    một job RapidOCR không thể bị tái dùng cho request PaddleOCR và ngược lại.
    """
    with connect(db_path) as con:
        row = con.execute(
            """
            SELECT * FROM ingest_job
            WHERE source_sha256 = ?
              AND page_selection_fingerprint = ?
              AND pipeline_fingerprint = ?
              AND IFNULL(ocr_backend, '') = ?
              AND status IN ('SUCCESS', 'NEEDS_REVIEW', 'CACHE_HIT')
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (
                source_sha256,
                page_selection_fingerprint,
                pipeline_fingerprint,
                ocr_backend or "",
            ),
        ).fetchone()
        return _row_to_job(row) if row else None


def update_job(
    job_id: str,
    *,
    status: str | None = None,
    started: bool = False,
    finished: bool = False,
    error: str | None = None,
    duration_ms: int | None = None,
    progress_events: list[dict[str, Any]] | None = None,
    fuseki_graph_uri: str | None = None,
    clear_fuseki_graph_uri: bool = False,
    canonical_folder: str | None = None,
    canonical_dir_abs: str | None = None,
    kb_dataset_id: str | None = None,
    kb_dataset_fingerprint: str | None = None,
    kb_version: str | None = None,
    kb_triple_count: int | None = None,
    kb_shacl_conforms: bool | None = None,
    kb_last_sync_at: str | None = None,
    dataset_id: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    sets: list[str] = ["updated_at = ?"]
    vals: list[Any] = [_now_iso()]
    if status is not None:
        sets.append("status = ?")
        vals.append(status)
    if started:
        sets.append("started_at = ?")
        vals.append(_now_iso())
    if finished:
        sets.append("finished_at = ?")
        vals.append(_now_iso())
    if error is not None:
        sets.append("error = ?")
        vals.append(error)
    if duration_ms is not None:
        sets.append("duration_ms = ?")
        vals.append(duration_ms)
    if progress_events is not None:
        sets.append("progress_events = ?")
        vals.append(json.dumps(progress_events, ensure_ascii=False))
    if fuseki_graph_uri is not None:
        sets.append("fuseki_graph_uri = ?")
        vals.append(fuseki_graph_uri)
    if clear_fuseki_graph_uri:
        sets.append("fuseki_graph_uri = NULL")
    if canonical_folder is not None:
        sets.append("canonical_folder = ?")
        vals.append(canonical_folder)
    if canonical_dir_abs is not None:
        sets.append("canonical_dir_abs = ?")
        vals.append(canonical_dir_abs)
    if kb_dataset_id is not None:
        sets.append("kb_dataset_id = ?")
        vals.append(kb_dataset_id)
    if kb_dataset_fingerprint is not None:
        sets.append("kb_dataset_fingerprint = ?")
        vals.append(kb_dataset_fingerprint)
    if kb_version is not None:
        sets.append("kb_version = ?")
        vals.append(kb_version)
    if kb_triple_count is not None:
        sets.append("kb_triple_count = ?")
        vals.append(kb_triple_count)
    if kb_shacl_conforms is not None:
        sets.append("kb_shacl_conforms = ?")
        vals.append(1 if kb_shacl_conforms else 0)
    if kb_last_sync_at is not None:
        sets.append("kb_last_sync_at = ?")
        vals.append(kb_last_sync_at)
    if dataset_id is not None:
        sets.append("dataset_id = ?")
        vals.append(dataset_id)
    vals.append(job_id)
    with connect(db_path) as con:
        con.execute(f"UPDATE ingest_job SET {', '.join(sets)} WHERE id = ?", vals)


def append_job_event(job_id: str, event: dict[str, Any]) -> list[dict[str, Any]]:
    """Append a progress event to a job. Returns the updated events list."""
    event = {"ts": _now_iso(), **event}
    with connect() as con:
        row = con.execute(
            "SELECT progress_events FROM ingest_job WHERE id = ?", (job_id,)
        ).fetchone()
        if not row:
            return []
        events: list[dict[str, Any]] = json.loads(row["progress_events"] or "[]")
        events.append(event)
        con.execute(
            "UPDATE ingest_job SET progress_events = ?, updated_at = ? WHERE id = ?",
            (json.dumps(events, ensure_ascii=False), _now_iso(), job_id),
        )
        return events


def get_job(job_id: str, db_path: Path | str | None = None) -> IngestJob | None:
    with connect(db_path) as con:
        row = con.execute("SELECT * FROM ingest_job WHERE id = ?", (job_id,)).fetchone()
        return _row_to_job(row) if row else None


#: A job that has not reported progress for this long is considered
#: *orphaned*: the process that owned it died (the web server was
#: restarted, the machine was rebooted, the thread was killed) and the
#: row was never finalised.  The observed progress cadence of a real
#: OCR run is one event per page, roughly 60 s apart, so 30 minutes of
#: silence is far beyond any legitimate gap.
ORPHAN_JOB_TIMEOUT_SECONDS = 30 * 60

#: Statuses that mean "this job is over" — an orphaned row is only
#: reaped while it still claims to be in flight.
_IN_FLIGHT_STATUSES = ("QUEUED", "RUNNING", "KB_PROCESSING")


def reap_orphaned_jobs(
    *,
    timeout_seconds: int = ORPHAN_JOB_TIMEOUT_SECONDS,
    db_path: Path | str | None = None,
    now: str | None = None,
) -> list[str]:
    """Mark jobs whose worker died as FAILED. Returns the reaped job ids.

    A job runs in a daemon thread of the web process.  When that process
    dies the thread dies with it, and the row keeps whatever status it
    had — ``RUNNING`` — forever.  The UI then polls a job that will
    never finish, and a retry of the same upload looks like it is still
    in progress.

    A job is orphaned when it claims to be in flight but has not
    reported anything for ``timeout_seconds``.  Reaping it is safe: the
    thread that owned it is already gone, so nothing can still write to
    the row.

    ``finished_at`` is deliberately NOT part of the filter.  A row whose
    status still says "in flight" but which already carries a
    ``finished_at`` is *contradictory*: it can only have happened when
    the process died between two updates.  Such a row would otherwise
    survive every reaping pass and stay ``KB_PROCESSING`` forever.
    """
    cutoff = now or _now_iso()
    # Compare in SQLite: both timestamps are "YYYY-MM-DDTHH:MM:SSZ", so
    # a plain string comparison is a chronological one.
    stale_before = _shift_iso(cutoff, -timeout_seconds)
    reaped: list[str] = []
    with connect(db_path) as con:
        rows = con.execute(
            """
            SELECT id FROM ingest_job
            WHERE status IN (?, ?, ?)
              AND updated_at < ?
            """,
            (*_IN_FLIGHT_STATUSES, stale_before),
        ).fetchall()
        for row in rows:
            job_id = row["id"]
            con.execute(
                """
                UPDATE ingest_job
                SET status = 'FAILED',
                    error = ?,
                    finished_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    "orphaned: the worker process died before the job "
                    "finished (no progress for "
                    f"{timeout_seconds}s) — reaped automatically",
                    cutoff,
                    cutoff,
                    job_id,
                ),
            )
            reaped.append(job_id)
    return reaped


def _shift_iso(timestamp: str, seconds: int) -> str:
    """Return ``timestamp`` shifted by ``seconds`` (may be negative).

    The timestamp is UTC (``...Z``); ``calendar.timegm`` is the
    timezone-free inverse of ``time.gmtime``, so the shift does not
    depend on the machine's local timezone.
    """
    try:
        parsed = time.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return timestamp
    shifted = calendar.timegm(parsed) + seconds
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(shifted))


def list_jobs(limit: int = 50, upload_id: int | None = None) -> list[IngestJob]:
    with connect() as con:
        if upload_id:
            rows = con.execute(
                "SELECT * FROM ingest_job WHERE upload_id = ? ORDER BY created_at DESC LIMIT ?",
                (upload_id, limit),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM ingest_job ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row_to_job(r) for r in rows]


def list_upload_graph_uris() -> list[str]:
    """Lay distinct fuseki_graph_uri cua cac job da upload thanh cong.

    Dung cho multi-graph QA (Phase 12): QAService union cac graph upload
    voi TongHop graph de hoi dap tren ca du lieu upload + TongHop.
    """
    with connect() as con:
        rows = con.execute(
            "SELECT DISTINCT fuseki_graph_uri FROM ingest_job "
            "WHERE fuseki_graph_uri IS NOT NULL "
            "AND status = 'SUCCESS'"
        ).fetchall()
    return [r[0] for r in rows if r[0]]


# --- chat session/message CRUD (minimal — Phase 11.6 fills out chat) ---

def _chat_title(question: str) -> str:
    return " ".join(str(question).split())[:100] or "Chat mới"


def _session_scope(dataset=None, graph=None, library_source=None,
                   grade_scope=None, unit_scope=None):
    dataset = str(dataset or "AlphaminiEnglishAi")
    if dataset.startswith("library:"):
        library_source = dataset[8:]
        dataset = "AlphaminiEnglishAi"
    library_source = str(library_source or "")
    graph = "" if library_source else str(graph or "")
    grade = grade_scope if type(grade_scope) is int and 1 <= grade_scope <= 12 else None
    unit = unit_scope if type(unit_scope) is int and 1 <= unit_scope <= 30 and grade else None
    if library_source:
        grade, unit = None, None
    return dataset, graph, library_source, grade, unit


def _upsert_chat_scope(con, session_id, *, dataset=None, graph=None,
                       library_source=None, grade_scope=None, unit_scope=None,
                       surface="legacy"):
    if surface not in {"web", "robot", "legacy", "test"}:
        raise ValueError("Unknown chat surface")
    if session_id.startswith(("alp-recovery-regression-","test-","test_")):
        surface = "test"
    values = _session_scope(dataset, graph, library_source, grade_scope, unit_scope)
    con.execute(
        """INSERT INTO chat_session_state
        (session_id,dataset,graph,library_source,grade_scope,unit_scope,surface)
        VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(session_id) DO UPDATE SET dataset=excluded.dataset,
          graph=excluded.graph,library_source=excluded.library_source,
          grade_scope=excluded.grade_scope,unit_scope=excluded.unit_scope,
          surface=CASE WHEN chat_session_state.surface='test' THEN 'test'
            WHEN excluded.surface='legacy' THEN chat_session_state.surface
            ELSE excluded.surface END""",
        (session_id, *values, surface)
    )


def remember_chat_session(session_id: str, **scope) -> str:
    """Durable local conversation identity; never deletes previous sessions."""
    now = _now_iso()
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "INSERT OR IGNORE INTO chat_session (id,created_at,updated_at) VALUES (?,?,?)",
            (session_id, now, now))
        _upsert_chat_scope(con, session_id, **scope)
    return session_id


def _scope_from_assistant_meta(con, session_id, meta):
    if not isinstance(meta, dict) or not meta.get("dataset"):
        return
    _upsert_chat_scope(
        con, session_id, dataset=meta.get("dataset"), graph=meta.get("graph"),
        grade_scope=meta.get("grade_scope"), unit_scope=meta.get("unit_scope"),
        surface="robot" if meta.get("robot_speech_status") is not None else "legacy")


def list_saved_chat_sessions(*, dataset=None, graph=None, library_source=None,
                             limit=100, surface="web"):
    """List local, nonempty conversations in the exact requested source.
    Legacy records are shown with Web because old clients predate the surface
    marker; positively identified Robot/test records never appear here.
    """
    source_dataset, source_graph, library, _, _ = _session_scope(
        dataset, graph, library_source)
    limit = max(1, min(int(limit), 200))
    with connect() as con:
        rows = con.execute(
            """SELECT s.id,s.title,s.created_at,s.updated_at,
              st.dataset,st.graph,st.library_source,st.grade_scope,st.unit_scope,
              st.surface,(SELECT count(*) FROM chat_message m WHERE m.session_id=s.id) AS message_count
            FROM chat_session s JOIN chat_session_state st ON st.session_id=s.id
            WHERE st.dataset=? AND st.graph=? AND st.library_source=?
              AND (st.surface=? OR (?='web' AND st.surface='legacy'))
              AND EXISTS(SELECT 1 FROM chat_message m WHERE m.session_id=s.id)
            ORDER BY s.updated_at DESC,s.id DESC LIMIT ?""",
            (source_dataset, source_graph, library, surface, surface, limit)
        ).fetchall()
    return [{"session_id":r["id"],"title":r["title"] or "Cuộc trò chuyện",
             "created_at":r["created_at"],"updated_at":r["updated_at"],
             "dataset":r["dataset"],"graph":r["graph"] or None,
             "library_source":r["library_source"] or None,
             "grade_scope":r["grade_scope"],"unit_scope":r["unit_scope"],
             "surface":r["surface"],"message_count":r["message_count"]} for r in rows]


def ensure_chat_session(session_id: str) -> str:
    """Create session if missing. Returns the id."""
    now = _now_iso()
    with connect() as con:
        con.execute(
            "INSERT OR IGNORE INTO chat_session (id, created_at, updated_at) VALUES (?, ?, ?)",
            (session_id, now, now),
        )
    return session_id



def reset_chat_session(old_session_id: str, new_session_id: str) -> str:
    """Atomically delete only the current chat and start a fresh context.

    Deleting chat_session cascades all chat_message content *and* its persisted
    metadata/semantic context. No knowledge base, upload or other session is
    touched. The browser must switch to new_session_id only after success.
    """
    if old_session_id == new_session_id:
        raise ValueError("New chat must use a fresh session ID")
    now = _now_iso()
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if old_session_id:
            con.execute("DELETE FROM chat_session WHERE id = ?", (old_session_id,))
        con.execute(
            "INSERT INTO chat_session (id, created_at, updated_at) VALUES (?, ?, ?)",
            (new_session_id, now, now),
        )
    return new_session_id


def delete_chat_session(session_id: str) -> bool:
    """Delete a single chat session and cascade its messages/context."""
    with connect() as con:
        cur = con.execute("DELETE FROM chat_session WHERE id = ?", (session_id,))
        return cur.rowcount > 0


def delete_chat_sessions(session_ids: list[str], new_session_id: str | None = None) -> int:
    """Atomically delete the specified chat sessions; optionally create a fresh active session."""
    unique_ids = list(dict.fromkeys(s for s in session_ids if s))
    now = _now_iso()
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        deleted = 0
        for sid in unique_ids:
            cur = con.execute("DELETE FROM chat_session WHERE id = ?", (sid,))
            deleted += max(0, cur.rowcount)
        if new_session_id:
            con.execute(
                "INSERT INTO chat_session (id, created_at, updated_at) VALUES (?, ?, ?)",
                (new_session_id, now, now),
            )
    return deleted


def append_chat_message(
    session_id: str, *, role: str, content: str, meta: dict[str, Any] | None = None
) -> int:
    ensure_chat_session(session_id)
    now = _now_iso()
    with connect() as con:
        cur = con.execute(
            """
            INSERT INTO chat_message (session_id, role, content, meta, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, role, content,
             json.dumps(meta, ensure_ascii=False) if meta else None, now),
        )
        if role == "user":
            con.execute("UPDATE chat_session SET updated_at=?,title=COALESCE(NULLIF(title,''),?) WHERE id=?",
                        (now,_chat_title(content),session_id))
        else:
            con.execute("UPDATE chat_session SET updated_at=? WHERE id=?", (now, session_id))
            _scope_from_assistant_meta(con, session_id, meta)
        return int(cur.lastrowid)


def append_chat_turn(session_id: str, question: str, answer: str, meta: dict[str, Any]) -> int:
    """Record a completed clarification as a pair so a polling UI sees both or neither."""
    now = _now_iso()
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "INSERT OR IGNORE INTO chat_session (id, created_at, updated_at) VALUES (?, ?, ?)",
            (session_id, now, now),
        )
        insert = "INSERT INTO chat_message (session_id, role, content, meta, created_at) VALUES (?, ?, ?, ?, ?)"
        con.execute(insert, (session_id, "user", question, None, now))
        cur = con.execute(insert, (session_id, "assistant", answer, json.dumps(meta, ensure_ascii=False), now))
        con.execute("UPDATE chat_session SET updated_at=?,title=COALESCE(NULLIF(title,''),?) WHERE id=?",
                    (now,_chat_title(question),session_id))
        _scope_from_assistant_meta(con, session_id, meta)
        return int(cur.lastrowid)


def set_robot_speech_status(session_id: str, message_id: int, status: str) -> None:
    """Update only this assistant message, preserving its evidence and turn order."""
    with connect() as con:
        con.execute(
            """
            UPDATE chat_message
            SET meta = json_set(COALESCE(meta, '{}'), '$.robot_speech_status', ?)
            WHERE session_id = ? AND id = ? AND role = 'assistant'
            """,
            (status, session_id, message_id),
        )
        con.execute("UPDATE chat_session_state SET surface='robot' WHERE session_id=? AND surface='legacy'", (session_id,))


def list_chat_messages(session_id: str, limit: int = 200) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            """
            SELECT id, role, content, meta, created_at
            FROM chat_message
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "id": r["id"],
                "role": r["role"],
                "content": r["content"],
                "meta": json.loads(r["meta"]) if r["meta"] else None,
                "created_at": r["created_at"],
            })
        return out


def list_personal_recall_messages(session_id: str) -> list[dict[str, Any]]:
    """Bounded 256 complete pairs for explicit personal fact recall only.

    This is not the model's prompt window. Callers must apply the same
    session, grade, Unit and source-mode boundary before extracting facts.
    """
    with connect() as con:
        rows = con.execute(
            "SELECT id, role, content, meta, created_at FROM chat_message "
            "WHERE session_id = ? ORDER BY id DESC LIMIT 512",
            (session_id,),
        ).fetchall()
    return [{"id": row["id"], "role": row["role"], "content": row["content"],
             "meta": json.loads(row["meta"]) if row["meta"] else None,
             "created_at": row["created_at"]} for row in reversed(rows)]


def list_recent_chat_messages(
    session_id: str, limit: int = 96,
) -> list[dict[str, Any]]:
    """Read the latest complete turns for durable chat context reconstruction.

    ORDER BY id DESC makes this efficient even for sessions with hundreds
    of messages. Reverse the bounded result to chronological order.
    """
    limit = max(1, min(int(limit), 128))
    with connect() as con:
        rows = con.execute(
            """
            SELECT id, role, content, meta, created_at
            FROM chat_message
            WHERE session_id = ?
            ORDER BY id DESC LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "role": row["role"],
            "content": row["content"],
            "meta": json.loads(row["meta"]) if row["meta"] else None,
            "created_at": row["created_at"],
        }
        for row in reversed(rows)
    ]


# --- mapping_query audit log ---

def log_mapping_query(
    *, kind: str, identifier: str, result_count: int, payload: Any = None
) -> int:
    now = _now_iso()
    payload_json = json.dumps(payload, ensure_ascii=False) if payload is not None else None
    with connect() as con:
        cur = con.execute(
            """
            INSERT INTO mapping_query (kind, identifier, result_count, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (kind, identifier, result_count, payload_json, now),
        )
        return int(cur.lastrowid)


# --- module-level convenience ---

def db_status(db_path: Path | str | None = None) -> dict[str, Any]:
    """Quick health snapshot — used by /api/status route."""
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    info: dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "schema_version": 0,
        "tables": {},
    }
    if not path.exists():
        return info
    with connect(path) as con:
        ver = con.execute(
            "SELECT COALESCE(MAX(version), 0) AS v FROM schema_version"
        ).fetchone()
        info["schema_version"] = int(ver["v"])
        for tbl in ("upload", "ingest_job", "chat_session", "chat_message", "mapping_query"):
            n = con.execute(f"SELECT COUNT(*) AS n FROM {tbl}").fetchone()["n"]
            info["tables"][tbl] = int(n)
    return info
