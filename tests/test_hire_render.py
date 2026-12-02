"""Exercise Markdown and printable-note identity without provider traffic."""

from pathlib import Path
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from hire_render import render_markdown, pdf_notes  # noqa: E402
from hire_annotate import questions  # noqa: E402


@pytest.mark.parametrize(("n", "light"), [(4, True), (10, False), (12, False)])
def test_render_keeps_the_same_questions_and_printable_anchors(n, light):
    evidence = {"E1": "我设计排序特征。"}
    qs = [
        dict(
            qid=f"Q{i + 1}",
            dimension="D1",
            hypothesis=f"H{1 + i % (2 if light else 3)}",
            question=f"请说明第{i + 1}项个人决策？",
            listen="明确责任和范围",
            followup="若独立负责，如何验证？",
            red_flag="只报团队成果",
            focus="核实责任边界",
            anchor_evidence=("E1" if i == 0 else None),
            annotate=i < 3,
        )
        for i in range(n)
    ]
    plan = dict(
        questions=qs,
        hypotheses=[
            dict(id=f"H{i + 1}", claim="核实主要职责", impact="修正维度评分")
            for i in range(2 if light else 3)
        ],
    )
    dims = {
        f"D{i + 1}": dict(name=f"维度{i + 1}", weight=20, anchor="独立完成")
        for i in range(5 if light else 6)
    }
    job = dict(
        id="SYNTH",
        title="合成岗位",
        dimensions=dims,
        track="轻量" if light else "标准",
        gates={"G1": "独立实验"},
    )
    a = dict(
        dimensions={k: dict(score=None, reason="缺证据") for k in dims},
        score=None,
        gates={"G1": dict(status="unknown", reason="未披露")},
        gate_status="unknown",
        confidence="低",
        band="待核验",
        level="L1",
    )
    trace = dict(
        model="responded", selected_role="adv_model", matched_rule="test", fallback=True
    )
    md = render_markdown(
        plan, job, a, date="20990101", audit={"assessment": trace, "plan": trace}
    )
    selected = pdf_notes(plan, evidence)
    extracted = questions(md)
    assert [extracted[x["qid"]] for x in selected] == [q["question"] for q in qs[:3]]
    assert [x["anchor"] for x in selected] == [evidence["E1"], None, None]
    lo, hi = (55, 75) if light else (110, 135)
    assert lo <= len(md.splitlines()) <= hi
    assert "证据不足" in md and "（回退）" in md and "responded" in md
