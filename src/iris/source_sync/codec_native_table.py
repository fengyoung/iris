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
_HEADINGS = {f"h{i}" for i in range(1, 7)}


def is_native_table(table: ET.Element) -> bool:
    """Route tables that need layout or block-level cell content to this codec.

    A GFM pipe table can express a header row and inline cell text, nothing
    more. A cell that holds a heading (or any other block) only survives as the
    HTML projection.
    """
    if table.tag != "table":
        return False
    rich_cell = any(
        child.tag in _HEADINGS for cell in table.iter() if cell.tag in {"th", "td"}
        for child in cell
    )
    headerless = table.find(".//th") is None and (
        table.find("./tbody/tr/td") is not None or table.find("./tr/td") is not None
    )
    return rich_cell or headerless


def requires_native_layout(table: ET.Element) -> bool:
    """Keep approved extracted rich cells or unspecified col widths in HTML."""
    return table.tag == "table" and table.find("./colgroup") is not None and (
        any("width" not in c.attrib for c in table.findall("./colgroup/col"))
        or any(c.get("vertical-align") in {"middle", "bottom"} for c in table.iter("td"))
        or any(c.get("vertical-align") in {"middle", "bottom"} for c in table.iter("th"))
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
    if depth > 20:
        raise CodecError("原生表格内容嵌套过深")
    if el.tag == "cite":
        # Same allowlist as standalone Feishu document references; no href I/O.
        from .codec_rich import validate_doc_cite
        return validate_doc_cite(el, wire=wire)
    if el.tag not in _INLINE:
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


def _heading(el: ET.Element, wire: bool) -> ET.Element:
    attrs = _attrs(el, {"align"}, wire)
    if el.tag not in _HEADINGS:
        raise CodecError("原生表格单元格内的标题层级不受支持")
    if attrs.get("align") == "left":
        del attrs["align"]
    out = ET.Element(el.tag, attrs)
    out.text = el.text
    out.extend(list(_run(child, wire) for child in el))
    return out


def _cell(el: ET.Element, wire: bool) -> ET.Element:
    if el.tag not in {"th", "td"}:
        raise CodecError("原生表格需要 <th> 或 <td> 单元格")
    attrs = _attrs(el, {"vertical-align"}, wire)
    if attrs.get("vertical-align", "top") not in {"top", "middle", "bottom"}:
        raise CodecError("原生表格单元格布局或纵向对齐不支持")
    if attrs.get("vertical-align") == "top":
        del attrs["vertical-align"]
    out = ET.Element(el.tag, attrs)
    blocks = [child for child in el if child.tag == "p" or child.tag in _HEADINGS]
    if blocks:
        if len(blocks) != len(el) or (el.text or "").strip() or any(
            (child.tail or "").strip() for child in el
        ):
            raise CodecError("原生表格单元格混用了段落和行内内容")
        out.extend([_paragraph(b, wire) if b.tag == "p" else _heading(b, wire) for b in el])
    else:
        para = ET.SubElement(out, "p")
        para.text = el.text
        para.extend([_run(run, wire) for run in el])
    return out


def _colgroup(el: ET.Element, wire: bool) -> ET.Element:
    group = _container(el, "colgroup", wire)
    for col in el:
        attrs = _attrs(col, {"width"}, wire)
        if col.tag != "col" or len(col) or (col.text or "").strip() or (
            "width" in attrs and not re.fullmatch(r"[1-9][0-9]{0,4}", attrs["width"])
        ):
            raise CodecError("原生表格列宽必须为正整数（或未指定），不支持合并列")
        # Give unspecified export widths the same deterministic value as GFM;
        # otherwise Feishu derives widths and strict readback cannot verify them.
        attrs.setdefault("width", "120")
        ET.SubElement(group, "col", attrs)
    if not len(group):
        raise CodecError("原生表格没有列")
    return group


def _canonical_table(table: ET.Element, *, wire: bool) -> ET.Element:
    out = _container(table, "table", wire)
    if [el.tag for el in table] not in (["colgroup", "tbody"], ["colgroup", "thead", "tbody"]):
        raise CodecError("原生表格需要列定义和行组")
    columns = _colgroup(table[0], wire)
    out.append(columns)
    for group in list(table)[1:]:
        clone_group = _container(group, group.tag, wire)
        if not len(group) or (group.tag == "thead" and len(group) != 1):
            raise CodecError("原生表格需要数据行，并且至多一行表头")
        cell_tag = "th" if group.tag == "thead" else "td"
        for row in group:
            clone = _container(row, "tr", wire)
            if len(row) != len(columns) or any(cell.tag != cell_tag for cell in row):
                raise CodecError("原生表格各行必须与列定义及表头结构匹配")
            clone.extend([_cell(cell, wire) for cell in row])
            clone_group.append(clone)
        out.append(clone_group)
    return out


def native_table_markdown(table: ET.Element) -> str | None:
    if not is_native_table(table) and not requires_native_layout(table):
        return None
    # Keep one Markdown source line even inside nested list items. Numeric XML
    # entities preserve literal cell whitespace without affecting token boundaries.
    html = ET.tostring(_canonical_table(table, wire=True), encoding="unicode")
    # Only HTML void elements may be self-closing in a rendered Markdown page.
    html = re.sub(r"<(p|b|strong|em|i|del|s|span|code|cite)(\s+[^<>]*?)? />",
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
