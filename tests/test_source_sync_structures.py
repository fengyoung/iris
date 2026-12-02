"""Structural roundtrips for formerly blocked SOURCE notes (synthetic fixtures)."""

from xml.etree import ElementTree as ET

import pytest

from iris.source_sync.codec import CodecError, Document, read_xml, validate_document, write_xml


def no_io(*args):
    pytest.fail("unexpected resource access")


def test_gfm_cell_breaks_and_edge_spaces_round_trip():
    md = "| Foo | Bar |\n| --- | --- |\n| &#32;A <br>B&#32; | **C**<br><br> |\n"
    xml = write_xml(Document(md), no_io)
    local = read_xml(xml, no_io)
    assert "&#32;A <br>B&#32;" in local.markdown
    assert write_xml(local, no_io) == xml


def test_list_continuation_paragraphs_remain_in_one_list_item():
    md = "1. First\n\n   **Continuation**\n\n   - Nested\n\n   Last\n\n2. Second\n"
    xml = write_xml(Document(md), no_io)
    row = ET.fromstring(xml).find("li")
    assert row is not None and row.text == "First"
    assert [el.tag for el in row] == ["p", "ul", "p"]
    assert row[0].findtext("b") == "Continuation"
    assert write_xml(read_xml(xml, no_io), no_io) == xml


def test_legacy_table_with_cite_and_header_retains_structure():
    md = ('<table><colgroup><col /></colgroup><thead><tr><th>Header</th></tr></thead>'
          '<tbody><tr><td vertical-align="middle">Before <cite type="doc" doc-id="ExampleToken" '
          'file-type="wiki" title="Example"/> after<br/>Next</td></tr></tbody></table>')
    doc = Document(md)
    validate_document(doc)
    xml = write_xml(doc, no_io)
    root = ET.fromstring(xml)
    assert root.findtext("thead/tr/th/p") == "Header"
    assert root.find("colgroup/col").get("width") == "120"
    assert root.find("tbody/tr/td").get("vertical-align") == "middle"
    assert root.find("tbody/tr/td/p/cite").tail == " after"
    assert write_xml(read_xml(xml, no_io), no_io) == xml
    with pytest.raises(CodecError):
        write_xml(Document(md.replace('<cite type=', '<cite href="file:///etc/hosts" type=')), no_io)


def test_service_merges_adjacent_same_style_runs_and_drops_the_gap_space():
    """Feishu folds neighbouring same-style spans into one run.

    The visible emphasis and all remaining text are unchanged; only the space
    that separated two bold runs is not stored. Comparison must accept that
    normalization instead of treating a successful write as lost.
    """
    from iris.source_sync.codec import equivalent

    sent = Document("**老化与拆机：** **6 个中心仓** 其余说明\n")
    stored = Document("**老化与拆机：6 个中心仓** 其余说明\n")
    assert equivalent(sent, stored)
    # Real content between the runs must still keep them apart.
    assert not equivalent(Document("**甲**说明**乙**\n"), Document("**甲乙**\n"))


def test_service_merges_list_continuation_paragraphs_into_inline_runs():
    """A list item's continuation paragraph arrives as inline text, not <p>."""
    from iris.source_sync.codec import equivalent

    sent = Document("1. 标题\n\n   续段内容\n\n2. 第二项\n")
    stored = Document("1. 标题续段内容\n\n2. 第二项\n")
    assert equivalent(sent, stored)


def test_heading_inside_table_cell_uses_the_html_projection():
    """GFM cannot express a heading in a cell; the HTML form must round-trip."""
    md = ('<table><colgroup><col width="120"/></colgroup><thead><tr>'
          '<th><h5>O1</h5></th></tr></thead><tbody><tr><td><p>KR1</p></td></tr></tbody></table>')
    doc = Document(md)
    validate_document(doc)
    xml = write_xml(doc, no_io)
    assert "<h5>O1</h5>" in xml
    assert write_xml(read_xml(xml, no_io), no_io) == xml


def test_grid_and_placeholder_blocks_survive_projection():
    md = ("说明段落\n\n"
          "<grid>\n<column width-ratio=\"0.5\">\n左\n</column>\n"
          "<column width-ratio=\"0.5\">\n右\n</column>\n</grid>\n\n"
          "<readonly-block type=\"isv\"></readonly-block>\n")
    doc = Document(md)
    validate_document(doc)
    xml = write_xml(doc, no_io)
    assert "<grid>" in xml and 'width-ratio="0.5"' in xml
    assert write_xml(read_xml(xml, no_io), no_io) == xml
