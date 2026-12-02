"""Synthetic Wiki inventories, with no subprocess or live service calls."""

from __future__ import annotations

import pytest

from iris.source_sync.home_inventory import collect_inventory
from iris.source_sync.remote_wire import RemoteError, Wire


class FakeWiki(Wire):
    def __init__(self):
        self.by_parent = {}
        self.bodies = {}
        self.lists = []
        self.reads = []
        self.denied = set()
        self.partial = set()

    def node(
        self,
        token,
        title,
        parent="",
        *,
        obj="docx",
        kind="origin",
        body="<title>test</title>",
    ):
        n = dict(
            node_token=token,
            title=title,
            parent_node_token=parent,
            obj_token="doc_" + token,
            obj_type=obj,
            node_type=kind,
            has_child=False,
            space_id="123",
        )
        for children in self.by_parent.values():
            for previous in children:
                if previous["node_token"] == parent:
                    previous["has_child"] = True
        self.by_parent.setdefault(parent, []).append(n)
        self.bodies["doc_" + token] = body
        return n

    def call(self, args, cwd=None):
        assert args[:2] == ["wiki", "+node-list"]
        assert "--page-all" in args and args[args.index("--page-limit") + 1] == "0"
        assert args[args.index("--space-id") + 1] == "123"
        t = (
            args[args.index("--parent-node-token") + 1]
            if "--parent-node-token" in args
            else ""
        )
        self.lists.append(t)
        if t in self.denied:
            raise RemoteError("permission_denied")
        return {"has_more": t in self.partial, "nodes": self.by_parent.get(t, [])}

    def document(self, token):
        self.reads.append(token)
        if token in self.denied:
            raise RemoteError("permission_denied")
        return {"content": self.bodies[token]}


def test_count_leaf_direct_and_empty_with_selective_body_reads():
    w = FakeWiki()
    w.node("outside", "Not selected", obj="folder")
    w.node("hidden", "Outside page", "outside")
    w.node("r", "Selected", body='<title>Selected</title><p align="left"/>')
    w.node("doc", "Native", "r")  # A blank leaf is still a real document.
    w.node("empty", "Empty year", "r", body="<title>Empty</title><p/>")
    w.node(
        "hybrid",
        "With notes",
        "r",
        body="<title>With notes</title><p>Not an empty folder</p>",
    )
    w.node("pure", "Folder", "hybrid", obj="folder")
    w.node("shortcut", "Reference", "pure", obj="sheet", kind="shortcut")
    w.node("home", "Renamed homepage", "pure")
    w.node("attachment", "Photo", "pure", obj="file")
    for typ in ("doc", "docx", "sheet", "bitable", "slides", "mindnote"):
        w.node("leaf_" + typ, typ, "pure", obj=typ)
    rows = collect_inventory(
        "123",
        ["Selected"],
        known_dirs={"Selected/Empty year"},
        homepage_node_token="home",
        wiki_base_url="https://example.feishu.cn/wiki/home",
        wire=w,
    )
    assert [(r.path, r.documents, r.shortcuts, r.is_leaf) for r in rows] == [
        ("Selected", 2, 0, False),
        ("Selected/Empty year", 0, 0, True),
        ("Selected/With notes/Folder", 6, 1, True),
    ]
    assert {r.node_token for r in rows} == {"r", "empty", "pure"}
    assert all(r.url == "https://example.feishu.cn/wiki/" + r.node_token for r in rows)
    assert set(w.reads) == {"doc_r", "doc_empty", "doc_hybrid"}
    assert set(w.lists) == {"", "r", "empty", "hybrid", "pure"}


def test_nested_allowlist_does_not_visit_sibling_or_fetch_ancestor_or_leaf_documents():
    w = FakeWiki()
    w.node("route", "Outer", body="<p>not authorized</p>")
    w.node("other", "Elsewhere", "route", obj="folder")
    w.node("r", "Inner", "route", body="<p>own body</p>")
    w.node("l", "Leaf", "r", obj="folder")
    w.node("d", "Doc", "l")
    rows = collect_inventory("123", ["Outer/Inner"], wire=w)
    assert [(r.path, r.documents, r.is_leaf, r.url) for r in rows] == [
        ("Outer/Inner", 1, False, ""),
        ("Outer/Inner/Leaf", 1, True, ""),
    ]
    assert w.reads == ["doc_r"] and "other" not in w.lists


@pytest.mark.parametrize(
    "failure",
    [
        "denied_dir",
        "denied_body",
        "truncated",
        "unknown_type",
        "unknown_kind",
        "wrong_parent",
        "wrong_space",
        "bad_bool",
        "missing",
        "invisible_children",
        "duplicate_token",
        "duplicate_name",
        "alias_root",
    ],
)
def test_incomplete_or_ambiguous_inventory_never_returns_partial_rows(failure):
    w = FakeWiki()
    r = w.node("r", "Selected", obj="folder")
    c = w.node("c", "Container", "r")
    leaf = w.node("l", "Document", "c")
    if failure == "denied_dir":
        w.denied.add("c")
    if failure == "denied_body":
        w.denied.add("doc_c")
    if failure == "truncated":
        w.partial.add("r")
    if failure == "unknown_type":
        leaf["obj_type"] = "unexpected"
    if failure == "unknown_kind":
        leaf["node_type"] = None
    if failure == "wrong_parent":
        leaf["parent_node_token"] = "r"
    if failure == "wrong_space":
        leaf["space_id"] = "456"
    if failure == "bad_bool":
        leaf["has_child"] = "false"
    if failure == "missing":
        r["title"] = "Other"
    if failure == "invisible_children":
        w.by_parent["c"] = []
    if failure == "duplicate_token":
        leaf["node_token"] = "r"
    if failure == "duplicate_name":
        w.node("q", "document", "c")
    if failure == "alias_root":
        r["node_type"] = "shortcut"
    with pytest.raises(RemoteError):
        collect_inventory("123", ["Selected"], wire=w)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.feishu.cn",
        "https://example.feishu.cn.evil.example",
        "https://victim@evil.example",
        "https://example.feishu.cn:8443",
        "https://example.feishu.cn/redirect/elsewhere",
    ],
)
def test_untrusted_base_does_not_become_published_link(url):
    w = FakeWiki()
    w.node("root", "Folder", obj="folder")
    (row,) = collect_inventory("123", ["Folder"], wiki_base_url=url, wire=w)
    assert row.documents == row.shortcuts == 0 and row.url == ""
