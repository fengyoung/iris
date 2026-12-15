"""Separate current mail before resolving attachments. No I/O."""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag


def _list_text(tag: Tag) -> str:
    ordered = tag.name == "ol"
    start = str(tag.get("start", "1"))
    number = (
        int(start) if start.isascii() and start.isdigit() and len(start) <= 6 else 1
    )
    rows = []
    parent_indent = ""
    for child in tag.children:
        if not isinstance(child, Tag) or child.name != "li":
            extra = _render(child).strip()
            if extra:
                # Lark nests ol/ul as a sibling *after* the parent li, rather
                # than inside it. The indentation still belongs to that li.
                if (
                    isinstance(child, Tag)
                    and child.name in ("ol", "ul")
                    and parent_indent
                ):
                    extra = "\n".join(
                        parent_indent + part if part.strip() else ""
                        for part in extra.splitlines()
                    )
                rows.append(extra)
            continue
        value = str(child.get("value", str(number)))
        if ordered and value.isascii() and value.isdigit() and len(value) <= 6:
            number = int(value)
        prefix = f"{number}. " if ordered else "- "
        parent_indent = " " * len(prefix)
        inner = "".join(_render(n) for n in child.children).strip()
        parts = inner.splitlines() or [""]
        rows.append(prefix + parts[0])
        rows.extend(
            " " * len(prefix) + part if part.strip() else "" for part in parts[1:]
        )
        number += 1
    return "\n\n" + "\n".join(rows) + "\n\n"


def _table_text(tag: Tag) -> str:
    rows: list[list[str]] = []
    header = False
    for tr in tag.find_all("tr"):
        if tr.find_parent("table") is not tag:
            continue
        cells = tr.find_all(["td", "th"], recursive=False)
        if not cells:
            continue
        if not rows:
            header = all(cell.name == "th" for cell in cells)
        rows.append(
            [
                re.sub(
                    r"\s*\n+\s*",
                    " / ",
                    "".join(_render(n) for n in cell.children).strip(),
                ).replace("|", r"\|")
                for cell in cells
            ]
        )
    if not rows:
        return tag.get_text(" ", strip=True)
    width = max(map(len, rows))
    if not header:
        rows.insert(0, [""] * width)  # no invented headings, first data row stays data
    rows.insert(1, ["---"] * width)
    body = "\n".join(
        "| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows
    )
    caption = tag.find("caption", recursive=False)
    return (
        "\n\n" + (_render(caption).strip() + "\n\n" if caption else "") + body + "\n\n"
    )


def _render(node) -> str:
    if isinstance(node, Comment):
        return ""
    if isinstance(node, NavigableString):
        return re.sub(r"[\t\r\n ]+", " ", str(node))
    if not isinstance(node, Tag):
        return ""
    if node.name in ("ul", "ol"):
        return _list_text(node)
    if node.name == "table":
        return _table_text(node)
    if node.name == "br":
        return "  \n"
    inner = "".join(_render(n) for n in node.children)
    if re.fullmatch(r"h[1-6]", node.name):
        return "\n\n" + "#" * int(node.name[1]) + " " + inner.strip() + "\n\n"
    if node.name in (
        "p",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "blockquote",
    ):
        return "\n\n" + inner.strip() + "\n\n" if inner.strip() else ""
    return inner


_HEADER = re.compile(
    r"(?:\bFrom|发件人)\s*[:：].{0,350}?(?:Date|Sent|日期|发送时间|时间)\s*[:：].{0,1200}?(?:Subject|主题|收件人|To)\s*[:：]",
    re.I | re.S,
)
# NetEase Mail Master labels often have no colon, including in flattened text.
_LOCALIZED = re.compile(
    r"发件人\s+.{1,250}?\s+发送日期\s+.{1,200}?\s+收件人\s+.{1,1200}?\s+主题\s+", re.S
)
_ATTRIBUTION = re.compile(
    r"(?im)^\s*(?:-{2,}\s*(?:Original Message|Forwarded message|原始邮件|转发邮件)\s*-{2,}|On [^\n]{1,300} wrote:|在[^\n]{1,240}(?:写道|写到)[：:])"
)
_QUOTE = '.history-quote-wrapper, [id^="lark-mail-quote-"], .gmail_quote, .yahoo_quoted, .ntes-mailmaster-quote, .lark-mail-quote, .lark_mail_quote, blockquote[type=cite], [data-type="reply-quote"]'
_SIGNATURE = '.gmail_signature, .lark-mail-signature, [data-smartmail="gmail_signature"], #Signature'


def _cid(value):
    return unquote(str(value or "")).strip().strip("<>").casefold()


def _split(text):
    starts = [
        m.start()
        for rx in (_HEADER, _LOCALIZED, _ATTRIBUTION)
        if (m := rx.search(text))
    ]
    return (text[: min(starts)].rstrip(), True) if starts else (text.strip(), False)


def _signature_asset(img: Tag, src: str) -> bool:
    """Known webmail contact-card assets, only in table context. Never fetch URLs."""
    if not src.startswith('https://') or img.find_parent('table') is None:
        return False
    try:
        url = urlsplit(src)
    except ValueError:
        return False
    if url.netloc == 'rescdn.qqmail.com':
        return url.path in {
            '/node/wwqy/qymng/style/images/sass/independent/card_verify.png',
            '/node/wwqy/qymng/style/images/sass/independent/card_logo.png',
        }
    if url.netloc == 'mail-online.nosdn.127.net':
        return url.path == '/qiyelogo/defaultAvatar.png'
    return (url.netloc == 'exmail.qq.com' and url.path == '/cgi-bin/setting_qrcode_card'
            and img.find_parent('table', class_='preview_table') is not None)


def _html(html, attachments):
    soup = BeautifulSoup(html, "html.parser")
    history = False
    review = ""
    for node in soup.select("script, style, head, " + _SIGNATURE):
        node.decompose()
    for node in soup.select(_QUOTE):
        if node.parent is None:
            continue
        history = True
        if any(
            str(s).strip()
            for s in node.find_all_next(string=True)
            if node not in s.parents
        ):
            review = "历史引用后存在正文，需核对穿插回复"
        node.decompose()
    images = []
    prefix = "WR图"
    while "〔" + prefix in soup.get_text():
        prefix += "x"
    for index, img in enumerate(soup.find_all("img")):
        src = str(img.get("src") or "")
        if _signature_asset(img, src):
            img.decompose()
            continue
        cid = _cid(src[4:]) if src.lower().startswith("cid:") else ""
        matches = {
            a.get("id")
            for a in attachments
            if cid and _cid(a.get("cid")) == cid and a.get("id")
        }
        token = f"〔{prefix}-{index}〕"
        images.append(
            dict(
                token=token,
                cid=cid,
                attachment_id=next(iter(matches)) if len(matches) == 1 else "",
            )
        )
        img.replace_with(token)
    for a in soup.find_all("a", href=True):
        href = str(a["href"])
        if href.startswith(("https://", "http://")) and href not in a.get_text():
            a.append(" " + href)
    content, cut = _split(_render(soup))
    return content, [i for i in images if i["token"] in content], history or cut, review


def extract_current(message: dict) -> dict:
    html = message.get("body_html") or ""
    plain = message.get("body_plain_text") or message.get("body_text") or ""
    attachments = message.get("attachments") or []
    images, review = [], ""
    if html.strip():
        content, images, history, review = _html(html, attachments)
        if not content.strip() and not history and plain:
            content, history = _split(plain)
            html = ""
    else:
        content, history = _split(plain)
    # Mail is inert text. Only the archive renderer may create embeds/links.
    # Bare public http(s) URLs remain readable (including actual link-only reports).
    content = content.replace("<", "&lt;").replace(">", "&gt;")
    content = content.replace("[", "&#91;").replace("]", "&#93;")
    content = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", content).strip()
    reply = bool(
        re.match(r"(?i)^\s*(?:re|回复|答复)\s*[:：]", message.get("subject", ""))
        or message.get("references")
    )
    if not history and re.search(
        r"(?im)^(?:&gt;|-{2,}\s*(?:原邮件|转发信息)|发件人[：:]|From:\s+.*@)", content
    ):
        review = "疑似历史引用但无完整边界，待核对"
    if reply and not history:
        review = "回复邮件未能确认引用边界"
    if history and (
        not content
        or re.fullmatch(r"(?:请)?(?:见下[方面]|见附件|见下文)[。！!\s]*", content)
    ):
        review = "无可确认的本期正文"
    used = {i["attachment_id"] for i in images}
    unknown = 0
    for a in attachments:
        if (
            not str(a.get("content_type", "")).startswith("image/")
            or a.get("id") in used
        ):
            continue
        if (
            not history
            and not reply
            and not a.get("is_inline")
            and not a.get("cid")
            and a.get("id")
        ):
            token = f"〔WR附件-{len(images) + 1}〕"
            images.append(dict(token=token, cid="", attachment_id=a["id"]))
            content += "\n" + token
        elif (
            not html
            or not a.get("cid")
            or _cid(a["cid"]) not in unquote(html).casefold()
        ):
            unknown += 1
    visible = content
    for image in images:
        visible = visible.replace(image["token"], "")
    if not visible.strip() and not any(img["attachment_id"] for img in images):
        review = "无可确认的本期正文或图片"
    return dict(
        content=content,
        content_source="html" if html else "text",
        history_removed=history,
        review_reason=review,
        images=images,
        image_review_count=unknown,
        has_images=bool(images),
        has_attachments=bool(attachments),
        attachment_count=len(attachments),
        needs_advanced_model=bool(images) or len(content) < 100,
    )
