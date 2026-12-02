"""Offline regressions based on the pilot structure; fixtures contain no live tokens."""

from xml.etree import ElementTree as ET

import pytest

from iris.source_sync.codec import (
    CodecError,
    Document,
    equivalent,
    read_xml,
    validate_document,
    write_xml,
)


CITE = (
    '<cite doc-id="abcXYZ123" file-type="file" title="A &amp; B.pdf" type="doc"></cite>'
)
SECOND = CITE.replace("abcXYZ123", "other987").replace(
    'file-type="file"', 'file-type="wiki"'
)


def no_io(*_):
    pytest.fail("a reference must never trigger I/O")


def test_native_pilot_shapes_keep_order_targets_and_style():
    md = (
        f'<callout emoji="📚"><p>{CITE}</p><p>{SECOND}</p></callout>\n\n'
        f'### 中文标题**{SECOND}**\n\n<callout emoji="📌">\n**翻讲提示：**下一步\n</callout>\n'
    )
    doc = Document(md)
    validate_document(doc)
    xml = write_xml(doc, no_io)
    root = ET.fromstring("<root>" + xml + "</root>")
    assert [el.tag for el in root] == ["callout", "h3", "callout"]
    assert [call.get("emoji") for call in root.findall("callout")] == ["📚", "📌"]
    assert [el.attrib for el in root.iter("cite")] == [
        ET.fromstring(t).attrib for t in (CITE, SECOND, SECOND)
    ]
    assert root.find("h3/b/cite") is not None and root.find("h3").text == "中文标题"
    assert root.findall("callout")[1].find("p/b").text == "翻讲提示："
    result = read_xml(xml, no_io)
    assert equivalent(doc, result)


def test_verified_default_palette_reencodes_without_overwriting_custom_colors():
    xml = (
        '<callout id="block1" border-color="rgb(255,186,107)" background-color="rgb(255,245,235)" emoji="📚">\n'
        f'<p id="block2" align="left">{CITE}</p>\n</callout>'
    )
    expected = Document(f'<callout emoji="📚"><p>{CITE}</p></callout>')
    assert equivalent(expected, read_xml(xml, no_io))
    custom = '<callout emoji="💡" background-color="light-green" text-color="green" border-color="green"><p>ok</p></callout>'
    pulled = read_xml(custom, no_io)
    assert (
        ET.fromstring(write_xml(pulled, no_io)).attrib == ET.fromstring(custom).attrib
    )
    # A colour the local palette cannot name is kept literally: the concrete
    # value is written back unchanged, so the round trip stays faithful.
    custom_rgb = xml.replace("255,186,107", "4,5,6")
    pulled_rgb = read_xml(custom_rgb, no_io)
    assert equivalent(pulled_rgb, read_xml(write_xml(pulled_rgb, no_io), no_io))
    assert "rgb(4,5,6)" in write_xml(pulled_rgb, no_io)


@pytest.mark.parametrize(
    "bad",
    [
        CITE.replace('type="doc"', 'type="user"'),
        CITE.replace("abcXYZ123", "https://example.org"),
        CITE.replace("</cite>", '<img src="evil"/></cite>'),
        CITE.replace('file-type="file"', 'path="@./secret"'),
        CITE.replace('file-type="file"', 'file-type="unknown"'),
        '<callout emoji="📌"><p><source path="@./secret"/></p></callout>',
        '<callout emoji="📌" onclick="evil"><p>x</p></callout>',
        '<callout emoji="📌"><!--comment--><p>x</p></callout>',
        '<callout emoji="📌">\n**a**\n\n[not-used]: https://example.org\n</callout>',
    ],
)
def test_unsupported_rich_markup_rejected_before_io(bad):
    with pytest.raises(CodecError):
        validate_document(Document(bad))


def test_literal_cite_in_code_is_never_promoted():
    root = ET.fromstring(
        "<root>" + write_xml(Document(f"示例：`**{CITE}**`"), no_io) + "</root>"
    )
    assert not list(root.iter("cite")) and CITE in root.find("p/code").text
