"""Normalize narrowly defined Feishu Docx wire encodings before semantic checks."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from .codec_encode import FRONT_CAPTION
from .codec_local import CodecError


def _normalize_pre(pre: ET.Element) -> None:
    if pre.get("wrap") == "false":
        del pre.attrib["wrap"]  # Feishu's default for code blocks, not wrap=true.
    if pre.get("caption") == "\n":
        del pre.attrib["caption"]  # CLI serializes an absent caption as one newline.
    elif pre.get("lang") == "yaml" and pre.get("caption") == FRONT_CAPTION + "\n":
        pre.set("caption", FRONT_CAPTION)
    if len(pre) != 1 or pre[0].tag != "code" or not len(pre[0]):
        return
    code = pre[0]
    if any(br.tag != "br" or br.attrib or len(br) or br.text for br in code):
        raise CodecError("代码块仅支持无属性的空 br 换行节点")
    # Unlike normal inline runs, br inside pre/code denotes a literal newline.
    code.text = (code.text or "") + "".join("\n" + (br.tail or "") for br in code)
    del code[:]


def _ordinal(value: str) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]{0,7}", value):
        raise CodecError("飞书列表序号不是可保留的十进制整数")
    return int(value)


def _marker(n: int, depth: int) -> str:
    if depth in (1, 4):
        return f"{n}. "
    if depth == 2 and 1 <= n <= 26:
        return chr(ord("a") + n - 1) + ". "
    if depth == 3 and 1 <= n <= 3999:
        roman = ""
        for value, glyph in (
            (1000, "m"),
            (900, "cm"),
            (500, "d"),
            (400, "cd"),
            (100, "c"),
            (90, "xc"),
            (50, "l"),
            (40, "xl"),
            (10, "x"),
            (9, "ix"),
            (5, "v"),
            (4, "iv"),
            (1, "i"),
        ):
            count, n = divmod(n, value)
            roman += glyph * count
        return roman + ". "
    raise CodecError("未验证的飞书嵌套序号格式")


def _normalize_ol(ol: ET.Element, depth: int) -> None:
    if not len(ol) or not any(
        "seq" in li.attrib or "seq-marker" in li.attrib for li in ol
    ):
        return
    parent = ol.get("seq")
    first = ol[0].get("seq")
    # New wire form: the explicit starting ordinal lives on the first item.
    start = _ordinal(parent if parent is not None and parent != "auto" else first or "1")
    for index, li in enumerate(ol):
        if li.tag != "li":
            raise CodecError("有序列表的直接子节点不是 li")
        ordinal = str(start + index)
        marker = li.get("seq-marker")
        if li.get("seq", ordinal) != ordinal or (
            marker is not None and marker != _marker(start + index, depth)
        ):
            raise CodecError("飞书列表编号与实际顺序不一致，不能无损转换")
        li.attrib.pop("seq", None)
        li.attrib.pop("seq-marker", None)
    if start != 1:
        ol.set("seq", str(start))


def normalize_docx_defaults(root: ET.Element) -> None:
    for pre in root.iter("pre"):
        _normalize_pre(pre)
    # Each list owns its numbering. Depth must not be inferred from item ordinal.
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if node.tag in ("ul", "ol"):
            depth += 1
        if node.tag == "ol":
            _normalize_ol(node, depth)
        stack.extend((child, depth) for child in node)
