"""Standalone contract tests; no private hiring files or model endpoints required."""

from copy import deepcopy

import pytest

from scripts.hire_contracts import (
    parse_catalog,
    validate_assessment,
    validate_evidence,
    validate_plan,
)


def _section(key, n=1, track="标准", dims=("建模", "实验"), weights=(60, 40)):
    rows = "\n".join(f"| {d} | {w} | 可验证的{d}例证 |" for d, w in zip(dims, weights))
    return f"""## {n} · 示例岗位 `{key}`
`示例族` · 组织私密名称（负责人 某甲）· 22 人 · **{track}** · 溯源 §5
**Gate**
1. 独立做过 AB 实验并能解释统计结论
2. 有量产经验
**维度**
| 维度 | 权重 | 5 分锚点 |
|---|---|---|
{rows}
"""


FACTS = {
    "E1": "独立设计 A/B 对照实验，按用户分流并计算置信区间。",
    "E2": "时长提升 1%。",
    "E3": "明确表示从未独立设计实验。",
}


def _row(key="ALG-A", status="pass", point=4):
    return {
        "job_id": key,
        "level": "L2",
        "gates": {
            "G1": {
                "status": status,
                "evidence": []
                if status == "unknown"
                else ["E1" if status == "pass" else "E3"],
                "reason": "实验说明",
            },
            "G2": {"status": "pass", "evidence": ["E2"], "reason": "落地效果"},
        },
        "dimensions": {
            "D1": {"score": point, "evidence": ["E1"], "reason": "模型设计"},
            "D2": {"score": None, "evidence": [], "reason": "简历不足"},
        },
    }


def _assess(row=None):
    return validate_assessment(
        {"jobs": [row or _row()]}, parse_catalog(_section("ALG-A")), FACTS
    )


def test_catalog_preserves_role_specific_rubrics_not_org_metadata():
    text = (
        _section("ALG-A")
        + _section("MGR", 2, "标准（管理向）", ("判断", "带队", "协作"), (40, 30, 30))
        + _section("DATA-ANNO", 3, "轻量")
    )
    c = parse_catalog(text)
    assert c["MGR"]["track"] == "标准" and c["DATA-ANNO"]["track"] == "轻量"
    assert [d["name"] for d in c["MGR"]["dimensions"].values()] == [
        "判断",
        "带队",
        "协作",
    ]
    assert c["ALG-A"]["dimensions"]["D1"] == {
        "name": "建模",
        "weight": 60,
        "anchor": "可验证的建模例证",
    }
    assert "某甲" not in str(c) and "22 人" not in str(c)
    for invalid in ("garbage", text + _section("MGR"), _section("A", weights=(30, 30))):
        with pytest.raises(ValueError):
            parse_catalog(invalid)


def test_verbatim_evidence_is_grounded_in_source():
    assert validate_evidence({"evidence": {"E1": "NDCG 提升"}}, "NDCG\n提升") == {
        "E1": "NDCG 提升"
    }
    with pytest.raises(ValueError):
        validate_evidence({"evidence": {"E1": "提高33%"}}, "提高3%")
    with pytest.raises(ValueError):
        validate_evidence({"evidence": {"E0": "a"}}, "a")


@pytest.mark.parametrize(
    "gate,dim,val",
    [
        ("G1", "status", "unknown_status"),
        ("G1", "evidence", []),
        ("G1", "evidence", ["NOPE"]),
        ("G1", "evidence", ["E2"]),
        ("D1", "score", True),
        ("D1", "score", 6),
        ("D1", "evidence", []),
    ],
)
def test_reject_invalid_claims(gate, dim, val):
    r = _row()
    r["gates" if gate.startswith("G") else "dimensions"][gate][dim] = val
    with pytest.raises(ValueError):
        _assess(r)


def test_explicit_first_person_experiment_ownership_is_valid():
    facts = dict(
        FACTS, E1="本人设计并执行线上 A/B 实验，按用户分流并基于置信区间解释结果。"
    )
    checked = validate_assessment(
        {"jobs": [_row()]}, parse_catalog(_section("ALG-A")), facts
    )
    assert checked["jobs"]["ALG-A"]["gates"]["G1"]["status"] == "pass"


def test_unknown_is_never_failure_and_project_lift_is_not_independent_ab_proof():
    r = _row(status="unknown")
    out = _assess(r)
    assert (
        out["jobs"]["ALG-A"]["gate_status"] == "unknown"
        and not out["ranking"]
        and out["needs_confirmation"]
    )
    r["gates"]["G1"] = {"status": "fail", "reason": "未披露", "evidence": ["E2"]}
    with pytest.raises(ValueError):
        _assess(r)
    r["gates"]["G1"] = {"status": "fail", "reason": "反证", "evidence": []}
    with pytest.raises(ValueError):
        _assess(r)
    r["gates"]["G1"]["evidence"] = ["E3"]
    assert _assess(r)["jobs"]["ALG-A"]["band"] == "不推荐"


def test_scoring_na_weight_and_evidenced_zero_are_distinct():
    r = _row(point=4)
    assert _assess(r)["jobs"]["ALG-A"]["score"] == 80
    r["dimensions"]["D2"] = {"score": 0, "reason": "直接反例", "evidence": ["E3"]}
    job = _assess(r)["jobs"]["ALG-A"]
    assert (job["score"], job["band"], job["covered_weight"]) == (48, "不匹配", 100)
    r["dimensions"] = {
        d: {"score": None, "reason": "未知", "evidence": []} for d in r["dimensions"]
    }
    job = _assess(r)["jobs"]["ALG-A"]
    assert job["score"] is None and job["confidence"] == "低"
    r["total"] = 100
    with pytest.raises(ValueError):
        _assess(r)


def test_rank_confirmation_cutoff_scope_and_completeness():
    c = parse_catalog(_section("A") + _section("B", 2))
    a, b = _row("A"), _row("B")
    out = validate_assessment({"jobs": [b, a]}, c, FACTS)
    assert (
        out["ranking"] == ["A", "B"]
        and out["selected_job"] is None
        and out["needs_confirmation"]
    )
    b["dimensions"]["D1"]["score"] = 3
    assert validate_assessment({"jobs": [b, a]}, c, FACTS)["selected_job"] == "A"
    assert (
        validate_assessment({"jobs": [b]}, c, FACTS, target="B")["selected_job"] == "B"
    )
    for bad in ([a], [a, a], [a, _row("X")]):
        with pytest.raises(ValueError):
            validate_assessment({"jobs": bad}, c, FACTS)


@pytest.mark.parametrize(
    "experiment",
    [
        "未注明谁设计实验、如何分流或是否显著。",
        "团队在 A/B 实验中验算置信区间。",
        "从未独立设计A/B实验，不清楚统计检验。",
    ],
)
def test_cannot_splice_unrelated_ownership_and_experiment_keywords(experiment):
    facts = {"E1": "独立设计特征工程。", "E2": experiment}
    row = _row()
    row["gates"]["G1"]["evidence"] = ["E1", "E2"]
    with pytest.raises(ValueError, match="unknown"):
        validate_assessment({"jobs": [row]}, parse_catalog(_section("ALG-A")), facts)


def test_confidence_is_local_and_requires_cited_axes_for_high():
    r = _row()
    r["confidence_evidence"] = {
        "quantified": ["E2"],
        "ownership": ["E1"],
        "technical": ["E1"],
    }
    assert _assess(r)["jobs"]["ALG-A"]["confidence"] == "高"
    r["confidence_evidence"]["ownership"] = []
    assert _assess(r)["jobs"]["ALG-A"]["confidence"] == "中"
    r["confidence_evidence"]["technical"] = []
    assert _assess(r)["jobs"]["ALG-A"]["confidence"] == "低"
    r["confidence_evidence"]["technical"] = ["E99"]
    with pytest.raises(ValueError):
        _assess(r)


@pytest.mark.parametrize("count", [8, 9])
def test_short_standard_interview(count):
    job = parse_catalog(_section("X"))["X"]
    plan = _plan()
    plan["questions"] = plan["questions"][:count]
    assert validate_plan(plan, job, FACTS, minutes=45) == plan
    with pytest.raises(ValueError):
        validate_plan(plan, job, FACTS, minutes=60)
    with pytest.raises(ValueError):
        validate_plan(_plan(), job, FACTS, minutes=45)


@pytest.mark.parametrize(
    "track,minutes",
    [("标准", 25), ("标准", 30), ("轻量", 60), ("轻量", 45), ("标准", 45.0)],
)
def test_reject_invalid_track_minutes(track, minutes):
    job = parse_catalog(_section("X", track=track))["X"]
    with pytest.raises(ValueError, match="时长"):
        validate_plan(_plan(track == "轻量"), job, FACTS, minutes=minutes)


def _plan(light=False):
    h = 2 if light else 3
    return {
        "hypotheses": [
            {"id": f"H{i + 1}", "claim": "能设计实验", "impact": "需验证"}
            for i in range(h)
        ],
        "questions": [
            {
                "qid": f"Q{i + 1}",
                "dimension": f"D{i % 2 + 1}",
                "hypothesis": f"H{i % h + 1}",
                "question": f"问题{i + 1}？",
                "listen": "验证流程",
                "followup": "若未知，问对照。",
                "red_flag": "无对照",
                "focus": "分流",
                "anchor_evidence": "E1" if i % 2 else None,
                "annotate": i < 3,
            }
            for i in range(4 if light else 10)
        ],
    }


@pytest.mark.parametrize("light", [False, True])
def test_plan_validates_all_id_links_and_is_single_question_source(light):
    job = parse_catalog(_section("X", track="轻量" if light else "标准"))["X"]
    plan = _plan(light)
    assert validate_plan(plan, job, FACTS) == plan
    for k, v in [
        ("qid", "Q9"),
        ("hypothesis", "H7"),
        ("dimension", "D9"),
        ("anchor_evidence", "fake"),
        ("annotate", "false"),
        ("question", "问\n### Q9"),
    ]:
        bad = deepcopy(plan)
        bad["questions"][0][k] = v
        with pytest.raises(ValueError):
            validate_plan(bad, job, FACTS)
    bad = deepcopy(plan)
    bad["questions"][0]["annotate"] = False
    with pytest.raises(ValueError):
        validate_plan(bad, job, FACTS)
