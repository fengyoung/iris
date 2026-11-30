"""Lossless GFM column alignment ↔ documented Feishu cell paragraph alignment."""

from __future__ import annotations

from xml.etree import ElementTree as ET

from markdown_it.token import Token

from .codec_local import CodecError


_MARKERS = {None: "---", "left": ":---", "center": ":---:", "right": "---:"}
_STYLES = {
    f"text-align:{direction}": direction for direction in ("left", "center", "right")
}


def open_cell_attrs(token: Token) -> dict[str, str]:
    """Only accept markdown-it's table plugin's own style, not arbitrary CSS."""
    if token.tag not in ("th", "td") or set(token.attrs) != {"style"}:
        raise CodecError("不支持的 Markdown 样式属性")
    direction = _STYLES.get(str(token.attrGet("style")))
    if direction is None:
        raise CodecError("未知的表格对齐样式")
    # Intermediate only; wrap_cell moves align onto the documented <p>.
    return {"align": direction}


def wrap_cell(cell: ET.Element) -> None:
    direction = cell.attrib.pop("align", None)
    p = ET.Element("p", {"align": direction} if direction is not None else {})
    p.text, cell.text = cell.text, None
    p.extend(list(cell))
    cell[:] = [p]


def set_column_widths(table: ET.Element) -> None:
    """Explicit widths avoid guessing content-dependent defaults on readback."""
    header = table.find("./thead/tr")
    if header is not None and len(header):
        columns = ET.Element("colgroup")
        for _ in header:
            ET.SubElement(columns, "col", width="120")
        table.insert(0, columns)


def normalize_wire_defaults(table: ET.Element) -> None:
    """Only erase CLI-observed defaults that Iris can regenerate on write.

    A custom width/group attribute, merged cell or non-default vertical alignment
    is not representable in a GFM table and must still fail the normal decoder.
    """
    header = table.find("./thead/tr")
    if header is None:
        header = table.find("./tr")
    if len(table) and table[0].tag == "colgroup" and header is not None:
        group = table[0]
        if (
            len(group) == len(header) > 0
            and not group.attrib
            and not (group.text or "").strip()
            and not (group.tail or "").strip()
            and all(
                col.tag == "col"
                and not len(col)
                and col.attrib == {"width": "120"}
                and not (col.text or "").strip()
                and not (col.tail or "").strip()
                for col in group
            )
        ):
            table.remove(group)
    for row in [
        *table.findall("./thead/tr"),
        *table.findall("./tbody/tr"),
        *table.findall("./tr"),
    ]:
        for cell in row:
            if cell.tag in ("th", "td") and cell.get("vertical-align") == "top":
                del cell.attrib["vertical-align"]


def comparison_xml(xml: str) -> str:
    """Canonical emitted XML; Feishu may omit explicit default left in a cell."""
    if "<table>" not in xml or 'align="left"' not in xml:
        return xml
    root = ET.fromstring("<root>" + xml + "</root>")
    for table in root.iter("table"):
        for row in table.iter("tr"):
            for cell in row:
                if (
                    len(cell) == 1
                    and cell[0].tag == "p"
                    and cell[0].get("align") == "left"
                ):
                    del cell[0].attrib["align"]
    return "".join(ET.tostring(el, encoding="unicode") for el in root)


def delimiter_row(table: ET.Element, width: int) -> list[str]:
    """Element shapes/attrs were checked by table_row; check actual values too."""
    expected: list[str | None] | None = None
    for group in table:
        for row in [group] if group.tag == "tr" else group:
            directions = [
                cell[0].get("align") if len(cell) == 1 and cell[0].tag == "p" else None
                for cell in row
            ]
            if len(directions) != width or any(a not in _MARKERS for a in directions):
                raise CodecError("表格列数或水平对齐值不受支持")
            if expected is None:
                expected = directions
            else:
                for i, direction in enumerate(directions):
                    if direction != expected[i]:
                        if {direction, expected[i]} <= {None, "left"}:
                            expected[i] = (
                                "left"  # same semantic layout, preserve explicit marker
                            )
                        else:
                            raise CodecError(
                                "同一列各行的对齐设置不同，不能无损转换成 Markdown"
                            )
    if expected is None:
        raise CodecError("空表格没有列定义")
    return [_MARKERS[a] for a in expected]
