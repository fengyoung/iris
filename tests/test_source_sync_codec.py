"""Offline protocol/codec tests; never consult a live vault or user credential."""

from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from iris.core.exceptions import SensitiveDocumentError
from iris.source_sync.storage import check_title

from iris.source_sync.codec import (
    CodecError,
    Document,
    equivalent,
    load_document,
    read_xml,
    render_local,
    validate_document,
    write_xml,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"fake fixture bytes"
JPG = b"\xff\xd8\xff" + b"synthetic jpeg fixture"
KEY = sha256(PNG).hexdigest()


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "SOURCE"
    pic = tmp_path / "Pic"
    path = root / "08-参考资料" / "2026" / "测试图文.md"
    path.parent.mkdir(parents=True)
    (pic / path.stem).mkdir(parents=True)
    return root, pic, path


def roundtrip(doc):
    root = ET.fromstring("<root>" + write_xml(doc, lambda k, b: k + ".png") + "</root>")
    for el in root.iter("img"):
        el.set("token", Path(el.attrib.pop("path")).stem)
    reread = read_xml(
        "".join(ET.tostring(el, encoding="unicode") for el in root),
        doc.images.__getitem__,
    )
    assert equivalent(doc, reread), reread
    return reread


@pytest.mark.parametrize("tag", ["<br>", "<br/>", "<br />"])
def test_inline_html_break_roundtrip(tag):
    doc = Document(f"第一行{tag}第二行与 `{tag}`")
    xml = ET.fromstring(write_xml(doc, lambda *_: ""))
    assert xml.text == "第一行" and xml[0].tag == "br" and xml[0].tail == "第二行与 "
    assert xml[1].tag == "code" and xml[1].text == tag
    assert "第一行  \n第二行" in roundtrip(doc).markdown


@pytest.mark.parametrize("tag", ['<br class="custom">', '<cite>'])
def test_html_break_allowlist_is_narrow(tag):
    with pytest.raises(CodecError):
        validate_document(Document(f"第一行{tag}第二行"))


@pytest.mark.parametrize("mark", [".", ")"])
def test_prose_numbers_do_not_become_lists(mark):
    xml = f'<p>要点<br/>2{mark} <b>下一项</b></p><ol seq="2"><li>真正的列表</li></ol>'
    doc = read_xml(xml, lambda _: pytest.fail())
    assert f'2\\{mark} **下一项**' in doc.markdown
    assert '2. 真正的列表' in doc.markdown
    assert equivalent(roundtrip(doc), doc)


def test_legacy_export_title_retains_text_and_sensitive_guard():
    assert write_xml(Document('<title>标题 &amp; 说明</title>\n'), lambda *_: '') == '<h1>标题 &amp; 说明</h1>'
    for prefix in ('', '正文\n\n'):
        with pytest.raises(SensitiveDocumentError):
            validate_document(Document(prefix + '<title>&#35843;薪方案</title>\n'))
    with pytest.raises(SensitiveDocumentError):
        check_title('<title>调薪方案</title>\n')


def test_mixed_doc_roundtrip(vault):
    root, pic, path = vault
    (pic / path.stem / "x.png").write_bytes(PNG)
    original = f'---\ntitle: 测试图文\n---\n\n# 标题\n\n**重点** 和 [网址](https://example.com/)\n\n| 日期 | 数据 |\n| --- | --- |\n| 五月 | `a` |\n\n![[{path.stem}/x.png]]\n\n```python\nprint("&<>")\n```\n\n- foo\n- bar\n'
    path.write_text(original)
    doc = load_document(path, root, pic)
    decoded = roundtrip(doc)
    text, writes = render_local(decoded, path, pic, previous=doc)
    assert not writes
    assert f"![[{path.stem}/x.png]]" in text and text.startswith(
        "---\ntitle: 测试图文\n---\n"
    )
    assert path.read_text() == original


def test_read_remote_two_images_and_idempotence(vault):
    root, pic, path = vault
    xml = '<title>文章</title><p>段落 A</p><img token="remote1"/><p>段落 B</p><img ref="img2"/><img token="remote1"/>'
    calls = []

    def download(token):
        calls.append(token)
        return {"remote1": PNG, "remote2": JPG}[token]

    doc = read_xml(
        xml, download, reference_map={"image": {"img2": {"token": "remote2"}}}
    )
    assert calls == ["remote1", "remote2"]
    text, files = render_local(doc, path, pic)
    assert len(files) == 2
    for dest, data in files.items():
        assert dest.parent == pic / path.stem
        dest.write_bytes(data)
    path.write_text(text)
    assert equivalent(load_document(path, root, pic), doc)
    assert not render_local(doc, path, pic)[1]
    assert "文章" not in text


@pytest.mark.parametrize(
    "ref",
    [
        "https://example.test/x.png",
        "file:///tmp/a.png",
        "../../../private.png",
        "example.pdf",
        "missing.jpg",
    ],
)
def test_no_unapproved_assets(vault, ref):
    root, pic, path = vault
    (root.parent / "private.png").write_bytes(PNG)
    path.write_text(f"![]({ref})")
    with pytest.raises(CodecError):
        load_document(path, root, pic)


def test_symlink_and_existing_file_collision(vault, tmp_path):
    root, pic, path = vault
    (tmp_path / "outside.png").write_bytes(PNG)
    (pic / "link.png").symlink_to(tmp_path / "outside.png")
    path.write_text("![[Pic/link.png]]")
    with pytest.raises(CodecError):
        load_document(path, root, pic)
    doc = read_xml('<img token="a"/>', lambda _: PNG)
    dest = next(iter(render_local(doc, path, pic)[1]))
    dest.write_bytes(JPG)
    with pytest.raises(CodecError):
        render_local(doc, path, pic)
    assert dest.read_bytes() == JPG


def test_no_download_or_upload_in_fenced_or_inline_code(vault):
    root, pic, path = vault
    text = "```md\n![](/private/file.png)\n```\n\n`![[missing.png]]`\n"
    path.write_text(text)
    assert load_document(path, root, pic).markdown == text
    roundtrip(Document(text))


@pytest.mark.parametrize(
    "xml",
    [
        "<callout>hello</callout>",
        '<source token="private"/>',
        '<img href="file:///home"/>',
        '<p align="right">对齐</p>',
        "<figure><p>lost</p></figure>",
        '<!DOCTYPE x [<!ENTITY a "x">]><p>&a;</p>',
        "<p>truncated",
        '<table><tr><th colspan="2">x</th></tr></table>',
    ],
)
def test_unrepresentable_remote_fails_closed(xml):
    with pytest.raises(CodecError):
        read_xml(xml, lambda _: pytest.fail("must not fetch arbitrary resources"))


@pytest.mark.parametrize(
    "md",
    [
        '<source path="@./private"/>',
        "[attachment](./file.pdf)",
        "![[file.pdf]]",
        '.\n\n<img src="https://a/b.png">',
        "| a |\n| :---: |\n| x | extra |",
    ],
)
def test_unsafe_or_lossy_local_fails_closed(md):
    with pytest.raises(CodecError):
        validate_document(Document(md))


def test_wikilinks_size_and_standalone_image_without_blank_lines(vault):
    root, pic, path = vault
    (pic / "图 表.png").write_bytes(PNG)
    path.write_text(
        "[[项目#目标|别名]]\n![说明|320x200](../../../Pic/%E5%9B%BE%20%E8%A1%A8.png)\n文末\n"
    )
    doc = load_document(path, root, pic)
    xml = write_xml(doc, lambda *_: "safe.png")
    assert "<p>[[项目#目标|别名]]</p><img " in xml
    assert (
        'width="320"' in xml and 'height="200"' in xml and xml.endswith("<p>文末</p>")
    )
    pulled = roundtrip(doc)
    assert "[[项目#目标|别名]]" in pulled.markdown
    assert "说明|320x200" in pulled.markdown


@pytest.mark.parametrize(
    "body",
    [
        "|x|y|\n|---|---|\n|1|2|invisible|",
        "[unused]: https://example.com",
        "before\n\n<!-- hidden -->\n\nafter",
        "<!--comment-->",
    ],
)
def test_parser_never_silently_drops_source(body):
    with pytest.raises(CodecError):
        validate_document(Document(body))


@pytest.mark.parametrize(
    "xml",
    [
        '<table><colgroup><col width="200"/></colgroup><tr><th>标签</th></tr></table>',
        '<table><tr><th background-color="yellow">标签</th></tr></table>',
        '<p><span text-color="red">red</span></p>',
        "<p> trailing whitespace </p>",
        '<img token="a" height="222"/>',
    ],
)
def test_nonrepresentable_feishu_style_blocks_without_modification(xml):
    with pytest.raises(CodecError):
        read_xml(xml, lambda _: PNG)


def test_hidden_asset_blocked(vault):
    root, pic, path = vault
    secret = pic / ".secret.png"
    secret.write_bytes(PNG)
    path.write_text("![[Pic/.secret.png]]")
    with pytest.raises(CodecError):
        load_document(path, root, pic)


def test_explicit_default_align_is_semantically_left():
    xml = '<title align="left">题</title><h2 align="left">标题</h2><p id="block1" align="left">正文</p><ul><li align="left">项目</li></ul>'
    assert equivalent(
        read_xml(xml, lambda _: PNG), Document("## 标题\n\n正文\n\n- 项目\n")
    )


def test_invalid_image_stage_path_and_bytes():
    doc = Document(f"![]({'iris-image:' + KEY})", {KEY: PNG})
    with pytest.raises(CodecError):
        write_xml(doc, lambda *_: "/tmp/out")
    with pytest.raises(CodecError):
        read_xml('<img token="a"/>', lambda _: b"<svg/>")
    with pytest.raises(CodecError):
        validate_document(Document(doc.markdown, {KEY: JPG}))


def test_underline_span_round_trips_and_legacy_spacer_becomes_empty_paragraph():
    doc = Document("前置<u>重点</u>后置\n\n</br>\n\n尾部\n")
    xml = write_xml(doc, lambda *_: "")
    assert "<u>重点</u>" in xml
    assert "<p />" in xml or "<p></p>" in xml
    assert equivalent(doc, read_xml(xml, lambda _: b""))


def test_paragraph_text_starting_with_block_syntax_is_escaped_on_decode():
    # A Feishu paragraph may contain text that Markdown would re-read as a
    # different block; the decoder escapes exactly that leading marker.
    doc = read_xml("<p>- 破折号开头的续段</p><p>::: 冒号开头的续段</p>", lambda _: b"")
    assert "\\- 破折号开头的续段" in doc.markdown
    assert "\\::: 冒号开头的续段" in doc.markdown
    assert equivalent(doc, read_xml(write_xml(doc, lambda *_: ""), lambda _: b""))
