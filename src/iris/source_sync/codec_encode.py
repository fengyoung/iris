"""Explicit, fail-closed Markdown → Feishu XML projection (no network calls)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from hashlib import sha256
from pathlib import PurePosixPath
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from markdown_it.token import Token

from .codec_local import (
    CodecError,
    Document,
    MAX_TEXT,
    PREFIX,
    image_ext,
    parser,
    split_front,
)

from .codec_native_table import is_native_table
from .codec_table import open_cell_attrs, set_column_widths, wrap_cell

from .codec_rich import register_rich, rich_tokens

FRONT_CAPTION = "Obsidian frontmatter"


def safe_link(href: str) -> str:
    parts = urlsplit(href)
    if parts.scheme not in ("https", "http", "mailto") and not href.startswith("#"):
        raise CodecError("不支持附件、本地路径或此链接协议")
    if re.search(r"[\s\x00-\x1f<>\\]", href):
        raise CodecError("不支持的链接格式")
    return href


def _append_text(node: ET.Element, value: str) -> None:
    if len(node):
        node[-1].tail = (node[-1].tail or "") + value
    else:
        node.text = (node.text or "") + value


def _image(
    t: Token, doc: Document, image_src: Callable[[str, bytes], str]
) -> ET.Element:
    src = str(t.attrGet("src") or "")
    key = src.removeprefix(PREFIX)
    if not src.startswith(PREFIX) or key not in doc.images:
        raise CodecError("正文图片未解析（仅支持独占一行的本地 PNG/JPEG）")
    data = doc.images[key]
    image_ext(data)
    if sha256(data).hexdigest() != key:
        raise CodecError("图片摘要不匹配")
    path = image_src(key, data)
    if (
        not re.fullmatch("[A-Za-z0-9_./-]+", path)
        or PurePosixPath(path).is_absolute()
        or ".." in PurePosixPath(path).parts
    ):
        raise CodecError("非法暂存图片路径")
    if t.attrGet("title") or re.search(r"[\[\]\\\n]", t.content):
        raise CodecError("不支持的图片标题或说明")
    caption, sizing = split_caption(t.content)
    return ET.Element(
        "img",
        {
            "path": "@./" + path.removeprefix("./"),
            **({"caption": caption} if caption else {}),
            **sizing,
        },
    )


def split_caption(caption: str) -> tuple[str, dict[str, str]]:
    """Obsidian's alt|width[xheight] syntax retains display dimensions."""
    m = re.fullmatch(r"(.*)\|([1-9][0-9]{0,5})(?:x([1-9][0-9]{0,5}))?", caption)
    if not m:
        return caption, {}
    sizing = {"width": m[2]}
    if m[3]:
        sizing["height"] = m[3]
    return m[1], sizing


def _open(t: Token, stack: list[ET.Element]) -> None:
    if t.type == "link_open":
        if t.attrGet("title"):
            raise CodecError("无法无损转换链接标题")
        stack.append(
            ET.SubElement(stack[-1], "a", {"href": safe_link(str(t.attrGet("href")))})
        )
        return
    tag = {"strong": "b", "s": "del"}.get(t.tag, t.tag)
    if tag not in {
        "p",
        "b",
        "em",
        "del",
        "blockquote",
        "ul",
        "ol",
        "li",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
        *(f"h{i}" for i in range(1, 7)),
    }:
        raise CodecError(f"不支持的 Markdown 节点: {tag}")
    attrs = open_cell_attrs(t) if t.attrGet("style") is not None else {}
    if tag == "ol" and t.attrGet("start"):
        attrs["seq"] = str(t.attrGet("start"))
    stack.append(ET.SubElement(stack[-1], tag, attrs))


def _emit(
    tokens: Iterable[Token],
    node: ET.Element,
    doc: Document,
    stage: Callable[[str, bytes], str],
) -> None:
    stack = [node]
    for t in rich_tokens(tokens, lambda children, dest: _emit(children, dest, doc, stage)):
        if t.type == 'iris_rich':
            stack[-1].append(t.meta['node'])
        elif t.nesting > 0:
            _open(t, stack)
        elif t.nesting < 0:
            stack.pop()
        elif t.type == "inline":
            _emit(t.children or (), stack[-1], doc, stage)
        elif t.type == "text":
            if "![[" in t.content or "![" in t.content:
                raise CodecError("无法安全转换图片引用")
            _append_text(stack[-1], t.content)
        elif t.type in ("softbreak", "hardbreak") or (
            t.type == "html_inline" and t.content.lower() in ("<br>", "<br/>", "<br />")
        ):
            ET.SubElement(stack[-1], "br")
        elif t.type == "image":
            stack[-1].append(_image(t, doc, stage))
        elif t.type == "code_inline":
            ET.SubElement(stack[-1], "code").text = t.content
        elif t.type in ("fence", "code_block"):
            code = ET.SubElement(
                stack[-1], "pre", {"lang": t.info.strip()} if t.info.strip() else {}
            )
            ET.SubElement(code, "code").text = t.content.removesuffix("\n")
        elif t.type == "html_block" and t.content.strip() == "<p></p>":
            ET.SubElement(stack[-1], "p")
        elif t.type == "hr":
            ET.SubElement(stack[-1], "hr")
        else:
            raise CodecError(f"不支持的 Markdown 内容: {t.type}")


def _paragraph_parts(child: ET.Element) -> list[ET.Element]:
    """Split an image on its own source line into a real, in-position block."""
    parts: list[ET.Element] = []
    run = ET.Element("p")
    run.text = child.text
    elements = list(child)
    for index, el in enumerate(elements):
        prev = elements[index - 1] if index else None
        following = elements[index + 1] if index + 1 < len(elements) else None
        if el.tag == "img":
            if (
                (prev is not None and prev.tag != "br")
                or (index == 0 and child.text)
                or el.tail
                or (following is not None and following.tag != "br")
            ):
                raise CodecError("飞书图片是块，无法无损表示行内嵌图")
            if len(run) or run.text:
                parts.append(run)
            parts.append(el)
            run = ET.Element("p")
        elif el.tag == "br" and (
            prev is not None
            and prev.tag == "img"
            or following is not None
            and following.tag == "img"
        ):
            _append_text(run, el.tail or "")
        else:
            run.append(el)
    if len(run) or run.text:
        parts.append(run)
    return parts


def _normalize(node: ET.Element) -> None:
    if node.tag == "table" and is_native_table(node):
        return  # Already validated and projected by codec_native_table.
    # Traverse backwards so replacing a paragraph by several blocks does not
    # invalidate siblings' indices. The document order itself is unchanged.
    for i, child in reversed(list(enumerate(node))):
        _normalize(child)
        if node.tag == "li" and child.tag == "p" and len(child) == 1 and child[0].tag == "img" and not child.text and not child[0].tail:
            node[i] = child[0]
        elif node.tag == "li" and child.tag == "p":
            if i != 0 or any(other.tag not in ("ul", "ol", "img", "table") for other in list(node)[1:]):
                raise CodecError("暂不支持多段落列表项")
            node.text = child.text
            node.remove(child)
            for j, el in enumerate(list(child)):
                node.insert(j, el)
        elif child.tag == "p" and any(el.tag == "img" for el in child):
            # Feishu body images are blocks, not inline runs. A paragraph may
            # contain text then a standalone embed without a blank separator.
            if node.tag not in ("root", "blockquote"):
                raise CodecError("不支持列表或表格内的图片")
            node[i : i + 1] = _paragraph_parts(child)
    if node.tag == "table":
        set_column_widths(node)
    if node.tag == "ol" and len(node) and "seq" in node.attrib:
        # The live DocxXML writer expects a starting number on the first item;
        # seq on <ol> is discarded by the service with a degradation warning.
        node[0].set("seq", node.attrib.pop("seq"))
    if node.tag in ("th", "td"):
        wrap_cell(node)


def write_xml(doc: Document, image_src: Callable[[str, bytes], str]) -> str:
    text = doc.markdown
    if len(text.encode()) > MAX_TEXT or re.search(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", text
    ):
        raise CodecError("文档过大或含不支持的控制字符")
    root = ET.Element("root")
    front, body = split_front(text)
    if front:
        ET.SubElement(
            ET.SubElement(root, "pre", lang="yaml", caption=FRONT_CAPTION), "code"
        ).text = front
    md = parser()
    register_rich(md)
    env: dict = {}
    tokens = md.parse(body, env)
    if env.get("references"):
        raise CodecError("暂不支持引用定义；避免遗漏未引用的正文或附件")
    lines = body.splitlines()
    for t in tokens:
        if t.type == "table_open" and t.map:
            start, end = t.map
            widths = set()
            for line in lines[start:end]:
                trimmed = line.strip().removeprefix("|")
                if trimmed.endswith("|") and not trimmed.endswith("\\|"):
                    trimmed = trimmed[:-1]
                widths.add(len(re.split(r"(?<!\\)\|", trimmed)))
            if len(widths) != 1:
                raise CodecError("表格各行列数不一致，拒绝截断或补齐")
    _emit(tokens, root, doc, image_src)
    _normalize(root)
    return "".join(ET.tostring(n, encoding="unicode") for n in root)


def canonical_xml(doc: Document) -> str:
    return write_xml(doc, lambda key, data: key + image_ext(data))
