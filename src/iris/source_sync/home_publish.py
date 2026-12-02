"""Publish a guarded, revision-checked dashboard inside an existing Wiki home Docx."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from .remote_wire import RemoteError, Wire, _rev, _token, xml_root

_BEGIN = "同步概览（Iris 自动维护）"
_END = "同步概览结束（Iris 自动维护）"
_STATS = "文档数量分布"
_TZ = ZoneInfo("Asia/Shanghai")
_WIKI_LINK = re.compile(
    r"https://[a-zA-Z0-9-]+\.(?:feishu\.cn|larksuite\.com)/wiki/[a-zA-Z0-9]+\Z"
)


@dataclass(frozen=True)
class HomeRow:
    path: str
    docs: int
    shortcuts: int
    url: str = ""


@dataclass(frozen=True)
class HomeSnapshot:
    completed_at: datetime | None
    direction: str
    outcome: str
    uploaded: int
    pulled: int
    skipped: int
    pending: int
    counted_at: datetime | None
    rows: Sequence[HomeRow] | None
    inventory_error: str = ""


def _stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise RemoteError("首页时间必须带时区")
    return value.astimezone(_TZ).strftime("%Y-%m-%d %H:%M:%S（北京时间 UTC+08:00）")


def _string(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value)
    ):
        raise RemoteError("首页输入含空值或无效控制字符")
    return value


def _count(value: int) -> str:
    if type(value) is not int or value < 0:
        raise RemoteError("首页统计值必须为非负整数")
    return str(value)


def _text(tag: str, text: str) -> ET.Element:
    el = ET.Element(tag)
    el.text = _string(text)
    return el


def _static() -> list[ET.Element]:
    return [
        _text("h1", "知识库简介"),
        _text(
            "p",
            "Iris-sync 收录 Obsidian SOURCE 中指定的工作资料，可在飞书中浏览、编辑和创建文档。",
        ),
        _text("h2", "适用范围"),
        _text(
            "p",
            "仅同步本机配置白名单内的目录及其后代。敏感文档和自动生成的索引不参与；无法保真转换的文档暂停处理。",
        ),
        _text("h2", "同步机制"),
        _text(
            "p",
            "首次从本地铺设，之后由 Mac 上的 Iris CLI 按变更方向增量同步，并非实时同步。两端同时修改保留双方版本，删除不自动传播。",
        ),
        _text(
            "p",
            "飞书快捷方式仅拉取可读、可导出的原文，不回写原件。含原生画板的文档拉取为图片快照，不反向覆盖画板。",
        ),
    ]


def _status(allowlist: Sequence[str], snapshot: HomeSnapshot) -> list[ET.Element]:
    result = [
        _text("h2", "当前同步目录"),
        _text("p", "、".join(_string(r) for r in allowlist)),
        _text("h2", "最近一次同步"),
    ]
    if snapshot.completed_at is None:
        result.append(_text("p", "最后同步完成时间：暂无可验证记录。"))
        result.append(_text("p", f"当前待核对：{_count(snapshot.pending)} 篇。"))
    else:
        result.extend(
            [
                _text("p", "最后同步完成时间：" + _stamp(snapshot.completed_at)),
                _text(
                    "p",
                    f"方向：{_string(snapshot.direction)}；结果：{_string(snapshot.outcome)}",
                ),
                _text(
                    "p",
                    f"上传 {_count(snapshot.uploaded)} 篇；拉取 {_count(snapshot.pulled)} 篇；"
                    f"跳过 {_count(snapshot.skipped)} 项；待核对 {_count(snapshot.pending)} 篇。",
                ),
            ]
        )
    if snapshot.inventory_error:
        # Operational errors can contain private paths or tokens. Never publish the exception.
        result.append(_text("p", "本次目录盘点未完成，以下保留上次完整统计。"))
    return result


def _stats(snapshot: HomeSnapshot) -> list[ET.Element]:
    if snapshot.rows is None or snapshot.counted_at is None:
        raise RemoteError("不能用不完整盘点初始化首页")
    rows = sorted(snapshot.rows, key=lambda row: row.path)
    docs = sum(int(_count(row.docs)) for row in rows)
    shortcuts = sum(int(_count(row.shortcuts)) for row in rows)
    result = [
        _text("h2", _STATS),
        _text("p", "完整盘点时间：" + _stamp(snapshot.counted_at)),
        _text(
            "p",
            f"原生文档 {docs} 篇；快捷方式 {shortcuts} 个。每篇只计入直属目录，不含首页与纯目录节点。",
        ),
    ]
    # Keep each table comfortably below service limits, even for larger installations.
    for i in range(0, len(rows), 20):
        table = ET.Element("table")
        cols = ET.SubElement(table, "colgroup")
        for width in (480, 120, 120):
            ET.SubElement(cols, "col", width=str(width))
        header = ET.SubElement(ET.SubElement(table, "thead"), "tr")
        for heading in ("目录", "原生文档", "快捷方式"):
            ET.SubElement(header, "th").append(_text("p", heading))
        body = ET.SubElement(table, "tbody")
        for item in rows[i : i + 20]:
            row = ET.SubElement(body, "tr")
            label = ET.SubElement(ET.SubElement(row, "td"), "p")
            if item.url:
                if not _WIKI_LINK.fullmatch(item.url):
                    raise RemoteError("目录链接不是飞书 Wiki 节点")
                label = ET.SubElement(label, "a", href=item.url)
            label.text = _string(item.path)
            for value in (item.docs, item.shortcuts):
                ET.SubElement(row, "td").append(_text("p", _count(value)))
        result.append(table)
    return result


def _xml(blocks: Sequence[ET.Element]) -> str:
    return "".join(ET.tostring(el, encoding="unicode") for el in blocks)


def _signature(el: ET.Element) -> tuple:
    # Server additions observed in --detail full. Unknown attributes and all
    # user content, URLs, table structure and order remain part of the hash.
    attrs = dict(el.attrib)
    attrs.pop("id", None)
    if el.tag in ("p", "h1", "h2") and attrs.get("align") == "left":
        attrs.pop("align")
    if el.tag in ("td", "th") and attrs.get("vertical-align") == "top":
        attrs.pop("vertical-align")
    if el.tag == "a" and attrs.get("type") == "url-preview":
        attrs.pop("type")
    return (
        el.tag,
        sorted(attrs.items()),
        el.text or "",
        [(_signature(child), child.tail or "") for child in el],
    )


def _hash(blocks: Sequence[ET.Element]) -> str:
    data = json.dumps(
        [_signature(el) for el in blocks], ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


@dataclass(frozen=True)
class _Region:
    start: int
    stop: int
    split: int
    managed: dict[str, str]


def _find(blocks: list[ET.Element]) -> _Region | None:
    # A nested, duplicate, altered or partial marker must not trigger another initialization.
    occurrences = [
        el for block in blocks for el in block.iter() if el.text in (_BEGIN, _END)
    ]
    if not occurrences:
        return None
    starts = [
        i
        for i, el in enumerate(blocks)
        if el.tag == "h1" and el.text == _BEGIN and not len(el)
    ]
    ends = [
        i
        for i, el in enumerate(blocks)
        if el.tag == "p" and el.text == _END and not len(el)
    ]
    if (
        len(occurrences) != 2
        or len(starts) != 1
        or len(ends) != 1
        or ends[0] <= starts[0] + 1
    ):
        raise RemoteError("首页受管边界丢失、移动或重复，未写入")
    start, stop = starts[0], ends[0]
    splits = [
        i
        for i in range(start + 1, stop)
        if blocks[i].tag == "h2" and blocks[i].text == _STATS
    ]
    if len(splits) != 1:
        raise RemoteError("首页统计章节不唯一，未写入")
    managed = {
        "begin_id": _token(blocks[start].get("id")),
        "end_id": _token(blocks[stop].get("id")),
        "previous_id": _token(blocks[start - 1].get("id")) if start else "",
        "fingerprint": _hash(blocks[start : stop + 1]),
    }
    return _Region(start, stop, splits[0], managed)


def _target(wire: Wire, space_id: str, home_node_token: str) -> str:
    node = wire.call(
        [
            "wiki",
            "+node-get",
            "--node-token",
            _token(home_node_token),
            "--space-id",
            _token(space_id),
        ]
    )
    if (
        node.get("space_id") != space_id
        or node.get("node_token") != home_node_token
        or node.get("node_type") != "origin"
        or node.get("obj_type") != "docx"
        or node.get("parent_node_token") != ""
        or node.get("title") != "首页"
    ):
        raise RemoteError("配置的目标不是指定空间的根级首页 Docx，未写入")
    return _token(node.get("obj_token"))


def _write(
    wire: Wire,
    token: str,
    revision: str,
    command: str,
    args: list[str],
    blocks: list[ET.Element],
) -> str:
    with TemporaryDirectory(prefix="iris-home-") as tmp:
        folder = Path(tmp)
        (folder / "section.xml").write_text(_xml(blocks), encoding="utf-8")
        result = wire.call(
            [
                "docs",
                "+update",
                "--doc",
                token,
                "--revision-id",
                revision,
                "--command",
                command,
                *args,
                "--doc-format",
                "xml",
                "--content",
                "@./section.xml",
            ],
            cwd=folder,
        )
    if result.get("result") != "success" or result.get("warnings"):
        raise RemoteError("首页可能仅部分写入，请人工复核，未重试")
    return _rev(result.get("document", {}).get("revision_id"))


def _select_range(first: ET.Element, last: ET.Element) -> list[str]:
    start, end = _token(first.get("id")), _token(last.get("id"))
    return (
        ["--block-id", start]
        if start == end
        else ["--start-block-id", start, "--end-block-id", end]
    )


def _untouched_template(blocks: list[ET.Element]) -> bool:
    """Only replace the exact, untouched stock Feishu landing-page template."""
    template = xml_root(
        '<blockquote><p>在首页你可以对空间进行说明，比如包含以下内容。</p></blockquote>'
        '<h1>🎯  愿景和目标</h1><blockquote><p>这里你可以描述知识空间建设的目标和意义，有利于团队成员理解目标并朝着目标努力。</p></blockquote>'
        '<h1>⛳️  知识空间简介</h1><blockquote><p>这里你可以介绍知识空间的主要内容和面向的成员群体。</p></blockquote>'
        '<h1>⭐️  常用文档和链接</h1><blockquote><p>这里你可以将需要关注的文档链接粘贴在此处，方便成员快速访问。</p></blockquote>'
        '<h1>💡  知识空间帮助</h1><blockquote><p>这里你可以添加知识库使用规范、操作流程、管理员联系方式等。</p></blockquote>'
        '<p/><p/>'
    )
    return bool(blocks and blocks[0].tag == 'title' and _hash(blocks[1:]) == _hash(list(template)))


def publish_home(
    *,
    space_id: str,
    home_node_token: str,
    allowlist: Sequence[str],
    snapshot: HomeSnapshot,
    initialize: bool = False,
    wire: Wire | None = None,
    expected: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Initialize only by explicit append; later replace the precise owned range using CAS."""
    wire = wire or Wire()
    token = _target(wire, space_id, home_node_token)
    doc = wire.document(token)
    rev = _rev(doc.get("revision_id"))
    before = list(xml_root(doc["content"]))
    region = _find(before)
    status = _status(allowlist, snapshot)
    if region is None:
        if not initialize or expected is not None:
            raise RemoteError("未找到已配对的首页受管区域，未写入")
        # A partial prior append may have lost both markers; do not duplicate the static intro.
        if any(el.text == _static()[0].text and el.tag == "h1" for el in before):
            raise RemoteError("首页已有同名简介但无受管标记，请人工复核")
        section = [*status, *_stats(snapshot)]
        appended = [*_static(), _text("h1", _BEGIN), *section, _text("p", _END)]
        if _untouched_template(before) and not doc.get('reference_map', {}).get('comments'):
            target_rev = _write(wire, token, rev, 'block_replace', _select_range(before[1], before[-1]), appended)
            predicted = before[:1] + appended
        else:
            target_rev = _write(wire, token, rev, "append", [], appended)
            predicted = before + appended
    else:
        old = before[region.start + 1 : region.stop]
        stale = snapshot.rows is None
        section = status + (
            before[region.split : region.stop] if stale else _stats(snapshot)
        )
        unchanged = _hash(section) == _hash(old)
        if expected and any(
            expected.get(k) != region.managed[k]
            for k in ("begin_id", "end_id", "previous_id")
        ):
            raise RemoteError("首页受管区域位置或边界与上次不符，未写入")
        if unchanged:
            return {"status": "unchanged", "revision": rev, "managed": region.managed}
        if (
            expected is None
            or expected.get("fingerprint") != region.managed["fingerprint"]
        ):
            raise RemoteError("首页受管区域已由他人编辑或缺少可信配对，未写入")
        if doc.get("reference_map", {}).get("comments"):
            raise RemoteError("首页含评论，替换受管块前需人工复核")
        stop = region.split if stale else region.stop
        replacement = status if stale else section
        args = _select_range(before[region.start + 1], before[stop - 1])
        target_rev = _write(wire, token, rev, "block_replace", args, replacement)
        predicted = before[: region.start + 1] + replacement + before[stop:]
    after = wire.document(token)
    blocks = list(xml_root(after["content"]))
    verified = _find(blocks)
    if (
        _rev(after.get("revision_id")) != target_rev
        or verified is None
        or _hash(blocks) != _hash(predicted)
    ):
        raise RemoteError("首页回读未确认完整，未重试或覆盖")
    return {
        "status": "initialized" if region is None else "updated",
        "revision": target_rev,
        "managed": verified.managed,
    }
