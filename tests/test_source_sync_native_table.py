"""Native headerless table round trips and input allowlist."""

import pytest
from xml.etree import ElementTree as ET

from iris.source_sync.codec import CodecError, Document, read_xml, validate_document, write_xml


TABLE = (
    '<table><colgroup><col width="100"/><col width="100"/><col width="100"/></colgroup>'
    '<tbody><tr><td><p>A &amp; B</p></td><td><p>第二列</p></td><td><p>&lt;script&gt;</p></td></tr>'
    '<tr><td><p>A2</p></td><td><p>B2</p></td><td><p>C2</p></td></tr></tbody></table>'
)


def no_io(*args):
    pytest.fail(f"Unexpected resource access: {args!r}")


def test_real_headerless_shape_roundtrips_without_promoting_header():
    doc = read_xml(TABLE, no_io)
    assert doc.markdown.startswith("<table><colgroup>")
    validate_document(doc)
    table = ET.fromstring(write_xml(doc, no_io))
    assert [col.attrib for col in table.findall("./colgroup/col")] == [{"width": "100"}] * 3
    assert table.find("./thead") is None
    assert [[cell.findtext("p") for cell in row] for row in table.findall("./tbody/tr")] == [
        ["A & B", "第二列", "<script>"], ["A2", "B2", "C2"],
    ]


def test_safe_empty_paragraphs_and_wire_default_attrs():
    wire = TABLE.replace('<table>', '<table id="remote">').replace(
        '<td><p>A2</p></td>', '<td vertical-align="top"><p id="p" align="left"/></td>',
    )
    doc = read_xml(wire, no_io)
    assert '<td><p></p></td>' in doc.markdown
    assert 'id=' not in doc.markdown and 'align=' not in doc.markdown
    validate_document(doc)


@pytest.mark.parametrize("source", [
    TABLE.replace('<table>', '<table id="not-local">'),
    TABLE.replace('<table>', '<table xmlns="urn:bogus">'),
    TABLE.replace('<td>', '<td onclick="alert(1)">', 1),
    TABLE.replace('<td>', '<td colspan="2">', 1),
    TABLE.replace('<p>A2</p>', '<p><img src="https://example.com/"/></p>'),
    TABLE.replace('<p>A2</p>', '<p><script>bad</script></p>'),
    TABLE.replace('<p>A2</p>', '<p><!-- hidden -->A2</p>'),
    TABLE.replace('<col width="100"/>', '<col width="100%"/>', 1),
    TABLE.replace('<col width="100"/>', '', 1),
    TABLE.replace('<td><p>A2</p></td>', ''),
    TABLE.replace('<p>B2</p>', '<div>B2</div>'),
    TABLE + '<hr/>',
])
def test_native_tables_do_not_allow_arbitrary_html_or_lossy_shapes(source):
    with pytest.raises(CodecError):
        write_xml(Document(source), no_io)


def test_fenced_and_escaped_native_tables_are_literal():
    fenced = write_xml(Document('```html\n' + TABLE + '\n```'), no_io)
    assert ET.fromstring(fenced).findtext('code') == TABLE
    escaped = write_xml(Document(r'\<table>is text'), no_io)
    assert ET.fromstring(escaped).text == '<table>is text'
