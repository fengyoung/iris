"""Explicit, fail-closed Markdown → Feishu XML projection (no network calls)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from hashlib import sha256
from html import unescape as html_unescape
from pathlib import PurePosixPath
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from markdown_it.token import Token

from iris.core.exceptions import SensitiveDocumentError
from iris.wiki._sensitive import is_sensitive_title

from .codec_local import (
    CodecError,
    Document,
    MAX_TEXT,
    PREFIX,
    image_ext,
    parser,
    split_front,
)

from .codec_table import open_cell_attrs, set_column_widths, wrap_cell

from .codec_rich import register_rich, rich_tokens

FRONT_CAPTION = "Obsidian frontmatter"
# Feishu stores a concrete colour, not the Markdown token. Only values verified
# by a live write-and-read-back are mapped; anything else fails closed.
VERIFIED_TEXT_COLORS = {
    "red": "rgb(216,57,49)",
    "orange": "rgb(222,120,2)",
    "yellow": "rgb(220,155,4)",
    "green": "rgb(46,161,33)",
    "blue": "rgb(36,91,219)",
    "purple": "rgb(100,37,208)",
    "gray": "rgb(143,149,158)",
}
# Exported notes carry concrete hex colours that came from these palette entries.
VERIFIED_HEX_COLORS = {
    "#11aaff": "blue", "11aaff": "blue", "#0099ff": "blue", "0099ff": "blue",
    "#229922": "green", "229922": "green",
}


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


def _grid(raw: str, stack: list[ET.Element], doc: Document,
          stage: Callable[[str, bytes], str]) -> None:
    """Split a two-column export into a native Feishu grid of equal widths."""
    match = re.fullmatch(r"<grid>([\s\S]*)</grid>", raw.strip())
    if match is None:
        raise CodecError("分栏结构不是完整的 <grid>")
    columns = re.findall(
        r'<column\s+width-ratio\s*=\s*"([0-9]+(?:\.[0-9]+)?)"\s*>([\s\S]*?)</column>',
        match[1],
    )
    leftover = re.sub(
        r'<column\s+width-ratio\s*=\s*"[0-9]+(?:\.[0-9]+)?"\s*>[\s\S]*?</column>',
        "", match[1],
    ).strip()
    if not columns or leftover:
        raise CodecError("分栏只支持若干 <column> 与其中的 Markdown 正文")
    grid = ET.SubElement(stack[-1], "grid")
    for ratio, body in columns:
        if not 0 < float(ratio) < 1:
            raise CodecError("分栏宽度比例超出范围")
        column = ET.SubElement(grid, "column", {"width-ratio": ratio})
        md = parser()
        register_rich(md)
        env: dict = {}
        tokens = md.parse(body.replace("<!--iris-blank-->", "").strip("\n"), env)
        if env.get("references"):
            raise CodecError("分栏中不能丢弃 Markdown 引用定义")
        _emit(tokens, column, doc, stage)
        _normalize(column)


def _html(token: Token, stack: list[ET.Element]) -> None:
    """Project the narrow set of exporter HTML that has a Feishu equivalent."""
    raw = token.content.strip()
    if raw == "<p></p>":
        ET.SubElement(stack[-1], "p")
        return
    title = re.fullmatch(r"<title>([^<>\n]+)</title>", raw)
    if title:
        # Legacy exports embedded their title in the body. Keep that text as a
        # heading; the actual Feishu title remains the filename stem.
        text = html_unescape(title[1]).strip()
        if is_sensitive_title(text):
            raise SensitiveDocumentError("旧版导出标题命中敏感文档规则，禁止同步")
        ET.SubElement(stack[-1], "h1").text = text
        return
    if raw == "<u>":
        stack.append(ET.SubElement(stack[-1], "u"))
        return
    if raw == "</u>":
        if stack[-1].tag != "u":
            raise CodecError("下划线闭合标签没有对应的起始标签")
        stack.pop()
        return
    inline_context = stack[0].tag != "root"
    if re.fullmatch(r'<readonly-block(?:\s[^<>]*)?>', raw):
        # An opaque third-party placeholder has no content to carry over. Inside
        # a paragraph there is nothing to add; as a block it keeps its space.
        if not inline_context:
            ET.SubElement(stack[-1], "p")
        return
    if raw == "</readonly-block>":
        return  # Paired with the placeholder above; it holds no content.
    if raw == "</br>":
        # A standalone closing break is used as a visual spacer; inside a
        # paragraph that is a line break, as a block an empty paragraph.
        ET.SubElement(stack[-1], "br" if inline_context else "p")
        return
    font = re.fullmatch(
        r'<font\s+color\s*=\s*"?\s*(#?[0-9a-fA-F]{6}|red|orange|yellow|green|blue|purple|gray)\s*"?\s*>',
        raw,
    )
    if font:
        # Feishu resolves the named token to a concrete RGB value and stores
        # that; only values verified live round-trip exactly.
        name = font[1].lower()
        name = VERIFIED_HEX_COLORS.get(name, name)
        value = VERIFIED_TEXT_COLORS.get(name)
        if value is None:
            raise CodecError("未验证的文字颜色，不能保证往返一致")
        stack.append(ET.SubElement(stack[-1], "span", {"text-color": value}))
        return
    if raw == "</font>":
        if stack[-1].tag != "span" or "text-color" not in stack[-1].attrib:
            raise CodecError("字体颜色闭合标签没有对应的起始标签")
        stack.pop()
        return
    if raw.startswith("<sheet ") and (raw.endswith("/>") or raw.endswith(">")):
        attrs = dict(re.findall(r'([a-z-]+)\s*=\s*"([^"<>]*)"', raw))
        if set(attrs) != {"sheet-id", "token"} or any(
            not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v) for v in attrs.values()
        ):
            raise CodecError("嵌入表格参数不安全或不受支持")
        ET.SubElement(stack[-1], "sheet", attrs)
        return
    if raw == "</sheet>":
        return  # The block itself carries the identifiers; the close tag adds nothing.
    match = re.match(r"</?([a-zA-Z][a-zA-Z0-9-]*)\b", raw)
    tag_detail = f" <{match[1]}>" if match else ""
    raise CodecError(f"不支持的 Markdown 内容: {token.type}{tag_detail}")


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
        elif t.type == "html_block" and t.content.strip().startswith("<grid>"):
            _grid(t.content, stack, doc, stage)
        elif t.type in ("html_inline", "html_block"):
            _html(t, stack)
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
    if node.tag == "table" and node.find("./colgroup") is not None:
        return  # Already validated and projected by codec_native_table.
    # Traverse backwards so replacing a paragraph by several blocks does not
    # invalidate siblings' indices. The document order itself is unchanged.
    for i, child in reversed(list(enumerate(node))):
        _normalize(child)
        if node.tag == "li" and child.tag == "p" and len(child) == 1 and child[0].tag == "img" and not child.text and not child[0].tail:
            node[i] = child[0]
        elif node.tag == "li" and child.tag == "p":
            # Feishu stores the label as inline runs and continuation
            # paragraphs as children of the same list item.
            if i == 0 and (child.text or len(child)):
                node.text = child.text
                node.remove(child)
                for j, el in enumerate(list(child)):
                    node.insert(j, el)
        elif child.tag == "p" and any(el.tag == "sheet" for el in child):
            # The service hoists an embedded sheet out of a paragraph.
            if (child.text or "").strip() or len(child) != 1 or child[0].tag != "sheet":
                raise CodecError("嵌入表格不能与行内文字混排")
            node[i] = child[0]
        elif child.tag == "p" and any(el.tag == "img" for el in child):
            # Feishu body images are blocks, not inline runs. A paragraph may
            # contain text then a standalone embed without a blank separator.
            if node.tag not in ("root", "blockquote", "column"):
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
