"""Small, strict lark-cli transport for the SOURCE sync adapter (never retry writes)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from iris.core.exceptions import IrisRuntimeError
from iris.source_sync import codec
from iris.source_sync.codec_local import MAX_IMAGE
from iris.wiki._sensitive import is_sensitive_title


class RemoteError(IrisRuntimeError):
    """An incomplete/ambiguous response must never be treated as a successful sync."""


def _token(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9_\-]+', value):
        raise RemoteError('无效的飞书资源 token')
    return value


def _rev(value: Any) -> str:
    if not re.fullmatch('[1-9][0-9]*', str(value)):
        raise RemoteError('缺少可靠的文档版本号，停止同步')
    return str(value)


def run_cli(args: list[str], cwd: Path | None = None) -> dict[str, Any]:
    cmd = ['lark-cli', *args, '--as', 'user']
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=120, check=False,
                              env={**os.environ, 'LARKSUITE_CLI_NO_UPDATE_NOTIFIER': '1',
                                   'LARKSUITE_CLI_NO_SKILLS_NOTIFIER': '1'})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RemoteError('lark-cli 不可用或超时；请先检查操作结果再重试') from exc
    try:
        result = json.loads(proc.stdout if not proc.returncode else proc.stderr)
    except (ValueError, UnicodeError):
        result = {}
    if (proc.returncode or not isinstance(result, dict) or result.get('ok') is not True
            or result.get('identity', 'user') != 'user' or not isinstance(result.get('data'), dict)):
        err = result.get('error', {}) if isinstance(result, dict) else {}
        code = err.get('code', err.get('subtype', '无有效响应')) if isinstance(err, dict) else '未知错误'
        raise RemoteError(f'lark-cli {args[0]} {args[1]} 失败（退出码 {proc.returncode}，{code}）')
    return result['data']


def xml_root(content: str) -> ET.Element:
    if '<!' in content:
        raise RemoteError('不支持带声明或注释的飞书 XML')
    try:
        return ET.fromstring('<root>' + content + '</root>')
    except ET.ParseError as exc:
        raise RemoteError('不完整的飞书文档 XML') from exc


def _raster_dimensions(data: bytes, ext: str) -> tuple[int, int]:
    """Read the raster dimensions before allocating a decompressed preview."""
    if ext == '.png':
        if len(data) >= 24 and data[8:16] == b'\x00\x00\x00\x0dIHDR':
            return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    else:
        offset = 2
        while offset + 4 <= len(data) and data[offset] == 0xff:
            offset += 1
            while offset < len(data) and data[offset] == 0xff:
                offset += 1
            if offset + 3 > len(data):
                break
            marker = data[offset]
            offset += 1
            length = int.from_bytes(data[offset:offset + 2], 'big')
            if marker in (0xda, 0xd9) or length < 2 or offset + length > len(data):
                break
            if marker in {0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf} and length >= 8:
                return (int.from_bytes(data[offset + 5:offset + 7], 'big'),
                        int.from_bytes(data[offset + 3:offset + 5], 'big'))
            offset += length
    raise RemoteError('飞书画板快照无有效尺寸')


def _whiteboard_png(data: bytes, content_type: Any) -> bytes:
    # No SVG/HTML or network rendering. The endpoint may return a JPEG even
    # when the requested output filename ends in .png.
    expected = {'.png': 'image/png', '.jpg': 'image/jpeg'}
    try:
        ext = codec.image_ext(data)
        if content_type != expected[ext]:
            raise RemoteError('飞书画板快照格式与返回的媒体类型不一致')
        end_marker = b'\x00\x00\x00\x00IEND\xaeB`\x82' if ext == '.png' else b'\xff\xd9'
        if not data.endswith(end_marker):
            raise RemoteError('飞书画板快照缺少完整图像结束标记')
        width, height = _raster_dimensions(data, ext)
        if not 0 < width * height <= 16_000_000:
            raise RemoteError('飞书画板快照无有效尺寸或超过 1600 万像素')
        import pymupdf
        pix = pymupdf.Pixmap(data)
        if (pix.width, pix.height) != (width, height):
            raise RemoteError('飞书画板快照解码尺寸不符')
        if ext == '.png':
            return data
        if pix.colorspace and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        png = pix.tobytes('png')
        if codec.image_ext(png) == '.png':
            return png
    except (ValueError, RuntimeError, OSError) as exc:
        if isinstance(exc, RemoteError):
            raise
        raise RemoteError('飞书画板快照不是可解码的 PNG/JPEG，或转换超过大小限制') from exc
    raise RemoteError('无法生成飞书画板 PNG 快照')


class Wire:
    """Explicit user identity, rooted ephemeral media staging, conditional writes."""

    def call(self, args: list[str], cwd: Path | None = None) -> dict[str, Any]:
        return run_cli(args, cwd)

    def document(self, token: str) -> dict[str, Any]:
        resp = self.call(['docs', '+fetch', '--doc', _token(token), '--doc-format', 'xml', '--detail', 'full'])
        doc = resp.get('document')
        if not isinstance(doc, dict) or not isinstance(doc.get('content'), str) or doc.get('document_id') != token:
            raise RemoteError('无法核对文档身份或内容')
        _rev(doc.get('revision_id'))
        if doc.get('tips') or resp.get('warnings'):
            raise RemoteError('飞书返回降级提示，不能确认内容完整')
        title = xml_root(doc['content']).find('title')
        if title is not None and is_sensitive_title(''.join(title.itertext())):
            raise RemoteError('原文标题受敏感策略保护')
        return doc

    def can_export(self, token: str) -> None:
        data = self.call(['drive', 'permission.members', 'auth', '--type', 'docx', '--token', _token(token), '--action', 'export'])
        if data.get('auth_result') is not True:
            raise RemoteError('原文不允许导出归档')

    def download(self, token: str) -> bytes:
        with TemporaryDirectory(prefix='iris-sync-read-') as tmp:
            dest = Path(tmp) / 'media.bin'
            self.call(['docs', '+media-download', '--token', _token(token), '--output', './media.bin'], cwd=Path(tmp))
            if not dest.is_file() or dest.is_symlink() or not 0 < dest.stat().st_size <= 20 * 1024**2:
                raise RemoteError('图片下载不完整或超过 20 MiB')
            return dest.read_bytes()

    def download_whiteboard(self, token: str) -> bytes:
        with TemporaryDirectory(prefix='iris-sync-board-') as tmp:
            dest = Path(tmp) / 'board.png'
            result = self.call(['docs', '+media-download', '--type', 'whiteboard', '--token',
                                _token(token), '--output', './board.png'], cwd=Path(tmp))
            if (dest.is_symlink() or not dest.is_file() or not 0 < dest.stat().st_size <= MAX_IMAGE
                    or result.get('size_bytes') != dest.stat().st_size):
                raise RemoteError('飞书画板快照不完整或超过大小限制')
            return _whiteboard_png(dest.read_bytes(), result.get('content_type'))

    def decode(self, snapshot: dict[str, Any]) -> codec.Document:
        return codec.read_xml(snapshot['content'], self.download, reference_map=snapshot.get('reference_map', {}),
                              download_whiteboard=self.download_whiteboard)

    def overwrite(self, token: str, title: str, revision: str, doc: codec.Document) -> str:
        if doc.whiteboard_snapshots:
            raise RemoteError('飞书画板快照仅可拉取，不可回写以替换原生画板')
        with TemporaryDirectory(prefix='iris-sync-write-') as tmp:
            folder = Path(tmp)

            def stage(key: str, image: bytes) -> str:
                digest = hashlib.sha256(image).hexdigest()
                if key != digest:
                    raise RemoteError('图片摘要不一致')
                name = digest + ('.png' if image.startswith(b'\x89PNG\r\n\x1a\n') else '.jpg')
                (folder / name).write_bytes(image)
                return name

            xml = '<title>' + escape(title) + '</title>' + codec.write_xml(doc, stage)
            (folder / 'body.xml').write_text(xml, encoding='utf-8')
            result = self.call(['docs', '+update', '--doc', _token(token), '--doc-format', 'xml',
                                '--revision-id', _rev(revision), '--command', 'overwrite', '--content', '@./body.xml'], cwd=folder)
            if result.get('result') != 'success' or result.get('warnings'):
                raise RemoteError('飞书未完整写入，已暂停该篇；请核对远端版本')
            return _rev(result.get('document', {}).get('revision_id'))
