"""Deterministic, local presentation of validated Iris hiring assessments."""

from __future__ import annotations

import html
from typing import Any


def _line(value: Any) -> str:
    # Treat model strings as plain text, never embed HTML/images from a resume.
    return html.escape(" ".join(str(value).split()), quote=False).translate(
        str.maketrans({"|": "｜", "[": "［", "]": "］", "`": "｀"})
    )


def pdf_notes(plan: dict, evidence: dict) -> list:
    """No second model pass or invented anchors. Question text comes from Markdown."""
    return [
        dict(
            qid=q["qid"],
            focus=q["focus"],
            anchor=evidence[q["anchor_evidence"]] if q["anchor_evidence"] else None,
        )
        for q in plan["questions"]
        if q["annotate"]
    ]


def _schedule(questions, minutes):
    light = minutes == 25
    ids = [q["qid"] for q in questions]
    groups = (
        [
            (5, "经历与职责", ids[:1]),
            (8, "规则与边界", ids[1:2]),
            (8, "实际能力", ids[2:3]),
            (4, "核验与收尾", ids[3:]),
        ]
        if light
        else [
            (5, "项目定位", ids[:1]),
            (18, "简历深挖", ids[1:4]),
            (20, "岗位能力", ids[4:-2]),
            (12, "场景应用", ids[-2:]),
            (5, "反向提问与收尾", []),
        ]
    )
    if minutes == 45:
        groups = [
            (3, "项目定位", ids[:1]),
            (14, "简历深挖", ids[1:3]),
            (15, "岗位能力", ids[3:-2]),
            (9, "场景应用", ids[-2:]),
            (4, "反向提问与收尾", []),
        ]
    return [
        f"| {phase} | {minutes} | {'、'.join(group) or '面试官留白'} |"
        for minutes, phase, group in groups
    ]


def _trace(trace):
    fallback = trace.get("fallback", trace.get("fallback_used"))
    label = {True: "（回退）", False: "（未回退）", None: "（回退无法判定）"}[fallback]
    return (
        " / ".join(
            _line(trace.get(k) or "未记录")
            for k in ("selected_role", "model", "matched_rule")
        )
        + label
    )


def render_markdown(
    plan: dict,
    job: dict,
    assessment_job: dict,
    *,
    date: str,
    audit: dict,
    minutes: int | None = None,
) -> str:
    """Render only; callers validate, then persist within their private transaction."""
    a = assessment_job
    qs = plan["questions"]
    dims = job["dimensions"]
    rated = a["dimensions"]
    light = job["track"] == "轻量"
    minutes = minutes or (25 if light else 60)
    selected = [q for q in qs if q["annotate"]]
    supported = [k for k in dims if rated[k]["score"] is not None]
    best = (
        max(supported, key=lambda k: (rated[k]["score"], dims[k]["weight"]))
        if supported
        else None
    )
    score = "证据不足" if a["score"] is None else f"{a['score']}/100"
    flags = [
        f"{k}：{_line(job['gates'][k])}（{_line(v['reason'])}）"
        for k, v in a["gates"].items()
        if v["status"] != "pass"
    ]
    lines = [
        f"# 面试方案 · {_line(job['title'])}",
        "",
        f"> 生成日期 {_line(date)} ｜ 目标岗位 `{job['id']}` ｜ {minutes} 分钟 ｜ {a['level'] or '职级待核验'}",
        f"> 简历匹配度 {score} ｜ {a['band']} ｜ 置信度 {a['confidence']} ｜ 硬门槛 {a['gate_status']}",
        f"> 评估（实际角色 / 上游模型 / 路由规则）：{_trace(audit['assessment'])}",
        f"> 出题（实际角色 / 上游模型 / 路由规则）：{_trace(audit['plan'])}",
        "",
        "## 一、面试前判断",
        "",
        "- 优势证据：" + (_line(rated[best]["reason"]) if best else "尚无可评分证据。"),
        "- 优先核查："
        + ("；".join(flags) if flags else "已知证据支持各门槛，仍需核实本人责任。"),
        "- 此次要判定：" + _line(plan["hypotheses"][0]["claim"]),
        "",
        "## 二、必须验证的假设",
        "",
        "| 假设 | 待核实的断言 | 若不成立的影响 | 对应题号 |",
        "|---|---|---|---|",
    ]
    for h in plan["hypotheses"]:
        refs = "、".join(q["qid"] for q in qs if q["hypothesis"] == h["id"])
        lines.append(
            f"| {h['id']} | {_line(h['claim'])} | {_line(h['impact'])} | {refs} |"
        )
    lines += [
        "",
        "## 三、面试节奏",
        "",
        "| 阶段 | 分钟 | 题号 |",
        "|---|---:|---|",
        *_schedule(qs, minutes),
        "",
        "## 四、提问清单",
        "",
    ]
    for q in qs:
        binding = " · ".join(
            x
            for x in (q["hypothesis"], q["dimension"], dims[q["dimension"]]["name"])
            if x
        )
        lines.append(f"### {q['qid']} ｜ {_line(binding)}")
        lines.extend(
            f"- **{label}**：{_line(q[key])}"
            for label, key in [
                ("问", "question"),
                ("听", "listen"),
                ("追问", "followup"),
                ("红旗", "red_flag"),
            ]
        )
        lines.append("")
    lines += [
        "## 五、现场评分卡",
        "",
        "| 维度 | 权重 | 5 分锚点 | 得分 | 面试证据 |",
        "|---|---:|---|---|---|",
    ]
    for key, d in dims.items():
        lines.append(
            f"| {key} {_line(d['name'])} | {d['weight']} | {_line(d['anchor'])} | | |"
        )
    lines += [
        "",
        "## 六、面试官决策口径",
        "",
        (
            "- 轻量场：两项假设成立且现场评分 ≥65 再讨论通过。"
            if light
            else "- 标准场：现场评分 ≥75、无维度低于 2 且硬门槛已核实，再讨论通过；60–74 分补验薄弱项。"
        ),
        "- 简历匹配分不是面试现场评分。没有证据的硬门槛保持待核验，不能直接视为不具备。",
        "- 最终决定由面试官作出。",
        "",
        "## 附录 · 速查卡",
        "",
        " | ".join(f"{q['qid']} {_line(q['focus'])}" for q in selected),
        "**红旗摘要**：" + " / ".join(_line(q["red_flag"]) for q in selected[:3]),
        "**优先提问**：",
    ]
    lines.extend(f"- {q['qid']}：{_line(q['question'])}" for q in selected[:3])
    if light or minutes == 45:
        # Short track is a field guide: remove only whitespace, not checks or questions.
        while len(lines) > (75 if light else 105) and "" in lines:
            lines.remove("")
    return "\n".join(lines) + "\n"
