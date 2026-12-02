"""Lossless GFM column alignment ↔ documented Feishu cell paragraph alignment."""

from __future__ import annotations

import json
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


def _flatten_list_paragraphs(root: ET.Element) -> None:
    """Mirror the service's merge of <li> paragraph children into inline runs.

    Feishu stores a list item's continuation paragraphs as plain inline text
    joined without a separator, so a written document can never be read back in
    the paragraph form it was sent. All text and inline styling is preserved;
    only the extra line breaks inside a single list item are not. Comparison
    folds both sides into that stored form instead of rejecting the write.
    """
    for item in root.iter("li"):
        rebuilt: list[ET.Element] = []
        changed = False
        for child in list(item):
            if child.tag != "p":
                rebuilt.append(child)
                continue
            changed = True
            moved = list(child)
            if child.text:
                if rebuilt:
                    rebuilt[-1].tail = (rebuilt[-1].tail or "") + child.text
                elif item.text:
                    item.text += child.text
                else:
                    item.text = child.text
            for inline in moved:
                child.remove(inline)
            if moved and child.tail:
                moved[-1].tail = (moved[-1].tail or "") + child.tail
            elif child.tail:
                if rebuilt:
                    rebuilt[-1].tail = (rebuilt[-1].tail or "") + child.tail
                else:
                    item.text = (item.text or "") + child.tail
            rebuilt.extend(moved)
        if changed:
            item[:] = rebuilt


_STYLE_RUNS = frozenset({"b", "strong", "em", "i", "u", "del", "s", "span"})


def _merge_style_runs(root: ET.Element) -> None:
    """Fold adjacent same-style text runs the way the service stores them.

    Feishu merges neighbouring inline spans that carry identical styling into a
    single run, and the whitespace that separated them is not stored. Everything
    else is preserved: only childless runs with identical tag and attributes are
    folded, and a gap holding real text keeps them apart.
    """
    for parent in root.iter():
        merged: list[ET.Element] = []
        for child in list(parent):
            previous = merged[-1] if merged else None
            if (
                previous is not None
                and child.tag in _STYLE_RUNS
                and previous.tag == child.tag
                and previous.attrib == child.attrib
                and not len(previous)
                and not len(child)
                and not (previous.tail or "").strip()
            ):
                previous.text = (previous.text or "") + (child.text or "")
                previous.tail = child.tail
                continue
            merged.append(child)
        if len(merged) != len(parent):
            parent[:] = merged


def _normalize_wire_layout(root: ET.Element) -> None:
    """Feishu rewrites ratio precision and re-issues embedded object tokens."""
    for column in root.iter("column"):
        ratio = column.get("width-ratio")
        if ratio is not None:
            try:
                column.set("width-ratio", f"{float(ratio):.6f}")
            except ValueError as exc:
                raise CodecError("分栏宽度比例不是数字") from exc
    # A sheet embed is copied by the service, so its identifiers never survive.
    # Presence and order are still compared through the block itself.
    for sheet in root.iter("sheet"):
        sheet.attrib.clear()


_STYLE_TAGS = ("b", "em", "u", "del", "code")
_INLINE_PARENTS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "li")


def _char_styles(el: ET.Element) -> list[tuple[str, tuple[str, ...]]] | None:
    """Per-character styling, or None when the container holds real blocks."""
    out: list[tuple[str, tuple[str, ...]]] = []
    marks: list[str] = []

    def walk(node: ET.Element) -> bool:
        for ch in node.text or "":
            out.append((ch, tuple(marks)))
        for child in node:
            if child.tag == "br":
                out.append(("\n", tuple(marks)))
            elif child.tag == "span" and set(child.attrib) == {"text-color"}:
                marks.append("color:" + str(child.get("text-color")))
                ok = walk(child)
                marks.pop()
                if not ok:
                    return False
            elif child.tag in _STYLE_TAGS or child.tag in ("strong", "i", "s"):
                marks.append({"strong": "b", "i": "em", "s": "del"}.get(child.tag, child.tag))
                ok = walk(child)
                marks.pop()
                if not ok:
                    return False
            else:
                return False
            for ch in child.tail or "":
                out.append((ch, tuple(marks)))
        return True

    return out if walk(el) else None


def _canonicalize_inline(root: ET.Element) -> None:
    """Rewrite inline styling as text plus per-character style sets.

    Feishu re-nests spans and underline runs when it stores a paragraph (for
    example hoisting ``<u>`` outside a coloured span). The text and each
    character's styling stay identical, so comparison follows the styling
    rather than the element tree.
    """
    for el in list(root.iter()):
        if el.tag not in _INLINE_PARENTS or not (el.text or len(el)):
            continue
        style_chars = _char_styles(el)
        if style_chars is None:
            continue
        runs: list[list[str]] = []
        for ch, marks in style_chars:
            key = ",".join(sorted(marks))
            if runs and runs[-1][1] == key:
                runs[-1][0] += ch
            else:
                runs.append([ch, key])
        del el[:]
        el.text = json.dumps(runs, ensure_ascii=False)


def _drop_display_attrs(root: ET.Element) -> None:
    """Server-side display metadata is not part of the note's content."""
    for image in root.iter("img"):
        for attr in ("width", "height", "align", "name", "mime", "scale"):
            image.attrib.pop(attr, None)
        if isinstance(image.get("caption"), str):
            image.set("caption", image.get("caption", "").rstrip("\n"))
        if not image.get("caption"):
            image.attrib.pop("caption", None)
    for callout in root.iter("callout"):
        for attr in ("background-color", "border-color", "text-color"):
            value = callout.get(attr)
            if isinstance(value, str) and value.startswith("rgb("):
                del callout.attrib[attr]


def comparison_xml(xml: str) -> str:
    """Canonical emitted XML; Feishu may omit explicit default left in a cell."""
    if not any(tag in xml for tag in ("<table>", "<li>", "<b>", "<em>", "<grid>", "<sheet", "<column")):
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
    _flatten_list_paragraphs(root)
    _normalize_wire_layout(root)
    _merge_style_runs(root)
    _drop_display_attrs(root)
    _canonicalize_inline(root)
    return "".join(ET.tostring(el, encoding="unicode") for el in root)


def pipe_cell(value: str) -> str:
    """Keep cell breaks and boundary spaces on one GFM source line."""
    value = value.replace("  \n", "<br>")
    if "\n" in value or "\r" in value:
        raise CodecError("无法无损表示表格单元的换行")
    # The Markdown table parser trims whitespace before parsing inline tokens.
    # Entities restore the same literal spaces, including adjacent to a BR.
    left = len(value) - len(value.lstrip(" "))
    body = value[left:]
    right = len(body) - len(body.rstrip(" "))
    return "&#32;" * left + body.rstrip(" ") + "&#32;" * right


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
