"""Back up SQLite and immutable run evidence, then verify a clean restoration."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from landwatch import store
from landwatch.errors import ArtifactUnavailable, InvalidData
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under

ARCHIVE_MANIFEST = "backup-manifest.json"


def _install(staged: Path, destination: Path) -> None:
    try:
        os.link(staged, destination)
    except FileExistsError:
        raise InvalidData("Destination already exists") from None


def export(root: Path, run_id: str, output: Path) -> str:
    records = store.list_runs(root)
    saved = next((record for record in records if record.run.run_id == run_id), None)
    if saved is None:
        raise ArtifactUnavailable("No saved research run matches the requested ID")
    source = store.evidence_file(root, saved)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".export-", dir=output.parent) as folder:
        staged = Path(folder) / "evidence.zip"
        shutil.copyfile(source, staged)
        _install(staged, output)
    return saved.evidence_sha256


def backup(root: Path, output: Path) -> str:
    if not resolve_under(root, store.DB_PATH).exists():
        raise ArtifactUnavailable("Run an offline replay before backing up its records")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".backup-", dir=output.parent) as folder:
        stage = Path(folder)
        snapshot = stage / store.DB_PATH
        snapshot.parent.mkdir()
        with closing(store.connect(root)) as source, closing(sqlite3.connect(snapshot)) as destination:
            source.backup(destination)
            destination.execute("PRAGMA journal_mode=DELETE")
        files = {store.DB_PATH: snapshot}
        for run in store.list_runs(stage):
            files[run.evidence_path] = store.evidence_file(root, run)
        manifest = {"schema_version": 1, "checksums": {
            name: sha256_file(path) for name, path in sorted(files.items())
        }}
        staged = stage / "backup.zip"
        with ZipFile(staged, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(ARCHIVE_MANIFEST, json.dumps(manifest, indent=2))
            for name, path in files.items():
                archive.write(path, name)
        _install(staged, output)
    return sha256_file(output)


def restore(archive_path: Path, root: Path) -> int:
    database = resolve_under(root, store.DB_PATH)
    if database.exists():
        raise InvalidData("Restore requires a data root without an existing research database")
    root.mkdir(parents=True, exist_ok=True)
    try:
        with ZipFile(archive_path) as archive, TemporaryDirectory(prefix=".restore-", dir=root) as folder:
            stage = Path(folder)
            entries = archive.infolist()
            if (
                len(entries) > 1000 or sum(entry.file_size for entry in entries) > 1024**3
                or len({entry.filename for entry in entries}) != len(entries)
                or archive.getinfo(ARCHIVE_MANIFEST).file_size > 1024**2
            ):
                raise InvalidData("Backup archive has conflicting or oversized entries")
            manifest = json.loads(archive.read(ARCHIVE_MANIFEST))
            checksums = manifest["checksums"]
            if (
                manifest["schema_version"] != 1 or store.DB_PATH not in checksums
                or {entry.filename for entry in entries} != {ARCHIVE_MANIFEST, *checksums}
            ):
                raise InvalidData("Backup archive file inventory differs from its manifest")
            for relative, digest in checksums.items():
                if relative != store.DB_PATH and not (
                    relative.startswith("evidence/run-") and relative.endswith(".zip")
                    and relative.count("/") == 1
                ):
                    raise InvalidData("Backup contains an unexpected path")
                path = resolve_under(stage, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(relative) as source, path.open("xb") as destination:
                    shutil.copyfileobj(source, destination)
                if sha256_file(path) != digest:
                    raise InvalidData("Backup file checksum mismatch")
            with closing(store.connect(stage)) as db:
                if (db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                        or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise InvalidData("Restored SQLite database failed integrity checks")
            records = store.list_runs(stage)
            if {store.DB_PATH, *(run.evidence_path for run in records)} != set(checksums):
                raise InvalidData("Restored evidence inventory does not match the database")
            for run in records:
                source = store.evidence_file(stage, run)
                destination = resolve_under(root, run.evidence_path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if not destination.exists():
                    _install(source, destination)
                else:
                    store.evidence_file(root, run)
            database.parent.mkdir(parents=True, exist_ok=True)
            _install(resolve_under(stage, store.DB_PATH), database)
            return len(records)
    except (BadZipFile, KeyError, TypeError, ValueError, OSError, sqlite3.DatabaseError) as exc:
        raise InvalidData(f"Could not restore the research backup ({type(exc).__name__})") from None
