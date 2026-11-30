"""Native Feishu drawing blocks read as validated, content-addressed PNGs."""

from hashlib import sha256
from pathlib import Path

import pymupdf
import pytest

from iris.source_sync.codec import CodecError, read_xml, render_local
from iris.source_sync.remote_wire import RemoteError, Wire, _whiteboard_png


@pytest.fixture
def preview():
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 32, 32), 0)
    pixmap.clear_with(123)
    return pixmap.tobytes("png"), pixmap.tobytes("jpg")


def test_native_board_and_reference_share_png_at_original_positions(tmp_path, preview):
    png, _ = preview
    downloads = []

    def download_board(token):
        downloads.append(token)
        return png

    doc = read_xml(
        '<p>Before</p><whiteboard id="blockA" token="wbcn123"/><p>Between</p>'
        '<whiteboard id="blockB" ref="b2"/><p>After</p>',
        lambda _: pytest.fail("board token must not use ordinary media API"),
        reference_map={"whiteboard": {"b2": {"token": "wbcn123"}}},
        download_whiteboard=download_board,
    )
    key = sha256(png).hexdigest()
    reference = f"![飞书画板快照](iris-image:{key})"
    assert doc.markdown == f"Before\n\n{reference}\n\nBetween\n\n{reference}\n\nAfter\n"
    assert downloads == ["wbcn123"]
    assert doc.whiteboard_snapshots and doc.images == {key: png}
    markdown, writes = render_local(doc, tmp_path / "SOURCE" / "课题.md", tmp_path / "Pic")
    assert len(writes) == 1
    path = next(iter(writes))
    assert path.suffix == ".png" and path.parent == tmp_path / "Pic" / "课题"
    assert markdown.count(path.name) == 2 and writes[path] == png


@pytest.mark.parametrize("xml,refs", [
    ('<whiteboard token="https://example.test/p.png"/>', {}),
    ('<whiteboard token="wbcn123" src="other"/>', {}),
    ('<whiteboard token="wbcn123"><p>child</p></whiteboard>', {}),
    ('<whiteboard ref="b1" token="wbcn123"/>', {"whiteboard": {"b1": {"token": "other"}}}),
    ('<whiteboard ref="b1"/>', {"img": {"b1": {"token": "notaboard"}}}),
    ('<whiteboard ref="b1"/>', {"whiteboard": {"b1": {"token": "wbcn123", "url": "notallowed"}}}),
    ('<iframe token="wbcn123"/>', {}),
    ('<pre><code>&lt;whiteboard token="wbcn123"/&gt;</code></pre><figure token="wbcn123"/>', {}),
])
def test_only_native_validated_board_tokens_can_be_downloaded(xml, refs):
    def no_download(_):
        pytest.fail("unsupported document must not download a board")

    with pytest.raises(CodecError):
        read_xml(xml, no_download, reference_map=refs, download_whiteboard=no_download)


def test_missing_snapshot_downloader_fails_closed():
    with pytest.raises(CodecError, match="快照下载器"):
        read_xml('<whiteboard token="wbcn123"/>', lambda _: pytest.fail())


def test_scoped_whiteboard_command_transcodes_service_jpeg_and_cleans_temp(preview):
    png, jpg = preview
    workdirs = []

    class TestWire(Wire):
        def call(self, args, cwd=None):
            assert args == ["docs", "+media-download", "--type", "whiteboard", "--token", "wbcn123", "--output", "./board.png"]
            workdirs.append(cwd)
            (cwd / "board.png").write_bytes(jpg)
            return {"content_type": "image/jpeg", "size_bytes": len(jpg), "saved_path": "/not/trusted"}

    doc = TestWire().decode({"content": '<whiteboard token="wbcn123"/>'})
    assert doc.whiteboard_snapshots and len(doc.images) == 1
    data = next(iter(doc.images.values()))
    assert data == png
    assert len(workdirs) == 1 and not workdirs[0].exists()
    with pytest.raises(RemoteError, match="不可回写"):
        TestWire().overwrite("doc1", "n", "2", doc)


def test_snapshot_payloads_must_be_matching_complete_bounded_rasters(preview):
    png, jpg = preview
    assert _whiteboard_png(png, "image/png") == png
    assert pymupdf.Pixmap(_whiteboard_png(jpg, "image/jpeg")).width == 32
    with pytest.raises(RemoteError):
        _whiteboard_png(jpg, "image/png")
    with pytest.raises(RemoteError):
        _whiteboard_png(b"<svg/>", "image/svg+xml")
    with pytest.raises(RemoteError, match="结束标记"):
        _whiteboard_png(jpg[:-2], "image/jpeg")
    with pytest.raises(RemoteError, match="1600 万像素"):
        _whiteboard_png(png[:16] + (50000).to_bytes(4, "big") + (50000).to_bytes(4, "big") + png[24:], "image/png")


def test_bad_snapshot_size_rejected_before_decode(preview):
    png, _ = preview

    class BadWire(Wire):
        def call(self, args, cwd=None):
            assert isinstance(cwd, Path)
            (cwd / "board.png").write_bytes(png)
            return {"content_type": "image/png", "size_bytes": len(png) + 1}

    with pytest.raises(RemoteError, match="不完整"):
        BadWire().download_whiteboard("wbcn123")
