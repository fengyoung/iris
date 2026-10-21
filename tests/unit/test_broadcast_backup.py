from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from iris.broadcast_tracking.backup import BackupError, backup_database, restore_backup, restore_original
from iris.core.exceptions import IrisValueError


def fixture(tmp_path, reference="generation-1/page.png"):
    root = tmp_path / "artifacts"
    (root / "generation-1").mkdir(parents=True)
    (root / "generation-1/page.png").write_bytes(b"fixture image")
    database = tmp_path / "source.sqlite3"
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA user_version=1")
        conn.execute("CREATE TABLE artifacts(payload TEXT)")
        conn.execute("INSERT INTO artifacts VALUES (?)", (json.dumps({"path": reference}),))
        conn.commit()
    return database, root


def test_backup_restore_roundtrip_and_live_connection(tmp_path):
    database, root = fixture(tmp_path)
    with closing(sqlite3.connect(database)) as live:
        live.execute("INSERT INTO artifacts VALUES (?)", (json.dumps({"path": "generation-1/page.png"}),))
        live.commit()
        manifest = backup_database(database, root, tmp_path / "backup")
        assert manifest["references"] == ["generation-1/page.png"]
        restored = restore_backup(tmp_path / "backup", tmp_path / "restored")
        with closing(sqlite3.connect(restored["database_path"])) as conn:
            assert conn.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 2
        assert (Path(restored["artifacts_root"]) / "generation-1/page.png").read_bytes() == b"fixture image"
        assert manifest["database"]["path"] == "store.sqlite3"


@pytest.mark.parametrize("relative", ["artifacts/generation-1/page.png", "generation-1/page.png"])
def test_root_or_cwd_relative_references(tmp_path, relative):
    database, root = fixture(tmp_path, relative)
    assert backup_database(database, root, tmp_path / "backup")["references"]


@pytest.mark.parametrize("damage", ["missing", "corrupt", "database"])
def test_corruption_never_publishes_database(tmp_path, damage):
    database, root = fixture(tmp_path)
    backup = tmp_path / "backup"
    backup_database(database, root, backup)
    target = backup / ("store.sqlite3" if damage == "database" else "artifacts/generation-1/page.png")
    if damage == "missing":
        # Explicit checked fixture path, never a computed host deletion.
        assert target == tmp_path / "backup/artifacts/generation-1/page.png"
        target.unlink()
    else:
        target.write_bytes(b"corrupted")
    with pytest.raises(BackupError):
        restore_backup(backup, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


@pytest.mark.parametrize("bad_path", ["../outside", "/absolute", "artifacts/../outside", "artifacts\\evil"])
def test_manifest_traversal_rejected(tmp_path, bad_path):
    database, root = fixture(tmp_path)
    backup = tmp_path / "backup"
    manifest = backup_database(database, root, backup)
    manifest["artifacts"][0]["path"] = bad_path
    (backup / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises((BackupError, IrisValueError)):
        restore_backup(backup, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_symlink_artifact_and_restore_rejected(tmp_path):
    database, root = fixture(tmp_path)
    (root / "link.png").symlink_to(root / "generation-1/page.png")
    with pytest.raises(IrisValueError):
        backup_database(database, root, tmp_path / "bad-backup")
    assert not (tmp_path / "bad-backup").exists()
    # Separate clean fixture root avoids deleting even a fixture symlink.
    clean = tmp_path / "clean"
    clean.mkdir()
    database, root = fixture(clean)
    backup = tmp_path / "backup"
    backup_database(database, root, backup)
    (tmp_path / "backup-alias").symlink_to(backup, target_is_directory=True)
    with pytest.raises(IrisValueError):
        restore_backup(tmp_path / "backup-alias", tmp_path / "restore")


def test_no_overwrite_and_missing_reference(tmp_path):
    database, root = fixture(tmp_path, "missing.png")
    with pytest.raises(BackupError):
        backup_database(database, root, tmp_path / "backup")
    assert not (tmp_path / "backup").exists()
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "store.sqlite3").write_bytes(b"do not overwrite")
    with pytest.raises(IrisValueError):
        backup_database(database, root, existing)
    assert (existing / "store.sqlite3").read_bytes() == b"do not overwrite"


def test_manifest_missing_reference_entry_rejected(tmp_path):
    database, root = fixture(tmp_path)
    backup = tmp_path / "backup"
    manifest = backup_database(database, root, backup)
    manifest["artifacts"] = []
    manifest["references"] = []
    (backup / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BackupError):
        restore_backup(backup, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def disaster_fixture(tmp_path):
    database, root = fixture(tmp_path)
    page = root / "generation-1/page.png"
    manifest_bytes = json.dumps({"path": str(page), "snapshot_path": "artifacts/generation-1/page.png"}).encode()
    (root / "generation-1/manifest.json").write_bytes(manifest_bytes)
    backup = tmp_path / "backup"
    backup_database(database, root, backup)
    # Preserve original fixture directory instead of deleting it.
    root.rename(tmp_path / "old-artifacts")
    database.rename(tmp_path / "old-source.sqlite3")
    return backup, root, tmp_path / "observer.sqlite3", manifest_bytes


def test_restore_original_ready_for_original_layout(tmp_path):
    backup, root, database, expected = disaster_fixture(tmp_path)
    result = restore_original(backup, database)
    assert result["database_path"] == str(database)
    assert result["requires_original_cwd"] is True
    assert (root / "generation-1/manifest.json").read_bytes() == expected
    assert (root / "generation-1/page.png").read_bytes() == b"fixture image"
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 1
    with pytest.raises(IrisValueError):
        restore_original(backup, database, resume=True)


def test_original_database_last_and_verified_resume(tmp_path, monkeypatch):
    import iris.broadcast_tracking.backup as module

    backup, root, database, _ = disaster_fixture(tmp_path)
    original_link = module.os.link

    def fail(*args, **kwargs):
        raise OSError("injected database publication failure")

    monkeypatch.setattr(module.os, "link", fail)
    with pytest.raises(BackupError, match="resume=True"):
        restore_original(backup, database)
    assert root.is_dir()
    assert not database.exists()
    monkeypatch.setattr(module.os, "link", original_link)
    with pytest.raises(IrisValueError):
        restore_original(backup, database)
    assert restore_original(backup, database, resume=True)["mode"] == "original"


def test_original_resume_rejects_changed_or_extra_files(tmp_path):
    backup, root, database, _ = disaster_fixture(tmp_path)
    import shutil
    shutil.copytree(backup / "artifacts", root)
    (root / "unexpected").write_bytes(b"extra")
    with pytest.raises(BackupError, match="inventory"):
        restore_original(backup, database, resume=True)
    assert not database.exists()


def test_original_rejects_sidecars_and_corruption(tmp_path):
    backup, root, database, _ = disaster_fixture(tmp_path)
    sidecar = Path(str(database) + "-wal")
    sidecar.write_bytes(b"live WAL")
    with pytest.raises(IrisValueError, match="sidecar"):
        restore_original(backup, database)
    assert not root.exists()
    alternate = tmp_path / "different.sqlite3"
    (backup / "artifacts/generation-1/page.png").write_bytes(b"corrupt")
    with pytest.raises(BackupError):
        restore_original(backup, alternate)
    assert not root.exists() and not alternate.exists()
