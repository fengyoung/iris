"""Explicit scoped Obsidian image paths and faithful standalone embeds."""

from pathlib import Path

import pytest

from iris.source_sync.codec import (
    CodecError,
    load_document,
    render_local,
    validate_document,
    write_xml,
)

PNG = b"\x89PNG\r\n\x1a\nfixture"


@pytest.fixture
def layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    vault = tmp_path / "IRIS-3"
    scope = vault / "SOURCE" / "03-方案报告"
    doc = scope / "2026" / "例.md"
    doc.parent.mkdir(parents=True)
    pic = vault / "Pic"
    (pic / doc.stem).mkdir(parents=True)
    return scope, pic, doc


@pytest.mark.parametrize("ref", ["IRIS-3/Pic/例/图.png", "Pic/例/图.png", "图.png"])
def test_explicit_workspace_paths_and_document_scoped_basename(layout, ref):
    scope, pic, doc = layout
    (pic / doc.stem / "图.png").write_bytes(PNG)
    before = f"![[{ref}|480x360]]\n"
    doc.write_text(before)
    prepared = load_document(doc, scope, pic)
    validate_document(prepared)
    assert 'width="480" height="360"' in write_xml(prepared, lambda *_: "image.png")
    assert render_local(prepared, doc, pic, previous=prepared) == (before, {})


def test_explicit_within_scope_sibling_and_quoted_standalone(layout):
    scope, pic, doc = layout
    assets = scope / "assets"
    assets.mkdir()
    (assets / "图.png").write_bytes(PNG)
    doc.write_text("> ![[../assets/图.png|520]]\n")
    prepared = load_document(doc, scope, pic)
    validate_document(prepared)
    markdown, writes = render_local(prepared, doc, pic, previous=prepared)
    assert markdown == doc.read_text() and not writes


def test_no_basename_recursion_and_distinct_failures(layout):
    scope, pic, doc = layout
    other = pic / "不相关文档"
    other.mkdir()
    (other / "图.png").write_bytes(PNG)
    doc.write_text("![[图.png]]\n")
    with pytest.raises(CodecError, match="文件不存在"):
        load_document(doc, scope, pic)
    (pic / doc.stem / "图.png").write_bytes(PNG)
    (doc.parent / "图.png").write_bytes(PNG)
    with pytest.raises(CodecError, match="不唯一"):
        load_document(doc, scope, pic)


@pytest.mark.parametrize(
    "ref",
    [
        "../../其他/图.png",
        "IRIS-3/Pic/../SOURCE/其他/图.png",
        "Pic/../SOURCE/其他/图.png",
    ],
)
def test_explicit_references_cannot_escape(layout, ref):
    scope, pic, doc = layout
    private = scope.parent / "其他"
    private.mkdir()
    (private / "图.png").write_bytes(PNG)
    doc.write_text(f"![[{ref}]]\n")
    with pytest.raises(CodecError, match="白名单|上级路径"):
        load_document(doc, scope, pic)


def test_scoped_symlink_and_renamed_html_rejected(layout):
    scope, pic, doc = layout
    target = scope.parent / "private.png"
    target.write_bytes(PNG)
    (pic / doc.stem / "图.png").symlink_to(target)
    doc.write_text("![[IRIS-3/Pic/例/图.png]]\n")
    with pytest.raises(CodecError, match="符号链接"):
        load_document(doc, scope, pic)
    (pic / doc.stem / "error.png").write_text("<!doctype html><title>Error</title>")
    doc.write_text("![[error.png]]\n")
    with pytest.raises(CodecError, match="PNG/JPEG"):
        load_document(doc, scope, pic)
