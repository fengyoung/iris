"""Verified online SQLite backup and immutable artifact snapshots.

Artifact generations must not be mutated/deleted while backing up. Restore does
not rewrite payload paths; consumers must configure the returned artifact root.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile

from iris.core.exceptions import IrisRuntimeError, IrisValueError

SCHEMA_VERSION = 1


class BackupError(IrisRuntimeError):
    """SQLite or backup integrity failure."""


def _plain(value) -> Path:
    if ".." in Path(value).parts:
        raise IrisValueError("path traversal forbidden")
    path = Path(value).absolute()
    for part in [path, *path.parents]:
        if part.is_symlink():
            raise IrisValueError(f"symbolic links forbidden: {part}")
    return path


def _relative(value) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise IrisValueError("invalid relative manifest path")
    if PurePosixPath(value).is_absolute() or any(p in {"", ".", ".."} for p in value.split("/")):
        raise IrisValueError("absolute path or traversal forbidden")
    return value


def _digest(path):
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _entry(base, path):
    sha, size = _digest(path)
    return {"path": path.relative_to(base).as_posix(), "sha256": sha, "size": size}


def _check_database(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("SQLite integrity check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise BackupError("SQLite foreign key check failed")
        return conn.execute("PRAGMA user_version").fetchone()[0]


def _references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if (key == "path" or key.endswith("_path")) and isinstance(item, str):
                yield item
            elif key == "paths" and isinstance(item, list):
                yield from (p for p in item if isinstance(p, str))
            elif isinstance(item, (dict, list)):
                yield from _references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _references(item)


def _resolve_reference(root, value, *, check_exists=True):
    raw = Path(value)
    if ".." in raw.parts or "\\" in value:
        raise IrisValueError("artifact reference contains traversal")
    if raw.is_absolute():
        candidate = _plain(raw) if check_exists else raw
    else:
        _relative(value)
        # Support image payloads relative to cwd as well as artifact-root relative.
        overlap = max((n for n in range(1, min(len(raw.parts), len(root.parts)) + 1)
                       if raw.parts[:n] == root.parts[-n:]), default=0)
        candidate = root.joinpath(*raw.parts[overlap:])
        if check_exists:
            candidate = _plain(candidate)
    if not candidate.is_relative_to(root) or (check_exists and not candidate.is_file()):
        raise BackupError(f"missing or escaped referenced artifact: {value}")
    return candidate


def _verify_references(database, root, *, check_exists=True):
    refs = set()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'").fetchone()
        if exists:
            for (payload,) in conn.execute("SELECT payload FROM artifacts"):
                for value in _references(json.loads(payload)):
                    refs.add(_resolve_reference(root, value, check_exists=check_exists).relative_to(root).as_posix())
    return sorted(refs)


def _destination(value):
    path = _plain(value)
    if path.exists():
        raise IrisValueError("destination must be new; refusing overwrite")
    if not path.parent.is_dir():
        raise IrisValueError("destination parent must exist")
    return path


def _publish(stage, target):
    if target.exists() or target.is_symlink():
        raise IrisValueError("destination appeared; refusing overwrite")
    os.rename(stage, target)


def backup_database(database_path, artifacts_root, destination) -> dict:
    """Online database backup plus all immutable generations, atomically published.

    All generations are retained so unknown future payload shapes do not silently
    lose evidence. Identified references are independently checked for existence.
    """
    database, root = _plain(database_path), _plain(artifacts_root)
    target = _destination(destination)
    if not database.is_file() or not root.is_dir():
        raise IrisValueError("database and artifact root must exist")
    if target.is_relative_to(root) or root.is_relative_to(target):
        raise IrisValueError("backup destination overlaps artifact root")
    try:
        with tempfile.TemporaryDirectory(prefix=".broadcast-backup-", dir=target.parent) as temporary:
            stage = Path(temporary) / "snapshot"
            stage.mkdir()
            copied_db = stage / "store.sqlite3"
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source_connection:
                with closing(sqlite3.connect(copied_db)) as output_connection:
                    source_connection.backup(output_connection)
            version = _check_database(copied_db)
            refs = _verify_references(copied_db, root)
            artifact_dir = stage / "artifacts"
            artifact_dir.mkdir()
            entries = []
            for source in sorted(root.rglob("*")):
                _plain(source)
                if source.is_dir():
                    continue
                if not source.is_file():
                    raise BackupError("unsupported artifact file type")
                path = artifact_dir / source.relative_to(root)
                path.parent.mkdir(parents=True, exist_ok=True)
                expected = _digest(source)
                shutil.copyfile(source, path)
                if _digest(path) != expected or _digest(source) != expected:
                    raise BackupError("immutable artifact changed while backing up")
                entries.append(_entry(stage, path))
            manifest = {"schema_version": SCHEMA_VERSION, "sqlite_user_version": version,
                        "database": _entry(stage, copied_db), "artifacts": entries,
                        "references": refs, "original_artifacts_root": str(root)}
            (stage / "manifest.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            _publish(stage, target)
            return manifest
    except (OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        raise BackupError(f"backup failed: {exc}") from exc


def _validate_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        raise BackupError("unsupported backup manifest schema")
    if not isinstance(manifest.get("database"), dict) or not isinstance(manifest.get("artifacts"), list):
        raise BackupError("invalid backup manifest")
    origin = manifest.get("original_artifacts_root")
    if not isinstance(origin, str) or not Path(origin).is_absolute() or ".." in Path(origin).parts:
        raise BackupError("invalid original artifact root")
    entries = [manifest["database"], *manifest["artifacts"]]
    seen = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise BackupError("invalid file entry")
        path = _relative(entry.get("path"))
        if path in seen or (index == 0 and path != "store.sqlite3") or (index > 0 and not path.startswith("artifacts/")):
            raise BackupError("duplicate or invalid backup file path")
        seen.add(path)
        sha = entry.get("sha256")
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise BackupError("invalid SHA256")
        if type(entry.get("size")) is not int or entry["size"] < 0:
            raise BackupError("invalid file size")
    refs = manifest.get("references")
    if not isinstance(refs, list) or any("artifacts/" + _relative(r) not in seen for r in refs):
        raise BackupError("missing referenced artifact entry")
    return entries


def restore_backup(backup_dir, destination) -> dict:
    """Validate every file before atomic publication into a brand-new directory."""
    root, target = _plain(backup_dir), _destination(destination)
    try:
        manifest_path = _plain(root / "manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = _validate_manifest(manifest)
        with tempfile.TemporaryDirectory(prefix=".broadcast-restore-", dir=target.parent) as temporary:
            stage = Path(temporary) / "restored"
            stage.mkdir()
            (stage / "artifacts").mkdir()
            for entry in entries:
                source = _plain(root / entry["path"])
                if not source.is_file() or _digest(source) != (entry["sha256"], entry["size"]):
                    raise BackupError(f"missing or corrupt backup file: {entry['path']}")
                output = stage / entry["path"]
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, output)
                if _digest(output) != (entry["sha256"], entry["size"]):
                    raise BackupError("backup changed during restore")
            version = _check_database(stage / "store.sqlite3")
            if version != manifest.get("sqlite_user_version"):
                raise BackupError("SQLite schema version mismatch")
            actual_refs = _verify_references(stage / "store.sqlite3",
                                             Path(manifest["original_artifacts_root"]), check_exists=False)
            if actual_refs != manifest["references"]:
                raise BackupError("database artifact references differ from manifest")
            for ref in actual_refs:
                if not (stage / "artifacts" / ref).is_file():
                    raise BackupError("database references a missing restored artifact")
            _publish(stage, target)
        return {"database_path": str(target / "store.sqlite3"),
                "artifacts_root": str(target / "artifacts"), "manifest": manifest}
    except (OSError, sqlite3.Error, json.JSONDecodeError, UnicodeError) as exc:
        raise BackupError(f"restore failed: {exc}") from exc


def _original_targets(manifest, database_path):
    database = _destination(database_path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = _plain(str(database) + suffix)
        if sidecar.exists():
            raise IrisValueError("database sidecar already exists; refusing restore")
    root = _plain(manifest["original_artifacts_root"])
    if not root.parent.is_dir():
        raise IrisValueError("original artifact parent must exist")
    if database.is_relative_to(root) or root.is_relative_to(database):
        raise IrisValueError("database and artifact root overlap")
    return database, root


def _verify_original_artifacts(root, entries):
    if not root.is_dir():
        raise BackupError("resume artifact root is not a directory")
    expected = {entry["path"][len("artifacts/"):]: entry for entry in entries}
    actual = set()
    for path in root.rglob("*"):
        _plain(path)
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        if not path.is_file() or relative not in expected:
            raise BackupError("resume artifact inventory differs from backup")
        entry = expected[relative]
        if _digest(path) != (entry["sha256"], entry["size"]):
            raise BackupError("resume artifact hash differs from backup")
        actual.add(relative)
    if actual != expected.keys():
        raise BackupError("resume artifact inventory is incomplete")


def restore_original(backup_dir, database_path, *, resume=False) -> dict:
    """Restore original artifact paths, publishing the database last.

    Stop the observer before use. Keep its original cwd/configuration. Database
    and SQLite sidecars must not exist. Publication uses two atomic operations;
    verified artifacts remain on a late failure, recoverable with resume=True.
    """
    backup = _plain(backup_dir)
    try:
        manifest = json.loads(_plain(backup / "manifest.json").read_text(encoding="utf-8"))
        _validate_manifest(manifest)
        database, root = _original_targets(manifest, database_path)
        if root.exists() and not resume:
            raise IrisValueError("original artifact root exists; verified resume required")
        if backup.is_relative_to(root) or root.is_relative_to(backup):
            raise IrisValueError("backup and original artifact root overlap")
        with tempfile.TemporaryDirectory(prefix=".broadcast-original-", dir=root.parent) as temporary:
            stage = Path(temporary) / "verified"
            restore_backup(backup, stage)
            if root.exists():
                _verify_original_artifacts(root, manifest["artifacts"])
            else:
                _publish(stage / "artifacts", root)
            # Same-filesystem hard link publishes DB atomically without overwrite.
            with tempfile.TemporaryDirectory(prefix=".broadcast-database-", dir=database.parent) as db_temporary:
                staged_db = Path(db_temporary) / "database.sqlite3"
                shutil.copyfile(stage / "store.sqlite3", staged_db)
                if _digest(staged_db) != (manifest["database"]["sha256"], manifest["database"]["size"]):
                    raise BackupError("staged original database hash mismatch")
                _original_targets(manifest, database)
                os.link(staged_db, database)
        return {"database_path": str(database), "artifacts_root": str(root),
                "manifest": manifest, "mode": "original", "requires_original_cwd": True}
    except (OSError, sqlite3.Error, json.JSONDecodeError, UnicodeError) as exc:
        raise BackupError(f"original restore failed; verified artifacts may remain, retry with resume=True: {exc}") from exc
