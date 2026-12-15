"""Synthetic fixtures only: current text, inline assets and recoverable archive state."""

import base64
import io
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image

from iris.feishu.weekly_body import extract_current
from iris.feishu.weekly_images import image_describer, render_images
from scripts import extract_weekly_reports as ewr


def _png():
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, format="PNG")
    return buf.getvalue()


def _mail():
    photos = [
        dict(
            id=str(i),
            cid=f"A{i}",
            filename="x.png",
            content_type="image/png",
            is_inline=True,
        )
        for i in range(9)
    ]
    old = "".join(f'<img src="cid:A{i}">' for i in range(1, 9))
    return dict(
        attachments=photos,
        body_html=f'<p>本期工作</p><img src="cid:a0"><p>本期末段</p><div class="history-quote-wrapper"><div id="lark-mail-quote-123">往期内容{old}</div></div>',
        date=datetime(2026, 12, 11),
        message_id="msg",
        sender_name="示例",
        subject="本周周报",
    )


def test_history_images_not_fetched_nor_flagged():
    report = extract_current(_mail())
    assert (
        report["history_removed"]
        and not report["review_reason"]
        and report["image_review_count"] == 0
    )
    assert "往期" not in report["content"] and "本期末段" in report["content"]
    assert [i["attachment_id"] for i in report["images"]] == ["0"]


@pytest.mark.parametrize(
    "body",
    [
        "本周指标对照 11 月完成量。 From: User <a@b.c> Date: Friday Subject: 周报 旧内容",
        "本周指标对照 11 月完成量。\n发件人：作者\n发送时间：昨天\n收件人：组\n旧内容",
    ],
)
def test_quoted_header_with_body_comparison(body):
    r = extract_current({"body_plain_text": body})
    assert r["content"] == "本周指标对照 11 月完成量。" and not r["review_reason"]


@pytest.mark.parametrize(
    "msg",
    [
        dict(subject="Re: 周报", body_text="无法定位边界"),
        dict(body_text="见下方 From: abc Date: 12月1日 To: b 旧内容"),
        dict(body_html='新<div class="gmail_quote">历史</div>补充'),
    ],
)
def test_uncertain_requires_review(msg):
    assert extract_current(msg)["review_reason"]


def test_ordinary_quote_and_remote_images():
    msg = dict(
        body_html='<p>本期</p><blockquote>主动引用上期变化</blockquote><img src="https://example.com/p"><div class="gmail_signature"><img src="cid:sign"></div>'
    )
    r = extract_current(msg)
    assert (
        "主动引用" in r["content"]
        and len(r["images"]) == 1
        and not r["images"][0]["attachment_id"]
    )


def test_no_network_for_remote_and_reuse_and_original(tmp_path):
    msg = _mail()
    msg["body_html"] = (
        '<p>之前</p><img src="cid:A0"><img src="cid:A0"><img src="cid:A1"><img src="https://example.com/p"><p>之后</p>'
    )
    r = extract_current(msg)
    calls = []
    data = _png()

    def download(mid, key):
        calls.append(key)
        return data

    text, records = render_images(r, "msg", "stem", tmp_path, download)
    assert (
        calls == ["0", "1"] and text.count("![[Pic/stem/") == 3 and "原图未取得" in text
    )
    files = list((tmp_path / "stem").iterdir())
    assert len(files) == 1 and files[0].read_bytes() == data
    text, records = render_images(
        r, "msg", "stem", tmp_path, download, lambda path: "示例标注", records
    )
    assert calls == ["0", "1"] and text.count("示例标注") == 3
    assert text.index("之前") < text.index("示例标注") < text.index("之后")


def test_formal_retry_and_dedup(tmp_path, monkeypatch):
    monkeypatch.setattr(ewr, "PROCESSED_STATE_PATH", tmp_path / "state.json")
    attempts = []

    def download(mid, key):
        attempts.append(key)
        if len(attempts) <= 2:
            raise TimeoutError
        return _png()

    monkeypatch.setattr(ewr, "download_weekly_image", download)
    root = tmp_path / "SOURCE" / "07-成员周报"
    gen = ewr.WeeklyReportMarkdownGenerator(str(root), "{date}-周报-w{week}-{name}.md")
    args = SimpleNamespace(force=False, skip_ai=True)
    ewr._process_one_report(_mail(), None, gen, args)
    (path,) = list(root.rglob("*.md"))
    assert "原图未取得" in path.read_text()
    ewr._process_one_report(_mail(), None, gen, args)
    data = path.read_text()
    assert "待解析" in data and "往期内容" not in data and "![[Pic/" in data
    (photo,) = list((tmp_path / "Pic" / path.stem).iterdir())
    assert photo.read_bytes() == _png()
    assert (
        ewr._process_one_report(_mail(), None, gen, args) is None and len(attempts) == 3
    )
    photo.unlink()
    ewr._process_one_report(_mail(), None, gen, args)
    assert photo.exists() and len(attempts) == 4
    assert list(root.rglob("*.md")) == [path]
    path.write_text("人工修订")
    with pytest.raises(ValueError, match="人工修改"):
        ewr._process_one_report(_mail(), None, gen, args)


def test_describe_sends_actual_image(tmp_path):
    asset = tmp_path / "test.png"
    asset.write_bytes(_png())

    def generate(parts, **kwargs):
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert base64.b64decode(parts[1]["image_url"]["url"].split(",")[1]).startswith(
            b"\x89PNG"
        )
        return " 图片内容 "

    assert (
        image_describer(SimpleNamespace(generate_multimodal=generate))(asset)
        == "图片内容"
    )


def test_empty_template_plain_fallback_and_unknown_only_review():
    r = extract_current(
        {"body_html": "<html><body></body></html>", "body_plain_text": "本期原文"}
    )
    assert r["content"] == "本期原文" and not r["review_reason"]
    assert extract_current(
        {"attachments": [{"cid": "unbound", "content_type": "image/png"}]}
    )["review_reason"]


def test_lists_tables_and_literal_embeds():
    mail = {
        "body_html": "<ol><li>前</li><li>后</li></ol><table><tr><td>列1</td><td>列2</td></tr></table>![[非提取图]] [点我](file:///private/x)"
    }
    r = extract_current(mail)
    assert (
        "1. 前" in r["content"]
        and "2. 后" in r["content"]
        and "列1 | 列2" in r["content"]
    )
    assert "![[" not in r["content"] and "[点我](" not in r["content"]


def test_non_lark_quote_and_plain_incomplete_headers():
    r = extract_current(
        {
            "body_html": '本期<div class="J-reply ntes-mailmaster-quote">旧内容<img src="cid:old"></div>'
        }
    )
    assert r["history_removed"] and not r["images"] and r["content"] == "本期"
    assert extract_current({"body_plain_text": "本期内容\nFrom: a@x.test\n旧资料"})[
        "review_reason"
    ]
