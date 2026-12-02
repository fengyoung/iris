"""Narrow native Feishu callout/doc-mention grammar; never load a mention target.

Do not treat a SOURCE note as trusted XML. Only match complete rich tokens in
CommonMark's HTML contexts (not literal code, escaped text, comments or URLs).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from xml.etree import ElementTree as ET

from markdown_it import MarkdownIt
from markdown_it.rules_inline.state_inline import StateInline
from markdown_it.token import Token

from .codec_local import CodecError, parser
from .codec_native_table import parse_native_table

_COLOR = r"(?:red|orange|yellow|green|blue|purple|gray)"


def _fragment(raw: str) -> ET.Element:
    if "<!" in raw or "<?" in raw:
        raise CodecError("提示块/引用不允许声明、指令或注释")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise CodecError("提示块/文档引用不是完整 XML") from exc


def _attrs(el: ET.Element, allowed: set[str]) -> dict[str, str]:
    data = dict(el.attrib)
    if data.keys() - allowed:
        raise CodecError(f"不支持的 {el.tag} 属性，不能无损同步")
    return data


def _safe_cite(el: ET.Element) -> None:
    attrs = _attrs(el, {"type", "doc-id", "file-type", "title"})
    if (
        attrs.get("type") != "doc"
        or not re.fullmatch(r"[a-zA-Z0-9]{1,128}", attrs.get("doc-id", ""))
        or len(el)
        or el.text
    ):
        raise CodecError(
            "仅支持无子节点且目标为有效 token 的文档引用，不解析链接或人员"
        )
    if "file-type" in attrs and attrs["file-type"] not in {"docx", "wiki", "file"}:
        raise CodecError("不支持此引用目标类型")
    if "title" in attrs and (
        not attrs["title"] or any(ord(c) < 32 for c in attrs["title"])
    ):
        raise CodecError("无效的引用标题")


def validate_doc_cite(el: ET.Element, *, wire: bool) -> ET.Element:
    """Clone a document-reference run, discarding only verified wire IDs."""
    attrs = {k: v for k, v in el.attrib.items() if not (wire and k in {"id", "block-id"})}
    if el.tag != "cite" or len(el) or el.text:
        raise CodecError("文档引用包含不支持的内容")
    copy = ET.Element("cite", dict(sorted(attrs.items())))
    copy.tail = el.tail
    _safe_cite(copy)
    return copy


def _safe_callout(el: ET.Element) -> None:
    if len(el) and any(n.tag == "callout" for n in list(el.iter())[1:]):
        raise CodecError("不接受嵌套提示块")
    attrs = _attrs(el, {"emoji", "background-color", "border-color", "text-color"})
    if "emoji" in attrs and (
        not attrs["emoji"]
        or len(attrs["emoji"]) > 20
        or any(ord(c) < 32 or c in '<>"' for c in attrs["emoji"])
    ):
        raise CodecError("提示块 emoji 值不安全")
    for name in ("background-color", "border-color", "text-color"):
        if name not in attrs:
            continue
        pat = (
            rf"(?:gray|(?:light|medium)-{_COLOR}|rgb\([0-9]{{1,3}}, ?[0-9]{{1,3}}, ?[0-9]{{1,3}}\))"
            if name == "background-color"
            else rf"(?:{_COLOR}|rgb\([0-9]{{1,3}}, ?[0-9]{{1,3}}, ?[0-9]{{1,3}}\))"
        )
        if not re.fullmatch(pat, attrs[name]):
            raise CodecError("提示块的颜色不能按原值写回")
    if (el.text or "").strip() or not len(el):
        raise CodecError("提示块应包含有序的段落子块")
    for child in el:
        if child.tag != "p" or (child.tail or "").strip():
            raise CodecError("当前仅支持提示块内的段落")
        _attrs(child, set())
        _runs(child)


def _runs(el: ET.Element) -> None:
    for child in el:
        if child.tag == "cite":
            _safe_cite(child)
        elif child.tag in {"b", "em", "del", "code", "br"}:
            _attrs(child, set())
            if child.tag == "br" and (len(child) or child.text):
                raise CodecError("提示块换行不能含内容")
            _runs(child)
        else:
            raise CodecError(f"提示块中不支持 <{child.tag}>，不执行或下载资源")


def _ordered(el: ET.Element) -> ET.Element:
    """Rebuild and sort attributes: even ET.tostring(child) includes child.tail."""
    out = ET.Element(el.tag, dict(sorted(el.attrib.items())))
    out.text = None if el.tag == "callout" else el.text
    for child in el:
        item = _ordered(child)
        out.append(item)
        item.tail = None if el.tag == "callout" else child.tail
    return out


def _rich_token(el: ET.Element) -> Token:
    token = Token("iris_rich", "", 0)
    token.meta["node"] = _ordered(el)
    return token


def _callout(
    raw: str, emit: Callable[[Iterable[Token], ET.Element], None]
) -> ET.Element:
    # The extractor also saves a standalone callout around Markdown paragraphs.
    # Do not promote Markdown inside literal XML <p> or fenced code to native tags.
    raw = raw.strip()
    if "<!" in raw or "<?" in raw:
        raise CodecError("提示块中含不支持的 XML 声明或注释")
    if re.fullmatch(r"<callout\b[^<>]*>\n[\s\S]*\n</callout>", raw):
        start, body = raw.split("\n", 1)
        body = body.removesuffix("\n</callout>")
        if not body.lstrip().startswith("<p"):
            el = _fragment(start + "</callout>")
            env: dict = {}
            md = parser()
            register_rich(md)

            # Imported teaching notes use a bold Chinese paragraph label whose
            # final fullwidth colon prevents CommonMark from closing emphasis.
            def label(state: StateInline, silent: bool) -> bool:
                match = (
                    re.match(r"\*\*([\w\u4e00-\u9fff]{1,40}：)\*\*", state.src)
                    if state.pos == 0
                    else None
                )
                if match is None:
                    return False
                if not silent:
                    state.push("strong_open", "strong", 1)
                    state.push("text", "", 0).content = match[1]
                    state.push("strong_close", "strong", -1)
                state.pos = match.end()
                return True

            md.inline.ruler.before("emphasis", "iris_callout_label", label)
            tokens = md.parse(body, env)
            if env.get("references"):
                raise CodecError("提示块中不能丢弃 Markdown 引用定义")
            if any(t.type == "html_block" for t in tokens):
                raise CodecError("提示块中不支持嵌套 HTML 块")
            emit(tokens, el)
            _safe_callout(el)
            return el
    el = _fragment(raw)
    if el.tag != "callout":
        raise CodecError("无效的提示块")
    _safe_callout(el)
    return el


_BOLD_CITE = re.compile(
    r"""\*\*(<cite\s+(?:[^<>"']|"[^"<>]*"|'[^'<>]*')*?(?:/>|></cite>))\*\*"""
)


def register_rich(md: MarkdownIt) -> None:
    # CommonMark treats '<' as punctuation, so '汉字**<cite .../>**' can
    # otherwise become literal asterisks. Parse this one exporter construct;
    # escaped delimiters and code spans are still handled by their own rules.
    def bold_cite(state: StateInline, silent: bool) -> bool:
        m = _BOLD_CITE.match(state.src, state.pos, state.posMax)
        if not m:
            return False
        el = _fragment(m[1])
        _safe_cite(el)
        if not silent:
            state.push("strong_open", "strong", 1)
            token = state.push("iris_rich", "", 0)
            token.meta["node"] = _ordered(el)
            state.push("strong_close", "strong", -1)
        state.pos = m.end()
        return True

    md.inline.ruler.before("emphasis", "iris_bold_cite", bold_cite)


def rich_tokens(
    tokens: Iterable[Token], emit: Callable[[Iterable[Token], ET.Element], None]
) -> Iterator[Token]:
    items = list(tokens)
    i = 0
    while i < len(items):
        tok = items[i]
        if (
            tok.type == "paragraph_open"
            and i + 2 < len(items)
            and items[i + 1].type == "inline"
            and items[i + 2].type == "paragraph_close"
            and items[i + 1].content.startswith("<callout ")
            and items[i + 1].content.rstrip().endswith("</callout>")
        ):
            yield _rich_token(_callout(items[i + 1].content, emit))
            i += 3
            continue
        if tok.type == "html_block" and re.match(r"<table(?:\s|>)", tok.content):
            yield _rich_token(parse_native_table(tok.content))
        elif tok.type == "html_block" and tok.content.startswith("<callout "):
            yield _rich_token(_callout(tok.content, emit))
        elif tok.type in ("html_inline", "html_block") and tok.content.startswith(
            "<cite "
        ):
            raw = tok.content.strip()
            if not raw.endswith(("/>", "</cite>")):
                if (
                    i + 1 >= len(items)
                    or items[i + 1].type != "html_inline"
                    or items[i + 1].content != "</cite>"
                ):
                    raise CodecError("文档引用中出现内容或缺少关闭标签")
                i += 1
                raw += "</cite>"
            node = _fragment(raw)
            _safe_cite(node)
            yield _rich_token(node)
        else:
            yield tok
        i += 1


def normalized_callout(el: ET.Element) -> dict[str, str]:
    attrs = dict(el.attrib)
    if (
        attrs.get("emoji") in {"📌", "📚", "💡"}
        and attrs.get("background-color") == "rgb(255,245,235)"
        and attrs.get("border-color") == "rgb(255,186,107)"
    ):
        # Exact full-detail expansion verified for these emoji; never strip a
        # partial or unrecognized palette. Re-uploading emoji-only restores it.
        del attrs["background-color"], attrs["border-color"]
    return attrs


def rich_markdown(el: ET.Element) -> str:
    # Identity/layout defaults only. Other attrs are retained or rejected rather
    # than silently lost. Note content cannot supply IDs to overwrite a block.
    copy = _ordered(el)
    for child in copy.iter():
        if child.tag in ("p", "callout"):
            child.attrib.pop("id", None)
            child.attrib.pop("block-id", None)
        if child.tag == "p" and child.get("align") == "left":
            del child.attrib["align"]
    if el.tag == "callout":
        copy.attrib = normalized_callout(copy)
        if (el.text or "").strip() or any((child.tail or "").strip() for child in el):
            raise CodecError("提示块的段落之外有文字")
        _safe_callout(copy)
    else:
        _safe_cite(copy)
    return ET.tostring(copy, encoding="unicode", short_empty_elements=False)
