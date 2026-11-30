"""Safe Markdown HTML projection for native, headerless Feishu tables.

GFM pipe tables require a header and cannot represent explicit column widths.
This codec accepts only a small XML-shaped subset of rendered HTML. It never
opens a URL, executes markup or permits arbitrary attributes from Markdown.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from .codec_local import CodecError

_BLOCK_IDS = {"id", "block-id"}
_INLINE = {"b", "strong", "em", "i", "del", "s", "span", "code", "br"}


def is_native_table(table: ET.Element) -> bool:
    """Route actual headerless rows, not malformed GFM tables, to this codec."""
    return table.tag == "table" and table.find(".//th") is None and (
        table.find("./tbody/tr/td") is not None or table.find("./tr/td") is not None
    )


def _attrs(el: ET.Element, permitted: set[str], wire: bool) -> dict[str, str]:
    attrs = {k: v for k, v in el.attrib.items() if not (wire and k in _BLOCK_IDS)}
    if not attrs.keys() <= permitted:
        raise CodecError(f"原生表格 <{el.tag}> 含未支持的属性")
    return dict(sorted(attrs.items()))


def _container(el: ET.Element, tag: str, wire: bool) -> ET.Element:
    if el.tag != tag or (el.text or "").strip() or any((c.tail or "").strip() for c in el):
        raise CodecError(f"原生表格需要完整的 <{tag}> 结构")
    return ET.Element(tag, _attrs(el, set(), wire))


def _run(el: ET.Element, wire: bool, depth: int = 0) -> ET.Element:
    if depth > 20 or el.tag not in _INLINE:
        raise CodecError(f"原生表格不支持 <{el.tag}> 内容或嵌套")
    if el.tag in {"br", "code"} and (len(el) or (el.tag == "br" and el.text)):
        raise CodecError(f"原生表格 <{el.tag}> 内容不合法")
    out = ET.Element(el.tag, _attrs(el, set(), wire))
    out.text, out.tail = el.text, el.tail
    out.extend(list(_run(c, wire, depth + 1) for c in el))
    return out


def _paragraph(el: ET.Element, wire: bool) -> ET.Element:
    attrs = _attrs(el, {"align"}, wire)
    if el.tag != "p" or attrs.get("align", "left") not in {"left", "center", "right"}:
        raise CodecError("原生表格只支持普通段落及左/中/右对齐")
    if attrs.get("align") == "left":
        del attrs["align"]  # Feishu can omit this default on fetch.
    out = ET.Element("p", attrs)
    out.text = el.text
    out.extend(list(_run(c, wire) for c in el))
    return out


def _cell(el: ET.Element, wire: bool) -> ET.Element:
    if el.tag != "td" or (el.text or "").strip() or any((c.tail or "").strip() for c in el):
        raise CodecError("无表头原生表格的单元格必须为 <td> 段落容器")
    attrs = _attrs(el, {"vertical-align"}, wire)
    if attrs.get("vertical-align", "top") not in {"top", "middle", "bottom"} or not len(el):
        raise CodecError("原生表格单元格布局或纵向对齐不支持")
    if attrs.get("vertical-align") == "top":
        del attrs["vertical-align"]
    out = ET.Element("td", attrs)
    out.extend(list(_paragraph(p, wire) for p in el))
    return out


def _colgroup(el: ET.Element, wire: bool) -> ET.Element:
    group = _container(el, "colgroup", wire)
    for col in el:
        attrs = _attrs(col, {"width"}, wire)
        if col.tag != "col" or len(col) or (col.text or "").strip() or not re.fullmatch(
            r"[1-9][0-9]{0,4}", attrs.get("width", "")
        ):
            raise CodecError("原生表格的每列必须有明确的正整数列宽，不支持合并列")
        ET.SubElement(group, "col", attrs)
    if not len(group):
        raise CodecError("原生表格没有列")
    return group


def _canonical_table(table: ET.Element, *, wire: bool) -> ET.Element:
    out = _container(table, "table", wire)
    if len(table) != 2:
        raise CodecError("原生表格必须有明确的列宽和一个 <tbody>")
    columns = _colgroup(table[0], wire)
    body = _container(table[1], "tbody", wire)
    for row in table[1]:
        clone = _container(row, "tr", wire)
        if len(row) != len(columns):
            raise CodecError("原生表格各行必须与列宽定义匹配")
        clone.extend(list(_cell(cell, wire) for cell in row))
        body.append(clone)
    if not len(body):
        raise CodecError("原生表格没有数据行")
    out.extend((columns, body))
    return out


def native_table_markdown(table: ET.Element) -> str | None:
    if not is_native_table(table):
        return None
    # Keep one Markdown source line even inside nested list items. Numeric XML
    # entities preserve literal cell whitespace without affecting token boundaries.
    html = ET.tostring(_canonical_table(table, wire=True), encoding="unicode")
    # Only HTML void elements may be self-closing in a rendered Markdown page.
    html = re.sub(r"<(p|b|strong|em|i|del|s|span|code)(\s+[^<>]*?)? />",
                  lambda m: f"<{m[1]}{m[2] or ''}></{m[1]}>", html)
    return html.replace("\r", "&#13;").replace("\n", "&#10;")


def parse_native_table(raw: str) -> ET.Element:
    if re.search(r"<[!?]|\sxmlns(?::[\w.-]+)?\s*=", raw):
        raise CodecError("原生表格不允许注释、声明、指令或命名空间")
    try:
        table = ET.fromstring(raw.strip())
    except ET.ParseError as exc:
        raise CodecError("原生表格不是完整的安全 HTML") from exc
    return _canonical_table(table, wire=False)
