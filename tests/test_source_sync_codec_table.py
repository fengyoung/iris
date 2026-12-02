"""GFM columns ↔ Feishu cell paragraphs; preserve values, reject lossy layouts."""

from xml.etree import ElementTree as ET

import pytest

from iris.source_sync.codec import (
    CodecError,
    Document,
    read_xml,
    validate_document,
    write_xml,
)
from iris.source_sync.codec_table import comparison_xml


def encoded(md):
    return write_xml(Document(md), lambda *_: pytest.fail("unexpected image"))


def decoded(xml):
    return read_xml(xml, lambda _: pytest.fail("unexpected download")).markdown


SAMPLE = "| A | B | C | D |\n| :--- | :---: | ---: | --- |\n| α | **β** | γ | δ |\n"


def test_four_column_alignment_roundtrip_and_multi_table_isolation():
    md = SAMPLE + "\n| X | Y |\n| --- | --- |\n| x | y |\n"
    validate_document(Document(md))
    xml = encoded(md)
    root = ET.fromstring("<root>" + xml + "</root>")
    first, second = root.findall("table")
    for table, aligns in [
        (first, ["left", "center", "right", None]),
        (second, [None, None]),
    ]:
        assert [c.get("width") for c in table.findall("colgroup/col")] == ["120"] * len(
            aligns
        )
        for row in table.findall(".//tr"):
            assert [c[0].get("align") for c in row] == aligns
            assert all("align" not in c.attrib for c in row)
    back = decoded(xml)
    assert "| :--- | :---: | ---: | --- |" in back and "| --- | --- |" in back
    assert encoded(back) == xml


def test_fetch_full_server_defaults_only():
    root = ET.fromstring(encoded(SAMPLE))
    for row in root.findall(".//tr"):
        for cell in row:
            cell.set("vertical-align", "top")
            cell[0].set("id", "placeholder")
            if cell[0].get("align") == "left":
                del cell[0].attrib["align"]
    back = decoded(ET.tostring(root, encoding="unicode"))
    assert "| --- | :---: | ---: | --- |" in back
    assert comparison_xml(encoded(back)) == comparison_xml(encoded(SAMPLE))
    assert comparison_xml(encoded(SAMPLE.replace(":---:", "---:"))) != comparison_xml(
        encoded(SAMPLE)
    )


def test_same_column_left_and_default_match_but_center_is_not_default():
    root = ET.fromstring(encoded(SAMPLE))
    del root.find("tbody/tr/td/p").attrib["align"]
    assert ":--- | :---:" in decoded(ET.tostring(root, encoding="unicode"))
    del root.findall("tbody/tr/td/p")[1].attrib["align"]
    with pytest.raises(CodecError, match="对齐设置不同"):
        decoded(ET.tostring(root, encoding="unicode"))


@pytest.mark.parametrize(
    "path,key,value",
    [
        ("colgroup/col", "width", "119"),
        ("colgroup", "foo", "x"),
        ("colgroup/col", "span", "2"),
        ("thead/tr/th", "vertical-align", "diagonal"),
        ("tbody/tr/td", "background-color", "yellow"),
        ("thead/tr/th", "align", "center"),
        ("thead/tr/th/p", "align", "justify"),
        ("tbody/tr/td/p", "align", "right"),
        ("thead/tr/th/p", "style", "text-align:center"),
    ],
)
def test_custom_width_mixed_or_unknown_style_fail_closed(path, key, value):
    root = ET.fromstring(encoded(SAMPLE))
    root.find(path).set(key, value)
    with pytest.raises(CodecError):
        decoded(ET.tostring(root, encoding="unicode"))
