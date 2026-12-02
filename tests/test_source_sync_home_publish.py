"""Offline Docx CAS contract: only explicit init and the dynamic range can write."""

from dataclasses import replace
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import pytest

from iris.source_sync.home_publish import HomeRow, HomeSnapshot, publish_home
from iris.source_sync.remote_wire import RemoteError, xml_root


class FakeWire:
    def __init__(self):
        self.node = dict(
            space_id="42",
            node_token="homeNode",
            node_type="origin",
            obj_type="docx",
            parent_node_token="",
            title="首页",
            obj_token="homeDoc",
        )
        self.rev = 1
        self.seq = 0
        self.body = list(
            xml_root('<title id="title">首页</title><p id="welcome">原有说明</p>')
        )
        self.commands = []
        self.comments = {}
        self.partial = False
        self.race = False

    def call(self, args, cwd=None):
        if args[:2] == ["wiki", "+node-get"]:
            assert args[2:] == ["--node-token", "homeNode", "--space-id", "42"]
            return self.node.copy()
        assert (
            args[:2] == ["docs", "+update"]
            and args[args.index("--doc") + 1] == "homeDoc"
        )
        assert args[args.index("--doc-format") + 1] == "xml"
        assert args[args.index("--content") + 1] == "@./section.xml"
        if self.race:
            self.rev += 1
        expected = args[args.index("--revision-id") + 1]
        if str(self.rev) != expected:
            raise RemoteError("revision conflict")
        cmd = args[args.index("--command") + 1]
        self.commands.append(cmd)
        blocks = list(xml_root((cwd / "section.xml").read_text()))
        for block in blocks:
            for el in block.iter():
                if el.tag in ("h1", "h2", "p", "table"):
                    self.seq += 1
                    el.set("id", f"block{self.seq}")
                if el.tag in ("th", "td"):
                    el.set("vertical-align", "top")
        if cmd == "append":
            self.body.extend(blocks)
        else:
            assert cmd == "block_replace"
            ids = [el.get("id") for el in self.body]
            start = ids.index(args[args.index("--start-block-id") + 1])
            end = ids.index(args[args.index("--end-block-id") + 1])
            self.body[start : end + 1] = blocks
        self.rev += 1
        return dict(
            result="partial_success" if self.partial else "success",
            warnings=[],
            document={"revision_id": self.rev},
        )

    def document(self, token):
        assert token == "homeDoc"
        return dict(
            content="".join(ET.tostring(el, encoding="unicode") for el in self.body),
            revision_id=self.rev,
            document_id=token,
            reference_map={"comments": self.comments},
        )


NOW = datetime(2026, 1, 2, 15, 4, 5, tzinfo=timezone.utc)
SNAP = HomeSnapshot(
    NOW,
    "双向",
    "完成",
    3,
    1,
    0,
    0,
    NOW,
    [HomeRow("甲<& / 2026", 2, 1, "https://example.feishu.cn/wiki/abc")],
)


def pub(w, snap=SNAP, init=False, expected=None):
    return publish_home(
        space_id="42",
        home_node_token="homeNode",
        allowlist=("甲<&",),
        snapshot=snap,
        wire=w,
        initialize=init,
        expected=expected,
    )


def test_append_preserves_static_and_uses_local_time_and_safe_link():
    w = FakeWire()
    result = pub(w, init=True)
    assert result["status"] == "initialized" and w.commands == ["append"]
    assert w.body[1].text == "原有说明"
    assert any("2026-01-02 23:04:05" in (e.text or "") for e in w.body)
    assert w.body[-2].find("./tbody/tr/td/p/a").attrib == {
        "href": "https://example.feishu.cn/wiki/abc"
    }
    assert w.body[-2].findtext("./tbody/tr/td/p/a") == "甲<& / 2026"
    assert pub(w, expected=result["managed"])["status"] == "unchanged"
    assert pub(w, init=True)["status"] == "unchanged" and len(w.commands) == 1
    w.body[1].text = "人工改动"
    w.body[3].text = "人工简介"
    w.rev += 1
    updated = pub(w, replace(SNAP, uploaded=4), expected=result["managed"])
    assert updated["status"] == "updated" and w.commands == ["append", "block_replace"]
    assert w.body[1].text == "人工改动" and w.body[3].text == "人工简介"


def test_incomplete_inventory_keeps_table_ids_and_count_time():
    w = FakeWire()
    result = pub(w, init=True)
    original = ET.tostring(w.body[-2])
    oldtime = w.body[-4].text
    next_run = replace(
        SNAP,
        completed_at=NOW.replace(day=3),
        rows=None,
        counted_at=None,
        inventory_error="private diagnostic",
    )
    pub(w, next_run, expected=result["managed"])
    assert ET.tostring(w.body[-2]) == original and w.body[-4].text == oldtime
    assert "private diagnostic" not in w.document("homeDoc")["content"]
    assert "本次目录盘点未完成" in w.document("homeDoc")["content"]


@pytest.mark.parametrize(
    "patch",
    [
        {"space_id": "43"},
        {"node_token": "other"},
        {"parent_node_token": "nested"},
        {"node_type": "shortcut"},
        {"obj_type": "sheet"},
        {"title": "普通文档"},
    ],
)
def test_wrong_target_is_never_touched(patch):
    w = FakeWire()
    w.node.update(patch)
    with pytest.raises(RemoteError):
        pub(w, init=True)
    assert not w.commands


@pytest.mark.parametrize(
    "mode", ["insert", "edit", "delete", "move", "partial-marker", "comments", "race"]
)
def test_conflict_or_broken_markers_never_write(mode):
    w = FakeWire()
    record = pub(w, init=True)["managed"]
    count = len(w.commands)
    if mode == "insert":
        w.body.insert(-2, ET.Element("p", id="extra"))
    if mode == "edit":
        w.body[-3].text = "人工备注"
    if mode == "delete":
        w.body = w.body[:2]
    if mode == "move":
        w.body.insert(
            next(
                i
                for i, e in enumerate(w.body)
                if e.attrib.get("id") == record["begin_id"]
            ),
            ET.Element("p", id="moved"),
        )
    if mode == "partial-marker":
        w.body.pop()
    if mode == "comments":
        w.comments = {"c1": {"data": "a comment"}}
    if mode == "race":
        w.race = True
    with pytest.raises(RemoteError):
        pub(w, replace(SNAP, pending=1), init=True, expected=record)
    assert len(w.commands) == count


def test_unknown_timestamp_and_empty_inventory():
    w = FakeWire()
    pub(w, replace(SNAP, completed_at=None, pending=3, rows=[]), init=True)
    content = w.document("homeDoc")["content"]
    assert (
        "暂无可验证记录" in content
        and "当前待核对：3 篇。" in content
        and "原生文档 0 篇" in content
        and "完整盘点时间" in content
    )


def test_no_implicit_append_and_no_blind_retry():
    w = FakeWire()
    with pytest.raises(RemoteError):
        pub(w)
    with pytest.raises(RemoteError):
        pub(w, replace(SNAP, rows=None), init=True)
    assert not w.commands
    w.partial = True
    with pytest.raises(RemoteError):
        pub(w, init=True)
    assert w.commands == ["append"]
    assert pub(w, init=True)["status"] == "unchanged" and w.commands == ["append"]
