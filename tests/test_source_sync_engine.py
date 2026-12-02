"""Offline end-to-end reconciliation over real storage/codec with a simulated tenant."""

from dataclasses import replace

import pytest

from iris.core.exceptions import IrisValueError
from iris.source_sync import codec, engine
from iris.source_sync.config import SyncConfig
from iris.source_sync.remote import RemoteEntry
from iris.source_sync.metadata import FeishuMetadata

ROOT = "08-参考资料"
P = ROOT + "/2026/样例.md"


class Tenant:
    def __init__(self):
        self.rows = {}
        self.bodies = {}
        self.next_id = 0
        self.fail_after = False

    def scan(self, known_dirs=()):
        return list(self.rows.values())

    def put(self, path, kind, doc=None):
        self.next_id += 1
        node = RemoteEntry(path, str(self.next_id), f"target{self.next_id}", "1", kind)
        self.rows[path] = node
        self.bodies[path] = doc
        return node

    def mkdir(self, path):
        return self.put(path, "dir")

    def create(self, path, doc):
        assert path not in self.rows
        return self.put(path, "doc", doc)

    def read(self, node):
        return self.bodies[node.path]

    def update(self, node, doc):
        assert self.rows[node.path] == node and node.kind == "doc"
        new = self.rows[node.path] = replace(node, revision=str(int(node.revision) + 1))
        self.bodies[node.path] = doc
        if self.fail_after:
            raise RuntimeError("写入结果未知")
        return new


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    src = tmp_path / "vault" / "SOURCE"
    p = src / P
    p.parent.mkdir(parents=True)
    p.write_text("# 样例\n\n初稿\n")
    cfg = SyncConfig(True, "1234", (ROOT,), src, src.parent / "Pic", tmp_path / "state")
    tenant = Tenant()
    monkeypatch.setattr(engine, "FeishuRemote", lambda *a: tenant)
    return cfg, tenant, p


def actions(result):
    return {i["path"]: i["action"] for i in result["items"]}


def test_whiteboard_refresh_without_revision_and_no_push(pilot):
    c, t, p = pilot
    engine.run_sync(c, apply=True)
    t.rows[P] = replace(t.rows[P], has_whiteboard=True)
    t.bodies[P] = codec.Document("新画板", whiteboard_snapshots=True)
    assert actions(engine.run_sync(c, apply=True))[P] == "pull"
    assert p.read_text() == "新画板"
    assert actions(engine.run_sync(c))[P] == "unchanged"
    p.write_text("本地修改")
    assert actions(engine.run_sync(c, apply=True, resolve_local=P))[P] == "conflict"
    assert t.bodies[P].markdown == "新画板"


def test_cloud_import_name_metadata_and_remote_rename(pilot):
    cfg, tenant, _ = pilot
    engine.run_sync(cfg, apply=True)
    old_cloud = ROOT + "/2026/飞书标题.md"
    node = tenant.put(old_cloud, "doc", codec.Document("第一版\n"))
    tenant.rows[old_cloud] = replace(node, metadata=FeishuMetadata("飞书标题", "https://tenant.feishu.cn/docx/token", "2026-11-30", "作者"))
    expected = ROOT + "/2026/20261130-飞书标题-from作者.md"
    assert actions(engine.run_sync(cfg, apply=True))[expected] == "pull"
    note = cfg.source_root / expected
    assert "source_url:" in note.read_text()
    assert actions(engine.run_sync(cfg))[expected] == "unchanged"
    new_cloud = ROOT + "/2026/新标题.md"
    tenant.rows[new_cloud] = replace(tenant.rows.pop(old_cloud), path=new_cloud, revision="2")
    tenant.bodies[new_cloud] = codec.Document("第二版\n")
    assert actions(engine.run_sync(cfg, apply=True))[expected] == "pull"
    assert "title: 飞书标题" in note.read_text() and "第二版" in note.read_text()
    note.write_text(note.read_text().replace("第二版", "本地正文"))
    assert actions(engine.run_sync(cfg, apply=True))[expected] == "push"
    assert tenant.bodies[new_cloud].markdown == "本地正文\n"


def test_legacy_migration_no_duplicate(pilot):
    cfg, tenant, _ = pilot
    engine.run_sync(cfg, apply=True)
    old = ROOT + "/2026/旧文件.md"
    node = tenant.put(old, "doc", codec.Document("测试\n"))
    assert actions(engine.run_sync(cfg, apply=True))[old] == "pull"
    tenant.rows[old] = replace(node, metadata=FeishuMetadata("旧文件", created_at="2026-11-30"))
    target = ROOT + "/2026/20261130-旧文件.md"
    assert actions(engine.run_sync(cfg, migrate_import=old))[target] == "migrate"
    assert (cfg.source_root / old).is_file()
    engine.run_sync(cfg, apply=True, migrate_import=old)
    assert not (cfg.source_root / old).exists()
    assert "date: 2026-11-30" in (cfg.source_root / target).read_text()
    assert actions(engine.run_sync(cfg))[target] == "unchanged"


def test_homepage_runs_after_apply_not_preview_or_local_migration(pilot, monkeypatch):
    from iris.source_sync import homepage
    cfg, _, _ = pilot
    cfg = replace(cfg, homepage_url='https://example.feishu.cn/wiki/home')
    published = []

    def record(config, state, **kwargs):
        published.append(dict(state['last_sync']))
        return {'status': 'updated'}

    monkeypatch.setattr(homepage, 'refresh', record)
    engine.run_sync(cfg)
    assert not published
    assert engine.run_sync(cfg, apply=True)['homepage']['status'] == 'updated'
    assert published[-1]['uploaded'] == 1 and published[-1]['direction'] == '双向'
    assert engine.run_sync(cfg, apply=True)['counts']['unchanged'] == 3
    assert published[-1]['outcome'] == '完成，无变更'


def test_preview_seed_incremental_directory_and_ignores(pilot):
    c, t, p = pilot
    (p.parent / "空").mkdir()
    (p.parent / "薪酬.md").write_text("private")
    (p.parent / "_INDEX.md").write_text("generated")
    (p.parent / "普通.md").write_text("---\ntitle: 调薪方案\n---\nprivate")
    (c.source_root / "其他").mkdir()
    (c.source_root / "其他/不应上传.md").write_text("out")
    pr = engine.run_sync(c)
    assert actions(pr)[P] == "push" and not t.rows and not c.state_dir.exists()
    (p.parent / "普通.md").write_text("ok")
    report = engine.run_sync(c, apply=True)
    assert report["mode"] == "bootstrap" and report["counts"]["skipped"] == 2
    assert set(t.rows) == {
        ROOT,
        ROOT + "/2026",
        P,
        ROOT + "/2026/普通.md",
        ROOT + "/2026/空",
    }
    assert actions(engine.run_sync(c, apply=True))[P] == "unchanged"
    p.write_text("local 2")
    assert actions(engine.run_sync(c, apply=True))[P] == "push"
    t.update(t.rows[P], codec.Document("remote 3"))
    assert actions(engine.run_sync(c, apply=True))[P] == "pull"
    assert p.read_text() == "remote 3" and actions(engine.run_sync(c))[P] == "unchanged"
    t.mkdir(ROOT + "/2027")
    t.put(ROOT + "/2027/外部.md", "shortcut", codec.Document("引用"))
    engine.run_sync(c, apply=True)
    local = c.source_root / ROOT / "2027/外部.md"
    assert local.read_text() == "引用"
    local.write_text("不要回写")
    assert actions(engine.run_sync(c, apply=True))[ROOT + "/2027/外部.md"] == "conflict"
    assert (
        actions(engine.run_sync(c, apply=True, resolve_local=ROOT + "/2027/外部.md"))[
            ROOT + "/2027/外部.md"
        ]
        == "conflict"
    )
    assert t.bodies[ROOT + "/2027/外部.md"].markdown == "引用"


@pytest.mark.parametrize("prefer", ["local", "remote"])
def test_conflict_and_resolution(pilot, prefer):
    c, t, p = pilot
    engine.run_sync(c, apply=True)
    p.write_text("本地")
    t.update(t.rows[P], codec.Document("云端"))
    for _ in range(2):
        assert actions(engine.run_sync(c, apply=True))[P] == "conflict"
        assert p.read_text() == "本地" and t.bodies[P].markdown == "云端"
    engine.run_sync(c, apply=True, **{"resolve_" + prefer: P})
    assert (
        p.read_text()
        == t.bodies[P].markdown
        == ("本地" if prefer == "local" else "云端")
    )


@pytest.mark.parametrize("side", ["local", "cloud"])
def test_directory_deleted_never_delete_or_resurrect(pilot, side):
    c, t, p = pilot
    engine.run_sync(c, apply=True)
    if side == "local":
        p.unlink()
        p.parent.rmdir()
    else:
        del t.rows[P]
        del t.rows[ROOT + "/2026"]
        (p.parent / "新增.md").write_text("still here")
    for _ in range(2):
        result = actions(engine.run_sync(c, apply=True))
        assert result[ROOT + "/2026"] == "missing"
        assert (P in t.rows) == (side == "local")
        assert p.exists() == (side == "cloud")
        assert ROOT + "/2026/新增.md" not in t.rows


def test_pilot_online_images_table_roundtrip(pilot):
    c, t, p = pilot
    data = b"\x89PNG\r\n\x1a\nfixture"
    (p.parent / "图.png").write_bytes(data)
    p.write_text(
        "# 说明\n\n![[图.png]]\n\n| 类型 | 天数 |\n| --- | --- |\n| 甲 | 3 |\n"
    )
    engine.run_sync(c, apply=True)
    original = t.bodies[P]
    key = next(iter(original.images))
    new = ROOT + "/新增.md"
    t.put(
        new,
        "doc",
        codec.Document(
            f"# 正文\n\n![](iris-image:{key})\n\n| 甲 | 乙 |\n| --- | --- |\n| 1 | 2 |\n",
            original.images,
        ),
    )
    assert actions(engine.run_sync(c, apply=True))[new] == "pull"
    assert next((c.pic_root / "新增").glob("*.png")).read_bytes() == data
    assert actions(engine.run_sync(c))[new] == "unchanged"


def test_fail_closed(pilot):
    c, t, p = pilot
    assert engine.run_sync(replace(c, enabled=False), apply=True)["mode"] == "disabled"
    assert not c.state_dir.exists() and not t.rows
    with pytest.raises(IrisValueError):
        engine.run_sync(c, apply=True, allow_bootstrap=False)
    t.mkdir(ROOT)
    assert (
        actions(engine.run_sync(c, apply=True))[ROOT] == "conflict" and P not in t.rows
    )
    t.rows.clear()
    engine.run_sync(c, apply=True)
    p.write_text("unconfirmed")
    t.fail_after = True
    assert actions(engine.run_sync(c, apply=True))[P] == "error"
    assert actions(engine.run_sync(c, apply=True))[P] == "conflict"
    assert actions(engine.run_sync(c, apply=True, resolve_remote=P))[P] == "pull"
    assert actions(engine.run_sync(c))[P] == "unchanged"


def test_resolve_does_not_modify_nonconflicting_version(pilot):
    c, t, p = pilot
    engine.run_sync(c, apply=True)
    p.write_text("only local changed")
    assert actions(engine.run_sync(c, apply=True, resolve_remote=P))[P] == "unchanged"
    assert t.bodies[P].markdown != p.read_text()


def test_readonly_or_unrepresentable_does_not_block_siblings(pilot):
    c, t, p = pilot
    bad = p.parent / "附件.md"
    bad.write_text("![[large.pdf]]")
    report = engine.run_sync(c, apply=True)
    assert actions(report)[ROOT + "/2026/附件.md"] == "skipped"
    assert (
        actions(engine.run_sync(c, apply=True, allow_bootstrap=False))[P] == "unchanged"
    )
    assert ROOT + "/2026/附件.md" not in t.rows


def test_aliases_and_outside_never_written(pilot, tmp_path):
    c, t, p = pilot
    engine.run_sync(c, apply=True)
    outside = tmp_path / "out"
    outside.write_text("safe")
    path = p.parent / "链接.md"
    path.symlink_to(outside)
    t.put(ROOT + "/2026/链接.md", "doc", codec.Document("evil"))
    assert actions(engine.run_sync(c, apply=True))[ROOT + "/2026/链接.md"] == "skipped"
    assert outside.read_text() == "safe"
    t.put(ROOT + "/../../escape.md", "doc", codec.Document("evil"))
    with pytest.raises(IrisValueError):
        engine.run_sync(c, apply=True)
    assert not (tmp_path / "escape.md").exists()
