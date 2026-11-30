"""Contract fixtures captured from the synthetic CLI wire roundtrip; no live data."""

import pytest

from iris.source_sync.codec import CodecError, Document, equivalent, read_xml


def decode(xml):
    return read_xml(xml, lambda _: pytest.fail("not expected to download"))


def test_frontmatter_and_bare_codeblock():
    doc = decode(
        "<pre id='blk' caption='Obsidian frontmatter&#xA;' lang='yaml' wrap='false'>"
        "<code>---<br/>title: Synthetic<br/>---</code></pre>"
        "<pre caption='&#xA;' wrap='false'><code>&lt;tag&gt;<br/><br/>  a &amp; b</code></pre>"
    )
    assert doc.markdown == "---\ntitle: Synthetic\n---\n\n```\n<tag>\n\n  a & b\n```\n"


def test_real_list_metadata_and_nested_starts():
    doc = decode(
        "<ol><li id='blk' seq='3' seq-marker='3. '>First"
        "<ol><li seq='1' seq-marker='a. '>Child"
        "<ol><li seq='1' seq-marker='i. '>Grandchild"
        "<ol><li seq-marker='1. '>Deep</li></ol></li></ol>"
        "</li><li seq-marker='b. '>Child two</li></ol>"
        "</li><li id='blk2' seq-marker='4. '>Second</li></ol>"
    )
    md = "3. First\n   1. Child\n      1. Grandchild\n         1. Deep\n   2. Child two\n4. Second\n"
    assert doc.markdown == md and equivalent(doc, Document(md))


@pytest.mark.parametrize(
    "xml",
    [
        "<pre wrap='true'><code>Hello</code></pre>",
        "<pre caption='custom&#xA;'><code>Hello</code></pre>",
        "<pre style='x' wrap='false'><code>Hello</code></pre>",
        "<pre wrap='false'><code a='x'>Hello<br/>x</code></pre>",
        "<pre><code>hi<br width='4'/>there</code></pre>",
        "<pre><code>hi<br>content</br>there</code></pre>",
        "<pre><code>hi<b>x</b></code></pre>",
        "<ol><li seq-marker='2. '>First</li></ol>",
        "<ol><li seq='03' seq-marker='3. '>First</li></ol>",
        "<ol seq='4'><li seq='3' seq-marker='4. '>First</li></ol>",
        "<ol><li>First</li><li seq='1' seq-marker='1. '>Reset</li></ol>",
        "<ul><li seq-marker='1. '>First</li></ul>",
        "<ol><li seq-marker='1. ' style='x'>First</li></ol>",
        "<ol><li seq-marker='1. '>Top<ol><li seq-marker='1. '>Nested</li></ol></li></ol>",
    ],
)
def test_nondefault_metadata_is_not_stripped(xml):
    with pytest.raises(CodecError):
        decode(xml)
