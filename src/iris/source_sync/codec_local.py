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
    r"(?P<space> *(?:>[ \t]*)*)(?:!\[\[(?P<wiki>[^\[\]|\n]+)(?:\|(?P<size>[1-9][0-9]{0,5}(?:x[1-9][0-9]{0,5})?))?\]\]|!\[(?P<alt>[^\[\]\\\n]*)\]\((?:<(?P<angle>[^<>\n]+)>|(?P<url>[^()\s]+))\))(?P<trail>[ \t]*)"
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
    _scope: Path | None = field(default=None, repr=False, compare=False)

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


def _ref_candidates(ref: Path, md: Path, pic: Path) -> list[Path]:
    # Obsidian can emit vault-relative paths beginning with the configured
    # workspace's name (e.g. IRIS-3/Pic/...). Anchor that spelling at Pic itself.
    if ref.parts[:2] == (pic.parent.name, pic.name):
        return [pic.joinpath(*ref.parts[2:])]
    if ref.parts[0] == pic.name:
        return [pic.joinpath(*ref.parts[1:])]
    if ".." in ref.parts:
        return [md.parent / ref]
    paths = [md.parent / ref, pic / ref]
    if len(ref.parts) == 1:
        paths.append(pic / md.stem / ref)
    return paths


def _resolve_ref(ref: str, md: Path, pic: Path, scope: Path) -> Path:
    ref = unquote(ref)
    if (
        re.search(r"[\x00-\x1f\x7f\\:#?]", ref)
        or Path(ref).is_absolute()
        or ref.startswith("~")
    ):
        raise CodecError("仅支持白名单位置内的本地图片")
    path = Path(ref)
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise CodecError("不支持附件或此种图片格式")
    if any(part.startswith(".") and part != ".." for part in path.parts):
        raise CodecError("禁止读取或写入隐藏路径")
    if ".." in path.parts and path.parts[:2] == (pic.parent.name, pic.name):
        raise CodecError("仓库相对图片路径不能包含上级路径")
    if ".." in path.parts and path.parts[0] == pic.name:
        raise CodecError("Pic 相对图片路径不能包含上级路径")
    matches: set[Path] = set()
    admitted = False
    for candidate in _ref_candidates(path, md, pic):
        normalized = Path(os.path.normpath(candidate.absolute()))
        root = next(
            (
                r
                for r in (pic.absolute(), scope.absolute())
                if normalized.is_relative_to(r)
            ),
            None,
        )
        if root is None:
            continue
        admitted = True
        # Refuse symlink/.. hops and validate the normalized path again before reading.
        if any(p.is_symlink() for p in (candidate, *candidate.parents)):
            raise CodecError("禁止通过符号链接读取图片")
        safe = _safe_path(normalized, root)
        if safe.is_file():
            matches.add(safe)
    if not admitted:
        raise CodecError("图片路径不在当前同步白名单或 Pic 内")
    if not matches:
        raise CodecError("图片文件不存在（未在当前白名单或 Pic 的明确位置找到）")
    if len(matches) != 1:
        raise CodecError("图片引用不唯一：发现多个符合的本地文件")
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


_WHITEBOARD_LINE = re.compile(
    r'(?P<space> *)(?:<whiteboard\s+token="(?P<token>[A-Za-z0-9_-]{1,256})"\s*(?:/>|></whiteboard>))\s*$',
    re.MULTILINE,
)


def load_document(
    path: Path,
    source_root: Path,
    pic_root: Path,
    *,
    whiteboard_snapshot: Callable[[str], bytes] | None = None,
) -> Document:
    path = _safe_path(path, source_root)
    try:
        text = _bounded_read(path, MAX_TEXT).decode("utf-8").replace("\r\n", "\n")
    except UnicodeError as exc:
        raise CodecError("Markdown 不是 UTF-8") from exc
    doc = Document("", _origin=path, _scope=source_root.absolute())

    def resolve(m: re.Match[str]) -> str:
        ref = m["wiki"] or m["angle"] or m["url"]
        data = _bounded_read(_resolve_ref(ref, path, pic_root, source_root), MAX_IMAGE)
        key = add_image(doc.images, data)
        alt = f"|{m['size']}" if m["size"] else m["alt"] or ""
        canonical = f"![{alt}]({PREFIX}{key})"
        doc._original[canonical] = m.group().removeprefix(m["space"]).strip()
        return canonical

    text = _grid_images(_normalize_grids(text), resolve)
    doc.markdown = _image_lines(text, resolve)
    if whiteboard_snapshot is not None:
        doc.markdown = _materialize_whiteboards(doc, whiteboard_snapshot)
    return doc


# Exported grids may be indented; an indented <grid> is otherwise read as code.
_GRID_BLOCK = re.compile(r"[ \t]*<grid>[\s\S]*?</grid>")
_COLUMN = re.compile(r'(<column\s+width-ratio\s*=\s*"[0-9.]+"\s*>)'
                     r"([\s\S]*?)"
                     r"(</column>)")


BLANK_IN_GRID = "<!--iris-blank-->"


def _normalize_grids(text: str) -> str:
    """Keep an exported grid in one HTML block.

    Markdown ends an HTML block at the first blank line, which would split a
    grid that contains blank lines between its columns. The blanks are marked
    here and restored when the grid is projected to Feishu blocks.
    """

    def swap(match: re.Match[str]) -> str:
        block = match.group().lstrip(" \t")
        lines = [BLANK_IN_GRID if not line.strip() else line.strip(" \t")
                 for line in block.splitlines()]
        # A trailing blank line keeps the following paragraph out of this block.
        return "\n".join(lines) + "\n"

    return _GRID_BLOCK.sub(swap, text)


def _grid_images(text: str, change: Callable[[re.Match[str]], str]) -> str:
    """Resolve embeds written inside a column, which Markdown parses as raw HTML.

    The grid body is ordinary Markdown on its own lines, so the same per-line
    embed resolution applies; only the block container is HTML.
    """

    def column(match: re.Match[str]) -> str:
        return match.group(1) + _image_lines(match.group(2), change) + match.group(3)

    def swap(match: re.Match[str]) -> str:
        # Keep the block at column zero so Markdown reads it as HTML, not code.
        return _COLUMN.sub(column, match.group().lstrip(" \t"))

    return _GRID_BLOCK.sub(swap, text)


def _materialize_whiteboards(doc: Document, fetch: Callable[[str], bytes]) -> str:
    """Replace a Feishu board reference with its PNG snapshot.

    The service cannot clone a board that belongs to another document, so the
    only faithful representation left is the board's rendered snapshot. The
    reference itself stays in the local source; only the uploaded document
    carries the image.
    """

    def swap(match: re.Match[str]) -> str:
        data = fetch(match["token"])
        key = add_image(doc.images, data)
        return match["space"] + f"![飞书画板快照]({PREFIX}{key})"

    return _WHITEBOARD_LINE.sub(swap, doc.markdown)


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
            previous._original.get(m.group().removeprefix(m["space"]).strip())
            if previous and previous._origin == path.absolute()
            else None
        )
        if original and previous and previous._scope is not None:
            # A sibling process could have removed/replaced the old reference
            # since load_document. Never restore a dangling or stale embed.
            old = _IMAGE.fullmatch(original)
            assert old is not None
            ref = old["wiki"] or old["angle"] or old["url"]
            try:
                still_valid = (
                    _bounded_read(
                        _resolve_ref(ref, path, pic_root, previous._scope), MAX_IMAGE
                    )
                    == data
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
