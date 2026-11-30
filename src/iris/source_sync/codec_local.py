"""Side-effect-free document model and scoped local image resolution for SOURCE sync."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote, unquote

from markdown_it import MarkdownIt

from iris.core.exceptions import IrisValueError

MAX_IMAGE = 20 * 1024 * 1024
MAX_MEDIA = 100 * 1024 * 1024
MAX_TEXT = 4 * 1024 * 1024
PREFIX = "iris-image:"
_FRONT = re.compile(r"\A---\n.*?\n(?:---|\.\.\.)(?:\n|$)", re.DOTALL)
_IMAGE = re.compile(
    r"(?P<space> *)(?:!\[\[(?P<wiki>[^\[\]|\n]+)\]\]|!\[(?P<alt>[^\[\]\\\n]*)\]\((?:<(?P<angle>[^<>\n]+)>|(?P<url>[^()\s]+))\))(?P<trail>[ \t]*)"
)


class CodecError(IrisValueError):
    """The note cannot be faithfully and safely projected; leave both ends alone."""


@dataclass
class Document:
    markdown: str
    images: dict[str, bytes] = field(default_factory=dict)
    # Never serialized to Feishu; safe to reuse only for the same note path.
    _original: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    _origin: Path | None = field(default=None, repr=False, compare=False)
    whiteboard_snapshots: bool = False

    def digest(self) -> str:
        # Every image reference is content-addressed (including repeated placements).
        return sha256(self.markdown.encode("utf-8")).hexdigest()


def parser() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])


def split_front(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    m = _FRONT.match(text)
    if m is None:
        return "", text
    return m.group().rstrip("\n"), text[m.end() :]


def image_ext(data: bytes) -> str:
    if len(data) > MAX_IMAGE:
        raise CodecError("图片超过大小限制")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    raise CodecError("仅支持 PNG/JPEG 正文图片")


def add_image(images: dict[str, bytes], data: bytes) -> str:
    image_ext(data)
    key = sha256(data).hexdigest()
    if key not in images and sum(map(len, images.values())) + len(data) > MAX_MEDIA:
        raise CodecError("单篇图片总量超过限制")
    images[key] = data
    return key


def _bounded_read(path: Path, limit: int) -> bytes:
    try:
        # Windows is not a supported sync host. Open the already-scoped parent
        # chain with no-follow dirfds; a swapped ancestor cannot redirect reads.
        parent = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for component in path.absolute().parts[1:-1]:
                child = os.open(
                    component,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=parent,
                )
                os.close(parent)
                parent = child
            fd = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
        finally:
            os.close(parent)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise CodecError("只读取普通文件")
            data = stream.read(limit + 1)
    except OSError as exc:
        raise CodecError(f"无法读取文件: {path.name}") from exc
    if len(data) > limit:
        raise CodecError("文件超过单文件大小限制")
    return data


def _safe_path(path: Path, root: Path) -> Path:
    root = root.absolute()
    path = Path(os.path.normpath(path.absolute()))
    if not path.is_relative_to(root) or root.is_symlink():
        raise CodecError("路径超出允许目录或指向符号链接")
    here = root
    for part in path.relative_to(root).parts:
        if part.startswith("."):
            raise CodecError("禁止读取或写入隐藏路径")
        here = here / part
        if here.is_symlink():
            raise CodecError("禁止跟随符号链接")
    return path


def _resolve_ref(ref: str, md: Path, pic: Path) -> Path:
    ref = unquote(ref)
    if (
        re.search(r"[\x00-\x1f\\:#?]", ref)
        or Path(ref).is_absolute()
        or ref.startswith("~")
    ):
        raise CodecError("仅支持白名单位置内的本地图片")
    if Path(ref).suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise CodecError("不支持附件或此种图片格式")
    # Resolve explicit ../ references before normalization: refuse symlink/.. hops.
    paths = [md.parent / ref, pic.parent / ref, pic / ref]
    matches = set()
    for candidate in paths:
        normalized = Path(os.path.normpath(candidate.absolute()))
        roots = [
            r
            for r in (pic.absolute(), md.absolute().parent)
            if normalized.is_relative_to(r)
        ]
        if not roots or not normalized.exists():
            continue
        if any(
            p.is_symlink() for p in (candidate, *candidate.parents) if p != p.parent
        ):
            raise CodecError("禁止通过符号链接读取图片")
        matches.add(_safe_path(normalized, roots[0]))
    if len(matches) != 1:
        raise CodecError("图片缺失、不在允许目录内或引用不唯一")
    return matches.pop()


def _image_lines(text: str, change: Callable[[re.Match[str]], str]) -> str:
    """Visit standalone embeds only in prose paragraphs, never literal code or YAML."""
    front, body = split_front(text)
    lines = body.splitlines(keepends=True)
    for tok in parser().parse(body):
        if tok.type != "inline" or not tok.map:
            continue
        for index in range(*tok.map):
            line = lines[index]
            m = _IMAGE.fullmatch(line.rstrip("\n"))
            if m:
                lines[index] = (
                    m["space"]
                    + change(m)
                    + m["trail"]
                    + ("\n" if line.endswith("\n") else "")
                )
    return (front + "\n" if front else "") + "".join(lines)


def load_document(path: Path, source_root: Path, pic_root: Path) -> Document:
    path = _safe_path(path, source_root)
    try:
        text = _bounded_read(path, MAX_TEXT).decode("utf-8").replace("\r\n", "\n")
    except UnicodeError as exc:
        raise CodecError("Markdown 不是 UTF-8") from exc
    doc = Document("", _origin=path)

    def resolve(m: re.Match[str]) -> str:
        ref = m["wiki"] or m["angle"] or m["url"]
        data = _bounded_read(_resolve_ref(ref, path, pic_root), MAX_IMAGE)
        key = add_image(doc.images, data)
        canonical = f"![{m['alt'] or ''}]({PREFIX}{key})"
        doc._original[canonical] = m.group().strip()
        return canonical

    doc.markdown = _image_lines(text, resolve)
    return doc


def render_local(
    document: Document, path: Path, pic_root: Path, *, previous: Document | None = None
) -> tuple[str, dict[Path, bytes]]:
    """Prepare writes, never mutate files. Output paths use full content digests."""
    writes: dict[Path, bytes] = {}
    if path.stem in (".", "..", "") or re.search(r"[\x00-\x1f/\\]", path.stem):
        raise CodecError("非法文档名称")

    def resolve(m: re.Match[str]) -> str:
        uri = m["url"] or ""
        key = uri.removeprefix(PREFIX)
        if (
            not uri.startswith(PREFIX)
            or not re.fullmatch("[a-f0-9]{64}", key)
            or key not in document.images
        ):
            raise CodecError("未解析的资源引用")
        data = document.images[key]
        if sha256(data).hexdigest() != key:
            raise CodecError("图片校验失败")
        original = (
            previous._original.get(m.group().strip())
            if previous and previous._origin == path.absolute()
            else None
        )
        if original:
            # A sibling process could have removed/replaced the old reference
            # since load_document. Never restore a dangling or stale embed.
            old = _IMAGE.fullmatch(original)
            assert old is not None
            ref = old["wiki"] or old["angle"] or old["url"]
            try:
                still_valid = (
                    _bounded_read(_resolve_ref(ref, path, pic_root), MAX_IMAGE) == data
                )
            except CodecError:
                still_valid = False
            if still_valid:
                return original
        dest = _safe_path(
            pic_root / path.stem / f"feishu_{key}{image_ext(data)}", pic_root
        )
        if dest.exists():
            if _bounded_read(dest, MAX_IMAGE) != data:
                raise CodecError("已有同名图片内容不匹配")
        else:
            writes[dest] = data
        relative = quote(os.path.relpath(dest, path.absolute().parent), safe="/.")
        return f"![{m['alt'] or ''}]({relative})"

    return _image_lines(document.markdown, resolve), writes
