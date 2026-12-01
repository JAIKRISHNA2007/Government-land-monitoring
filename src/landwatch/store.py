"""SQLite state for offline research runs, evidence and the full-scan cadence."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from landwatch.contracts import Contract, RelativePath, ResearchObservation, Run, Sha256
from landwatch.errors import InvalidData
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under

DB_PATH = "db/landwatch.sqlite3"
SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, study_area_id TEXT NOT NULL, as_of TEXT NOT NULL,
    scan_kind TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_area_scan_time ON runs(study_area_id, scan_kind, as_of);
CREATE TABLE IF NOT EXISTS research_observations (
    run_id TEXT NOT NULL REFERENCES runs(run_id), research_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (run_id, research_id)
);
CREATE TABLE IF NOT EXISTS artifacts (
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id), relative_path TEXT NOT NULL UNIQUE, sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_state (
    study_area_id TEXT PRIMARY KEY, full_scan_at TEXT NOT NULL, run_id TEXT NOT NULL REFERENCES runs(run_id)
);
INSERT OR IGNORE INTO schema_migrations(version) VALUES (1);
PRAGMA user_version=1;
COMMIT;
"""


class SavedRun(Contract):
    run: Run
    observations: tuple[ResearchObservation, ...]
    evidence_path: RelativePath
    evidence_sha256: Sha256


def connect(root: Path, *, create: bool = False) -> sqlite3.Connection:
    path = resolve_under(root, DB_PATH)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    suffix = "" if create else "?mode=ro"
    db = sqlite3.connect(path.as_uri() + suffix, uri=True, timeout=5, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if create:
            db.execute("PRAGMA journal_mode=WAL")
        if version == 0 and create:
            db.executescript(SCHEMA)
        elif version != 1:
            raise InvalidData("Unsupported database schema version")
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def transaction(db: sqlite3.Connection):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def read_run(db: sqlite3.Connection, run_id: str) -> SavedRun | None:
    row = db.execute(
        "SELECT r.payload, a.relative_path, a.sha256 FROM runs r JOIN artifacts a USING(run_id) WHERE run_id=?",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        observations = db.execute(
            "SELECT payload FROM research_observations WHERE run_id=? ORDER BY research_id", (run_id,),
        )
        return SavedRun(
            run=Run.model_validate_json(row[0]), observations=tuple(
                ResearchObservation.model_validate_json(value) for (value,) in observations
            ), evidence_path=row[1], evidence_sha256=row[2],
        )
    except ValidationError:
        raise InvalidData("Stored research run metadata is invalid") from None


def list_runs(root: Path) -> tuple[SavedRun, ...]:
    if not resolve_under(root, DB_PATH).exists():
        return ()
    with closing(connect(root)) as db:
        ids = db.execute("SELECT run_id FROM runs ORDER BY as_of DESC, run_id")
        saved = tuple(read_run(db, run_id) for (run_id,) in ids)
    if any(row is None for row in saved):
        raise InvalidData("Stored run has no evidence record")
    return saved


def last_full_scan(db: sqlite3.Connection, study_area_id: str, as_of: datetime) -> datetime | None:
    row = db.execute(
        "SELECT full_scan_at FROM scan_state WHERE study_area_id=? AND full_scan_at<=?",
        (study_area_id, as_of.isoformat()),
    ).fetchone()
    if row is None:
        row = db.execute(
            "SELECT MAX(as_of) FROM runs WHERE study_area_id=? AND scan_kind='full' AND as_of<=?",
            (study_area_id, as_of.isoformat()),
        ).fetchone()
    return datetime.fromisoformat(row[0]) if row and row[0] else None


def write_run(db: sqlite3.Connection, saved: SavedRun) -> None:
    run = saved.run
    db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
               (run.run_id, run.study_area_id, run.as_of.isoformat(), run.scan_kind, run.model_dump_json()))
    db.executemany("INSERT INTO research_observations VALUES (?, ?, ?)", [
        (run.run_id, row.research_id, row.model_dump_json()) for row in saved.observations
    ])
    db.execute("INSERT INTO artifacts VALUES (?, ?, ?)",
               (run.run_id, saved.evidence_path, saved.evidence_sha256))
    if run.scan_kind == "full":
        db.execute("""
            INSERT INTO scan_state VALUES (?, ?, ?)
            ON CONFLICT(study_area_id) DO UPDATE SET full_scan_at=excluded.full_scan_at, run_id=excluded.run_id
            WHERE excluded.full_scan_at > scan_state.full_scan_at
            """, (run.study_area_id, run.as_of.isoformat(), run.run_id))


def evidence_file(root: Path, saved: SavedRun) -> Path:
    path = resolve_under(root, saved.evidence_path)
    try:
        if sha256_file(path) == saved.evidence_sha256:
            return path
    except OSError:
        raise InvalidData("Stored evidence file is unavailable") from None
    raise InvalidData("Stored evidence checksum mismatch")
