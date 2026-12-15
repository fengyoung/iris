"""Synthetic mails only: formatting, placement and body-only quality checks."""

import pytest

from iris.feishu.weekly_body import extract_current
from iris.feishu.weekly_structure import check_structure


def test_semantic_html_and_image_position():
    data = extract_current(
        {
            "body_html": """<section><h2>本周工作</h2><p>第一段<br>第二行</p><p>说明<img src="cid:abc">结论。</p><ol start="3"><li>项目<ul><li>子项</li></ul></li><li>下一项</li></ol></section>""",
            "attachments": [{"id": "img", "cid": "abc"}],
        }
    )
    text = data["content"]
    assert text.startswith("## 本周工作\n\n第一段  \n第二行\n\n说明")
    token = data["images"][0]["token"]
    assert "说明" + token + "结论。" in text
    assert "3. 项目" in text and "\n   - 子项" in text and "\n4. 下一项" in text


def test_table_has_header_and_preserves_nonheader_first_row():
    html = "<table><caption>样本</caption><tr><th>项目</th><th>数值</th></tr><tr><td>A|B</td><td>10%</td></tr></table><table><tr><td>C</td><td>42</td></tr></table>"
    text = extract_current({"body_html": html})["content"]
    assert "样本\n\n| 项目 | 数值 |\n| --- | --- |\n| A\\|B | 10% |" in text
    assert "|  |  |\n| --- | --- |\n| C | 42 |" in text


def test_plain_text_not_divided_on_punctuation_or_guessed_headers():
    original = "本周工作总结：A：比上周好；B：仍未上线。下周计划：继续观察。"
    assert extract_current({"body_plain_text": original})["content"] == original


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("〔WR图-0〕\n\n![[Pic/稿/01.png]]\n\n> 图片说明：图解", "empty"),
        ("发布完成，待核对一项。", "short"),
        ("## 本周进展\n\n确认时间。\n\n## 下周计划\n\n继续跟进。", "structured"),
        ("- 修订\n- 检查", "structured"),
        ("首段。\n\n次段。", "structured"),
        ("甲" * 400, "needs_structure"),
        (("甲" * 60 + "\n") * 7, "needs_structure"),
        ("本周工作总结：" + "甲" * 125, "needs_structure"),
        ("本期情况。\n\n" + "乙" * 410 + "\n\n小结。", "needs_structure"),
    ],
)
def test_status(text, status):
    assert check_structure(text)["status"] == status


def test_realistic_verbose_table_url_and_cells():
    assert (
        check_structure(
            "| 名称 | 结果 |\n| --- | --- |\n| 项目 | https://example.test/"
            + "z" * 500
            + " |"
        )["status"]
        == "structured"
    )
    assert (
        check_structure(
            "| 名称 | 结果 |\n| --- | --- |\n| 项目 | " + "长" * 500 + " |"
        )["status"]
        == "needs_structure"
    )


def test_one_verbose_item_does_not_invalidate_organized_list():
    rows = ["- " + "项" * 410] + ["- 说明"] * 13
    assert check_structure("\n".join(rows))["status"] == "structured"
    assert check_structure(rows[0])["status"] == "needs_structure"
    assert check_structure("\n".join(rows[:1] + rows))["status"] == "needs_structure"


def test_lark_sibling_lists_keep_visible_levels_and_sequence():
    body = '<ol><li>A</li><ol style="margin-left:24px"><li>B</li><ul><li>C</li></ul></ol><li>D</li></ol>'
    assert (
        extract_current({"body_html": body})["content"]
        == "1. A\n   1. B\n      - C\n2. D"
    )
