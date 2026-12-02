"""Pure local contracts for hiring: no model, private paths, filesystem or network I/O."""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal

EVIDENCE_FORMAT = """只返回 {"evidence":{"E1":"简历原文连续短句"}}。E 后为正整数，不重复。
仅抽取可核验的岗位相关事实，不摘姓名、联系方式、家庭等个人信息。不要改写、拼接或推断；没有证据时返回空对象。"""
ASSESSMENT_FORMAT = """只返回 {"jobs":[{"job_id":"岗位ID","level":"L1/L2/L3之一","gates":{"G1":{"status":"pass/unknown/fail之一","evidence":["E1"],"reason":"岗位相关的具体理由"}},"dimensions":{"D1":{"score":3,"evidence":["E1"],"reason":"具体理由"}}}]}。
覆盖给定的所有岗位、每个门槛和维度；G1/D1只是结构示例，不要固定维度数量。无证据不能过门槛，也不能判失败；未知用unknown；确有矛盾才fail。仅引用所给证据ID。独立A/B实验与统计解释需直接证据，项目涨幅不能证明独立实验。
score 是0–5整数或null（未知）；没有证据时必须null，不能记0；不要输出总分、排序、权重。按责任边界先定职级，证据不够时不要虚构，level可用null。可额外给各岗位 confidence_evidence 对象，必须含 quantified、ownership、technical 三个键：分别是量化结果、明确本人职责、明确技术栈的直接证据ID数组；未知填[]。置信度由本地计算。"""
PLAN_FORMAT = """只返回 {"hypotheses":[{"id":"H1","claim":"可证伪假设","impact":"若不成立的影响"}],"questions":[{"qid":"Q1","dimension":"D1","hypothesis":"H1","question":"可直接念的问题","listen":"判断依据","followup":"若……则追问……","red_flag":"具体可观察信号","focus":"批注要点","anchor_evidence":"E1","annotate":true}]}。
所有文本字段须为单行。H/Q从1起依次编号；每道题关联有效维度，hypothesis可为null；每个假设至少一题验证。原文未披露的题anchor_evidence为null，禁止把团队收益作为个人独立实验的证据。选3–5道annotate=true，其余false。标准岗默认60分钟：3假设/10–12题；若调用方指定短场45分钟则3假设/8–9题。两者权重最高的两个维度各至少2题；轻量岗25分钟：2假设/4题。不得包含与工作无关的敏感个人信息或合规禁问。"""


def _require(ok, msg):
    if not ok:
        raise ValueError(msg)


def _fields(obj, names, label):
    _require(
        isinstance(obj, dict) and set(obj) == set(names), f"{label}字段与契约不一致"
    )


def _text(value, label):
    _require(
        isinstance(value, str)
        and 0 < len(value.strip()) <= 2000
        and not any(ord(ch) < 32 for ch in value),
        f"{label}必须是非空单行文本",
    )
    return value.strip()


def _parse_job(key, title, section):
    gates, dims = {}, {}
    gate_section = re.search(
        r"^\*\*Gate\*\*\s*\n(.*?)^\*\*维度", section, re.M | re.S | re.I
    )
    _require(gate_section, f"{key}缺少门槛或维度")
    for n, gate in re.findall(r"^\s*(\d+)\.\s*(.+)$", gate_section[1], re.M):
        _require(int(n) == len(gates) + 1, f"{key}门槛编号不连续")
        gates["G" + n] = gate.strip()
    for name, weight, anchor in re.findall(
        r"^\|\s*([^|\n]+?)\s*\|\s*(\d+)\s*\|\s*([^|\n]+?)\s*\|\s*$", section, re.M
    ):
        _require(
            int(weight) > 0 and name not in {d["name"] for d in dims.values()},
            f"{key}维度或权重无效",
        )
        dims[f"D{len(dims) + 1}"] = {
            "name": name.strip(),
            "weight": int(weight),
            "anchor": anchor.strip(),
        }
    _require(
        bool(gates) and sum(d["weight"] for d in dims.values()) == 100,
        f"{key}门槛为空或权重不等于100",
    )
    track = re.search(r"\*\*(标准|轻量)(?:（[^）]*）)?\*\*", section)
    _require(track, f"{key}缺少面试规格")
    return dict(
        id=key, title=title.strip(), track=track[1], gates=gates, dimensions=dims
    )


def parse_catalog(text: str) -> dict:
    """Parse catalog roles without exposing the org, headcount, or managers to the model."""
    sections = re.split(
        r"^##\s+\d+\s*·\s*([^\n`]+?)\s+`([A-Z][A-Z0-9-]*)`\s*$", text, flags=re.M
    )
    jobs = {}
    for title, key, body in zip(sections[1::3], sections[2::3], sections[3::3]):
        _require(key not in jobs, "岗位编号重复")
        jobs[key] = _parse_job(key, title, body)
    _require(bool(jobs), "未找到岗位库条目")
    return jobs


def validate_evidence(raw, source_text: str) -> dict:
    _fields(raw, ("evidence",), "证据包")
    facts = raw["evidence"]
    _require(isinstance(facts, dict), "evidence 应为对象")
    normalized = " ".join(source_text.split())
    result = {}
    for key, quote in facts.items():
        _require(
            isinstance(key, str) and re.fullmatch(r"E[1-9]\d*", key), "无效证据编号"
        )
        quote = _text(quote, "证据")
        _require(
            " ".join(quote.split()) in normalized, f"{key}无对应原文，不得改写或拼接"
        )
        result[key] = quote
    return result


def _refs(record, evidence, require_evidence):
    refs = record["evidence"]
    _require(
        isinstance(refs, list)
        and all(isinstance(e, str) and e in evidence for e in refs),
        "证据引用无效",
    )
    _require(len(set(refs)) == len(refs), "重复证据引用")
    _require(refs or not require_evidence, "肯定或否定判断须有直接证据")
    _text(record["reason"], "理由")
    return " ".join(evidence[e] for e in refs)


def _gate(gate_text, record, evidence):
    _fields(record, ("status", "evidence", "reason"), "门槛")
    status = record["status"]
    _require(status in ("pass", "unknown", "fail"), "无效门槛状态")
    quotes = _refs(record, evidence, status != "unknown")
    if status == "pass" and "独立" in gate_text and re.search(r"A/?B", gate_text, re.I):
        # Guard the known high-risk inference: a project lift is not an experiment ownership claim.
        # Never join unrelated credits into an ownership claim. A limitation sentence
        # can contain *all* relevant keywords without documenting a positive fact.
        cited = [evidence[e] for e in record["evidence"]]
        absence = re.compile(
            r"未(?:注明|说明|披露|提及|提供|确认|做过|参与|负责|独立)|未能|不(?:清楚|明确|确定)|无法|没有|从未|不得而知|不详|unknown|unclear|not (?:disclosed|stated|reported)",
            re.I,
        )
        _require(
            not any(absence.search(s) for s in cited),
            "A/B证据含未披露、否定或不确定描述，请使用 unknown",
        )
        ab = r"(?:A\s*/?\s*B|对照实验|随机对照|controlled experiment)"
        owner = r"(?:本人(?:设计|执行|主持|组织)|独立(?:设计|负责|完成|主导|实施|开展|搭建|做)?|负责(?:设计)?|主导|led|owned|designed)"
        _require(
            any(
                re.search(owner + r"[^，,。；;！？\n]{0,16}" + ab, s, re.I)
                or re.search(
                    ab + r"[^，,。；;！？\n]{0,12}(?:由我|本人)" + owner, s, re.I
                )
                for s in cited
            ),
            "须有同一事实直接说明本人负责 A/B，请使用 unknown",
        )
        _require(
            re.search(
                r"显著|置信|统计|检验|区间|p\s*[-值=<>]|significan|confidence|statistic",
                quotes,
                re.I,
            ),
            "须有实验统计解释证据，请使用 unknown",
        )
    if status == "fail":
        _require(
            not re.search(
                r"未(?:披露|提及|说明|展示)|缺[乏少](?:直接)?证据|证据不足|无法(?:确认|判断)",
                record["reason"],
            ),
            "未披露不能视为门槛失败",
        )
    return status


def _band(score, status):
    if status == "fail":
        return "不推荐"
    if score is None:
        return "证据不足"
    for threshold, label in ((80, "强匹配"), (65, "匹配"), (50, "基本匹配")):
        if score >= threshold:
            return label
    return "不匹配"


def _confidence(row, missing, covered, evidence):
    # The high tier additionally requires citations on all three scoring.md axes.
    if "confidence_evidence" not in row:
        return "低" if missing > 3 or covered < 50 or not evidence else "中"
    axes = row["confidence_evidence"]
    _fields(axes, ("quantified", "ownership", "technical"), "置信依据")
    for refs in axes.values():
        _refs({"evidence": refs, "reason": "置信依据"}, evidence, False)
    absent = sum(not refs for refs in axes.values())
    if absent >= 2 or missing > 3 or covered < 50:
        return "低"
    return "高" if not absent and missing <= 1 else "中"


def _assess(row, job, evidence):
    fields = {"job_id", "level", "gates", "dimensions"}
    if "confidence_evidence" in row:
        fields.add("confidence_evidence")
    _fields(row, fields, "岗位判断")
    _require(row["level"] in ("L1", "L2", "L3", None), "无效职级档")
    _fields(row["gates"], job["gates"], "岗位门槛集合")
    _fields(row["dimensions"], job["dimensions"], "岗位维度集合")
    statuses = [
        _gate(text, row["gates"][gid], evidence) for gid, text in job["gates"].items()
    ]
    status = (
        "fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"
    )
    weighted = covered = missing = 0
    for dim, info in job["dimensions"].items():
        record = row["dimensions"][dim]
        _fields(record, ("score", "evidence", "reason"), "维度")
        point = record["score"]
        _require(
            point is None or (type(point) is int and 0 <= point <= 5),
            "维度分须为0–5整数或null",
        )
        _refs(record, evidence, point is not None)
        if point is None:
            missing += 1
        else:
            covered += info["weight"]
            weighted += point * info["weight"]
    score = float(round(Decimal(weighted * 20) / covered, 2)) if covered else None
    confidence = _confidence(row, missing, covered, evidence)
    return dict(
        row,
        score=score,
        gate_status=status,
        band=_band(score, status),
        confidence=confidence,
        covered_weight=covered,
    )


def validate_assessment(raw, catalog, evidence, *, target=None):
    _fields(raw, ("jobs",), "评估")
    _require(isinstance(raw["jobs"], list) and bool(raw["jobs"]), "jobs 应为非空数组")
    _require(target is None or target in catalog, "指定岗位不存在")
    expected = {target} if target else set(catalog)
    jobs = {}
    for row in raw["jobs"]:
        key = row.get("job_id") if isinstance(row, dict) else None
        _require(
            isinstance(key, str) and key in expected and key not in jobs,
            "岗位未知、重复或超出指定范围",
        )
        jobs[key] = _assess(row, catalog[key], evidence)
    _require(set(jobs) == expected, "未覆盖所有请求岗位")
    ranking = sorted(
        (
            k
            for k, v in jobs.items()
            if v["gate_status"] == "pass" and v["score"] is not None
        ),
        key=lambda k: (-jobs[k]["score"], k),
    )
    selected = target
    if not target and ranking:
        if (
            len(ranking) == 1
            or jobs[ranking[0]]["score"] - jobs[ranking[1]]["score"] >= 5
        ):
            selected = ranking[0]
    return dict(
        jobs=jobs,
        ranking=ranking,
        selected_job=selected,
        needs_confirmation=selected is None,
    )


def _validate_question(question, idx, dims, hypotheses, evidence):
    _fields(
        question,
        (
            "qid",
            "dimension",
            "hypothesis",
            "question",
            "listen",
            "followup",
            "red_flag",
            "focus",
            "anchor_evidence",
            "annotate",
        ),
        "问题",
    )
    _require(question["qid"] == f"Q{idx}", "Q 编号须从1连续排列")
    _require(
        isinstance(question["dimension"], str) and question["dimension"] in dims,
        "问题关联维度不存在",
    )
    hid = question["hypothesis"]
    _require(
        hid is None or isinstance(hid, str) and hid in hypotheses, "问题关联假设不存在"
    )
    eid = question["anchor_evidence"]
    _require(
        eid is None or isinstance(eid, str) and eid in evidence, "问题锚点证据不存在"
    )
    _require(type(question["annotate"]) is bool, "annotate 必须为布尔值")
    for field in ("question", "listen", "followup", "red_flag", "focus"):
        _text(question[field], field)


def validate_plan(raw, job, evidence, *, minutes=None):
    _fields(raw, ("hypotheses", "questions"), "方案")
    track = job["track"]
    light = track == "轻量"
    if minutes is None:
        minutes = 25 if light else 60
    allowed = {("标准", 60): (10, 11, 12), ("标准", 45): (8, 9), ("轻量", 25): (4,)}
    _require(
        type(minutes) is int and (track, minutes) in allowed, "面试时长与岗位规格不符"
    )
    hs, qs = raw["hypotheses"], raw["questions"]
    _require(
        isinstance(hs, list) and len(hs) == (2 if light else 3), "假设数不符合规格"
    )
    ids = set()
    for i, h in enumerate(hs, 1):
        _fields(h, ("id", "claim", "impact"), "假设")
        _require(h["id"] == f"H{i}", "H 编号须从1连续排列")
        _text(h["claim"], "假设")
        _text(h["impact"], "影响")
        ids.add(h["id"])
    _require(
        isinstance(qs, list) and len(qs) in allowed[(track, minutes)],
        "问题数不符合规格",
    )
    for i, q in enumerate(qs, 1):
        _validate_question(q, i, job["dimensions"], ids, evidence)
    _require(ids <= {q["hypothesis"] for q in qs}, "部分假设未绑定问题")
    _require(3 <= sum(q["annotate"] for q in qs) <= 5, "需选3–5条关键批注")
    if not light:
        counts = Counter(q["dimension"] for q in qs)
        highest = sorted(
            job["dimensions"], key=lambda k: -job["dimensions"][k]["weight"]
        )[:2]
        _require(
            all(counts[k] >= 2 for k in highest),
            "两个最高权重维度须各有至少2题（同权重按岗位库顺序）",
        )
    return raw
