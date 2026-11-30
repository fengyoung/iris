"""CLI/config contract tests. All files and task reporting are confined to tmp_path."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from iris.app import _cli_main
from iris.app.cli._handlers import _source_sync as cli
from iris.config.loader import ConfigError
from iris.source_sync.config import load_sync_config


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    root, source = tmp_path / "iris", tmp_path / "vault" / "SOURCE"
    (root / "config").mkdir(parents=True)
    source.mkdir(parents=True)
    monkeypatch.setenv("IRIS_WORK_DOCS_DIR", str(source))
    data = {"enabled": True, "space_id": "123", "allowlist": ["08-参考资料"]}
    location = root / "config" / "source_sync.json"
    location.write_text(json.dumps(data))
    return root, location, data


def run(monkeypatch, root, *args):
    monkeypatch.setattr(sys, "argv", ["iris", "source-sync", "--project-root", str(root), *args])
    return _cli_main.main()


def mock_engine(monkeypatch, calls, errors=0):
    module = ModuleType("iris.source_sync.engine")

    def sync(cfg, **kw):
        calls.append((cfg, kw))
        return {"mode": "incremental", "apply": kw["apply"], "items": [], "counts": {"error": errors}}

    monkeypatch.setattr(module, "run_sync", sync, raising=False)
    monkeypatch.setitem(sys.modules, module.__name__, module)


def test_default_pilot_disabled(pilot, monkeypatch, capsys):
    root, location, _ = pilot
    example = Path(__file__).resolve().parents[2] / "config" / "source_sync.json.example"
    location.unlink()
    location.with_suffix(".json.example").write_bytes(example.read_bytes())
    cfg = load_sync_config(root)
    assert not cfg.enabled and cfg.allowlist == ("08-参考资料",)
    # The published example must carry the placeholder, never a real space ID.
    assert cfg.space_id == "YOUR_FEISHU_WIKI_SPACE_ID"
    location.write_text(json.dumps({"enabled": True, "space_id": cfg.space_id, "allowlist": ["08-参考资料"]}))
    with pytest.raises(ConfigError):
        load_sync_config(root)
    location.unlink()
    monkeypatch.setattr(cli, "_run_pass", lambda *_: pytest.fail("disabled issued a remote call"))
    assert run(monkeypatch, root) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "disabled"
    assert run(monkeypatch, root, "--apply") != 0
    assert not (root / "data").exists()


@pytest.mark.parametrize(("patch"), [
    {"enabled": "false"}, {"space_id": "a"}, {"space_id": 123}, {"extra": True}, {"allowlist": []},
    {"allowlist": ["../s"]}, {"allowlist": ["/all"]}, {"allowlist": ["."]}, {"allowlist": ["a//b"]},
    {"allowlist": ["a", "a/b"]}, {"allowlist": ["Z", "z"]}, {"allowlist": ["*"]},
    {"allowlist": ["\u9996\u9875"]}, {"allowlist": ["a\\z"]}, {"allowlist": [".obsidian"]},
])
def test_invalid_policy_rejected(pilot, patch):
    root, location, data = pilot
    location.write_text(json.dumps(data | patch))
    with pytest.raises(ConfigError):
        load_sync_config(root)


def test_stable_state_scope_and_paths(pilot, monkeypatch, tmp_path):
    root, location, data = pilot
    cfg = load_sync_config(root)
    assert cfg.pic_root == cfg.source_root.parent / "Pic"
    assert cfg.state_dir.is_relative_to(root / "data" / "source_sync" / "123")
    assert not cfg.state_dir.exists()
    location.write_text(json.dumps(data | {"allowlist": ["08-参考资料/2026/"]}))
    assert load_sync_config(root).state_dir == cfg.state_dir
    location.write_text(json.dumps(data | {"space_id": "124"}))
    assert load_sync_config(root).state_dir != cfg.state_dir
    location.write_text(json.dumps(data))
    other = tmp_path / "other" / "SOURCE"
    other.mkdir(parents=True)
    monkeypatch.setenv("IRIS_WORK_DOCS_DIR", str(other))
    assert load_sync_config(root).state_dir != cfg.state_dir
    monkeypatch.delenv("IRIS_WORK_DOCS_DIR")
    (root / ".env").write_text(f'IRIS_WORK_DOCS_DIR="{cfg.source_root}"\n')
    assert load_sync_config(root) == cfg


def test_no_symlinked_allowlist(pilot, tmp_path):
    root, _, _ = pilot
    cfg = load_sync_config(root)
    (cfg.source_root / cfg.allowlist[0]).symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ConfigError):
        load_sync_config(root)


def test_mode_and_one_file_resolution(pilot, monkeypatch):
    root, _, _ = pilot
    calls = []
    mock_engine(monkeypatch, calls)
    assert run(monkeypatch, root) == 0
    assert not calls[-1][1]["apply"] and not (root / "data").exists()
    assert run(monkeypatch, root, "--dry-run") == 0 and not calls[-1][1]["apply"]
    rel = "08-参考资料/nested/test.md"
    assert run(monkeypatch, root, "--apply", "--resolve-remote", rel, "--no-bootstrap") == 0
    assert calls[-1][1] == dict(apply=True, resolve_local=None, resolve_remote=rel, allow_bootstrap=False)


@pytest.mark.parametrize("args", [
    ["--apply", "--dry-run"], ["--watch"], ["--watch", "--apply", "--poll-interval", "0"],
    ["--watch", "--apply", "--resolve-local", "08-参考资料/x.md"], ["--resolve-remote", "08-参考资料/x.md"],
    ["--apply", "--resolve-local", "other/x.md"], ["--apply", "--resolve-local", "08-参考资料/../x.md"],
])
def test_invalid_modes_do_not_call_engine(pilot, monkeypatch, args):
    root, _, _ = pilot
    monkeypatch.setattr(cli, "_run_pass", lambda *_: pytest.fail("invalid flags reached engine"))
    assert run(monkeypatch, root, *args) == 1


@pytest.mark.parametrize("args", [["--app"], ["--force"], ["--source-dir", "X", "--apply"],
                                  ["--resolve-local", "a", "--resolve-remote", "b"]])
def test_parser_rejects_ambiguous_or_unrelated_flags(pilot, monkeypatch, args):
    with pytest.raises(SystemExit) as e:
        run(monkeypatch, pilot[0], *args)
    assert e.value.code == 2


def test_watch_never_bootstraps_or_expands_while_running(pilot, monkeypatch):
    root, location, policy = pilot
    calls = []
    mock_engine(monkeypatch, calls)
    monkeypatch.setattr(cli.time, "sleep", lambda _: location.write_text(json.dumps(policy | {"allowlist": ["other"]})))
    assert run(monkeypatch, root, "--watch", "--apply") == 1
    assert len(calls) == 1 and not calls[0][1]["allow_bootstrap"]


def test_apply_reports_per_item_errors_nonzero(pilot, monkeypatch):
    mock_engine(monkeypatch, [], errors=1)
    assert run(monkeypatch, pilot[0], "--apply") == 1
