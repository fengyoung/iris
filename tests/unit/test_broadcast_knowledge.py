import hashlib
from datetime import datetime, timezone
from types import SimpleNamespace

from iris.broadcast_tracking.knowledge import KnowledgeAdapter


def put(root, name, text):
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_multiple_roots_snapshot_conflicts_and_retrospective(tmp_path):
    source = tmp_path / "source"
    wiki = tmp_path / "wiki"
    a = put(source, "a.md", "---\ntitle: demo\n---\nproject alpha now")
    put(wiki, "b.md", "# demo\nproject alpha previously")
    result = KnowledgeAdapter([source], [wiki]).retrieve("alpha", as_of=datetime.now(timezone.utc))
    assert len(result.evidence) == 2
    assert {row["kind"] for row in result.evidence} == {"source", "wiki"}
    assert result.conflicts and result.mode == "retrospective"
    row = next(row for row in result.evidence if row["path"] == str(a))
    assert row["snapshot_hash"] == hashlib.sha256(a.read_bytes()).hexdigest()
    assert result.to_dict()["snapshot_hash"]


def test_sensitive_paths_titles_and_include_cannot_bypass(tmp_path):
    put(tmp_path, "调薪.md", "alpha secret")
    put(tmp_path, "neutral.md", "---\ntitle: 绩效评价\n---\nalpha secret")
    put(tmp_path, "heading.md", "# 人员盘点\nalpha secret")
    put(tmp_path, "safe.md", "# 技术\nalpha 模型绩效 色卡校准")
    result = KnowledgeAdapter([tmp_path]).retrieve("alpha", include=["*.md"])
    assert [row["title"] for row in result.evidence] == ["技术"]
    assert "模型绩效" in result.evidence[0]["text"]


def test_symlink_outside_and_sensitive_target_rejected(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = put(tmp_path, "outside.md", "alpha")
    (root / "escape.md").symlink_to(outside)
    sensitive = put(root, "薪资.md", "alpha")
    (root / "alias.md").symlink_to(sensitive)
    assert not KnowledgeAdapter([root]).retrieve("alpha", include=["*"]).evidence


def test_exclude_wins_and_missing_visible(tmp_path):
    put(tmp_path, "a.md", "alpha")
    result = KnowledgeAdapter([tmp_path]).retrieve("alpha", include=["a.md"], exclude=["a.md"])
    assert not result.evidence
    assert result.missing == ["a.md"]


def test_budgets_and_no_implicit_roots(tmp_path):
    put(tmp_path, "a.md", "alpha" * 30)
    put(tmp_path, "b.md", "alpha")
    assert not KnowledgeAdapter().retrieve("alpha").evidence
    result = KnowledgeAdapter([tmp_path], max_chars=8, max_documents=1).retrieve("alpha")
    assert sum(len(row["text"]) for row in result.evidence) <= 8
    assert result.warnings
    assert not KnowledgeAdapter([tmp_path], max_file_bytes=2).retrieve("alpha").evidence


def test_final_assembly_rechecks_identity(tmp_path, monkeypatch):
    path = put(tmp_path, "a.md", "alpha")
    adapter = KnowledgeAdapter([tmp_path])
    original = adapter._candidates

    def changed(*args):
        rows = original(*args)
        path.write_text("# 绩效评价\nalpha", encoding="utf-8")
        return rows

    monkeypatch.setattr(adapter, "_candidates", changed)
    result = adapter.retrieve("alpha")
    assert not result.evidence
    assert any("changed" in warning for warning in result.warnings)


def test_bundle_uses_all_enabled_explicit_roots(tmp_path):
    bundle = SimpleNamespace(root=tmp_path, data_source={"sources": {
        "a": {"path": "a"}, "b": {"path": "b"}, "c": {"path": "c", "enabled": False}}},
        wiki={"wiki_roots": ["w1", "w2"]})
    adapter = KnowledgeAdapter.from_bundle(bundle)
    assert adapter.roots == [(tmp_path / "a", "source"), (tmp_path / "b", "source"),
                             (tmp_path / "w1", "wiki"), (tmp_path / "w2", "wiki")]
