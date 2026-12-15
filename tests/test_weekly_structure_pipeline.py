"""All archive writes go to tmp_path. No mail, model, or real image endpoints."""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import json
import pytest

from scripts import extract_weekly_reports as e


A = "项目甲：" + "准确率提升0.01%，价格为-2.75元，不代表生产指标。" * 7
B = "项目乙：" + "已完成42项测试，剩余8项等待上线，不应对外宣称交付。" * 7
C = "下个周期：" + "继续补充测试数据，但不提前扩大实验范围。" * 6
PLAN = [
    {"kind": "heading", "anchor": x} for x in ("项目甲：", "项目乙：", "下个周期：")
]


class Model:
    def __init__(self, plan=PLAN):
        self.plan = plan
        self.calls = 0

    def generate(self, prompt, **kwargs):
        self.calls += 1
        assert "JSON" in prompt and "下个周期" in prompt
        if self.plan is None:
            raise TimeoutError
        return SimpleNamespace(text=json.dumps(self.plan))


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "PROCESSED_STATE_PATH", tmp_path / "state.json")
    root = tmp_path / "SOURCE" / "周报"
    gen = e.WeeklyReportMarkdownGenerator(str(root), "{date}-周报-w{week}-{name}.md")

    def run(model=None, html=None, skip=False, force=False):
        mail = dict(
            message_id="id",
            subject="周报",
            sender_name="测试",
            date=datetime(2026, 12, 11),
            body_html=html or "",
            body_plain_text=A + B + C,
            attachments=[],
        )
        proc = e.AIReportProcessor(model) if model else None
        return e._process_one_report(
            mail, proc, gen, SimpleNamespace(skip_ai=skip, force=force)
        )

    return run


@pytest.mark.parametrize(
    "html", [None, f'<div>{A}<img src="cid:unknown">。{B}{C}</div>']
)
def test_layout_for_text_and_image(pipeline, html):
    model = Model()
    p = Path(pipeline(model, html))
    text = p.read_text()
    assert model.calls == 1 and "structure_status: ai_structured" in text
    body = text.split("## 周报内容\n", 1)[1]
    assert "### 项目甲：" in body and "### 项目乙：" in body
    assert A.replace("项目甲：", "") in body and B.replace("项目乙：", "") in body
    if html:
        assert (
            body.index("项目甲：") < body.index("原图未取得") < body.index("项目乙：")
        )
    assert pipeline(model, html) is None and model.calls == 1


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [{"kind": "rewrite", "anchor": "改为100%"}],
        [{"kind": "heading", "anchor": "准确率提升"}],
        [{"kind": "paragraph", "anchor": "8项等待上线"}],
    ],
)
def test_rejection_retry_and_human_edits(pipeline, bad):
    path = Path(pipeline(Model(bad)))
    before = path.read_text()
    assert A + B + C in before and "structure_status: needs_structure" in before
    assert pipeline(Model()) == str(path)
    assert "structure_status: ai_structured" in path.read_text()
    path.write_text("人工校订版本")
    with pytest.raises(ValueError, match="人工修改"):
        pipeline(Model(), force=True)
    assert path.read_text() == "人工校订版本"


def test_html_without_model_and_version_upgrade(pipeline, monkeypatch):
    html = "<h3>本周工作</h3><ul><li>第一部分</li><li>第二部分</li></ul>"
    path = Path(pipeline(skip=True, html=html))
    body = path.read_text()
    assert (
        "structure_status: structured" in body
        and "第一部分" in body
        and "第二部分" in body
    )
    assert pipeline(skip=True, html=html) is None
    monkeypatch.setattr(e, "STRUCTURE_VERSION", e.STRUCTURE_VERSION + 1)
    assert pipeline(skip=True, html=html) == str(path)


def test_long_source_is_never_truncated():
    class NoTruncation:
        def propose_structure(self, source):
            assert len(source) > 8000 and source.endswith("尾部标记")
            return []

    src = "长段文本。" * 2000 + "尾部标记"
    report = {"extracted": {"content": src}}
    e._structure_body(report, NoTruncation())
    assert (
        report["ai_content"] == src and report["structure_status"] == "needs_structure"
    )


def test_cache_only_accepted_steps_and_keep_on_later_failure(pipeline):
    bad_step = {"kind": "paragraph", "anchor": "不存在的原文不会被缓存"}
    p = Path(pipeline(Model([bad_step, *PLAN])))
    before = p.read_text()
    rec = json.loads(e.PROCESSED_STATE_PATH.read_text())["processed_ids"]["id"]
    assert rec["structure_plan"] == PLAN
    assert pipeline(Model(None), force=True) == str(p)
    assert p.read_text() == before
