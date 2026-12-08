"""看板模式应答：确定性模板 + 证据选择 + 数字校验。

安全约束（本模块是唯一允许读取台账正文的应答出口）：

- 证据必须按「指标行 × 口径列 × 单位 × 期间」选取，不得从一行里随手取第一个数
- 趋势类问题若无多期数据，明确拒绝推测
- `dead` 台账不参与匹配
- 提供 :func:`redact_blocks` / :func:`redact_for_log`，供通用问答剥除台账私有内容
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Iterable

from iris.dashboards.adapters import (
    REASON_COLUMN_MISSING,
    REASON_STALE_PERIOD,
    parse_period,
    REASON_GUARD,
    REASON_METRIC_MISSING,
    REASON_NO_SERIES,
    REASON_PERIOD_MISSING,
    REASON_ROW_MISSING,
    REASON_STRUCTURE,
    EvidenceFact,
    Snapshot,
    Unreadable,
    fetch,
)
from iris.dashboards.match import MatchHit, is_primary, match, score_record
from iris.dashboards.models import ANALYSIS_TYPES, REGISTRY_DIR_NAME, DashboardRecord, analysis_type_label
from iris.dashboards.registry import DashboardRegistryError, Registry

REGISTRY_PREFIX = f"{REGISTRY_DIR_NAME}/"
REDACTED_SUMMARY = "〔看板台账内容已隐去〕"
TASKPANEL_JOB_MARK = "IRIS_TASKPANEL_JOB"
TASKPANEL_NOTICE = (
    "看板台账应答包含内部链接与口径，不在任务面板输出。"
    "请在终端或 Skill 中查询（iris ask / iris-dashboard-ledger）。"
)
_NUMBER_RE = re.compile(r"[-+−]?[\d,]+(?:\.\d+)?")
_DATA_HINTS = (
    "多少", "几", "变化", "趋势", "涨", "降", "增长", "下降", "对比", "同比", "环比",
    "最近", "最新", "现在", "当前", "率", "量", "额", "均", "占比", "分布",
)
_TREND_HINTS = ("趋势", "走势", "变化", "涨", "降", "增长", "下降", "同比", "环比", "提升", "下滑")
_PERIOD_RE = re.compile(
    r"(20\d{2}\s*年\s*\d{1,2}\s*月|20\d{2}\s*年|全年|第?\s*[1-4]\s*季度|\d{1,2}\s*月|Q[1-4])"
)
_RECENCY_HINTS = ("最近", "最新", "现在", "当前", "当月", "本月", "这几天", "近期", "today")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fa5]{2,}")
_COLUMN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("变化率", ("变化率", "同比", "环比", "增幅")),
    ("差额", ("差额", "差异")),
    ("单均", ("单均", "均价")),
    ("参照", ("参照", "同期", "上期")),
    ("预算", ("预算", "当期", "本期")),
)


@dataclass
class DashboardAnswer:
    answer: str
    payload: dict[str, Any] = field(default_factory=dict)


# ── 路径与意图 ──────────────────────────────────────────────


def is_taskpanel_job() -> bool:
    """TaskPanel runner 会把子进程 stdout 写盘，此时不得输出台账应答。"""
    import os

    return os.environ.get(TASKPANEL_JOB_MARK, "").strip().lower() in {"1", "true", "yes"}


def is_dashboard_path(relative_path: str) -> bool:
    normalized = (relative_path or "").replace("\\", "/").lstrip("./")
    return normalized.startswith(REGISTRY_PREFIX)


def dashboard_paths(blocks: Iterable[Any]) -> list[str]:
    paths: list[str] = []
    for block in blocks:
        citation = getattr(block, "citation", None)
        path = getattr(citation, "relative_path", "") if citation else ""
        if is_dashboard_path(path) and path not in paths:
            paths.append(path)
    return paths


_INTENT_NOUNS = ("看板", "台账", "报表")
_INTENT_LIST = ("清单", "列表", "哪些", "登记", "有哪些", "几个", "一共")
_TYPE_LABELS = {analysis_type_label(value): value for value in ANALYSIS_TYPES}
_TYPE_EXPR = "(?:" + "|".join(re.escape(label) for label in _TYPE_LABELS) + ")"
_TYPE_SET = _TYPE_EXPR + rf"(?:\s*(?:、|和|与|或|以及|及|跟|/|，|,)\s*{_TYPE_EXPR})*"
_TYPE_LIST = re.compile(
    rf"(?:^(?:请\s*)?(?:帮我\s*)?(?:列出|列一下|显示|查看|给我看看|找(?:出|一下|一个)?|查找|只看|仅看)"
    rf"\s*(?:已登记的|所有|全部)?\s*(?:所有|全部)?\s*{_TYPE_SET}(?:看板)?(?:的?(?:列表|清单))?$"
    rf"|^(?:请问\s*)?(?:我(?:已)?登记了|台账(?:中|里)?|已登记的)?\s*(?:有哪些|哪些|有多少|有几(?:个|条|份))\s*{_TYPE_SET}(?:看板)?$"
    rf"|^(?:请问\s*)?(?:台账(?:中|里)?\s*)?{_TYPE_SET}(?:看板)?"
    rf"\s*(?:有(?:哪些|多少|几(?:个|条|份))|(?:的)?(?:清单|列表))$)"
)
_TYPE_SCOPE = re.compile(
    rf"(?:从|在|仅(?:查(?:询)?|查看)?|只(?:查(?:询)?|查看)?|限定(?:为|在)?|筛选(?:为|出)?)"
    rf"\s*{_TYPE_SET}(?:看板)?(?:\s*(?:里|内|中|范围内)(?:的)?|(?=[，,：:\s]|$))"
    rf"|^{_TYPE_SET}(?:看板)?\s*(?:里的?|内的?|中的?|的)"
)
_TYPE_TYPED_TARGET = re.compile(
    rf"^(?:请\s*)?(?:帮我\s*)?(?:找(?:一个|一下|出)?|查找|搜索)\s*"
    rf"{_TYPE_SET}(?:看板)?\s*[：:]\s*"
)
_TYPE_NEGATIVE = re.compile(
    rf"(?:排除|不要|不含|不看|不查|不是|而非|除了|不包括)\s*(?:从|在)?\s*{_TYPE_EXPR}"
)
_TYPE_FIND = re.compile(r"(?:找(?:一下|一个|出|到)?|查找|寻找|搜索|定位|(?:哪个|哪些|有没有).*(?:看板|报表))")
_TYPE_FIND_WITH_DATA = re.compile(r"(?:多少|是什么数值|是多少|数值是|怎么样|走势|趋势|同比|环比|增长了|下降了)")


@dataclass(frozen=True)
class _TypeRequest:
    value: str
    target: str = ""
    action: str = "filter"


def _type_request(question: str) -> _TypeRequest | None:
    """仅明确的台账查询句式才启用过滤；正文中的分类名不是路由信号。"""
    text = (question or "").strip().rstrip("？?。！! ")
    values = [value for label, value in _TYPE_LABELS.items() if label in text]
    if not values:
        return None
    list_request = bool(_TYPE_LIST.fullmatch(text))
    scope = _TYPE_SCOPE.search(text)
    typed_target = _TYPE_TYPED_TARGET.match(text)
    if not (list_request or scope or typed_target):
        # 「如何做专题分析」「专题分析方法」等继续走普通路由。
        if _TYPE_NEGATIVE.search(text) and _TYPE_FIND.search(text):
            return _TypeRequest("", action="clarify")
        return None
    if len(values) != 1 or _TYPE_NEGATIVE.search(text):
        return _TypeRequest("", action="clarify")
    if list_request:
        return _TypeRequest(values[0], action="list")
    marker = scope or typed_target
    assert marker is not None
    target = (text[:marker.start()] + text[marker.end():]).strip(" ，,：:")
    if not target:
        return _TypeRequest(values[0], action="list")
    find_request = bool(typed_target or _TYPE_FIND.search(target))
    action = "find" if find_request and not _TYPE_FIND_WITH_DATA.search(target) else "filter"
    return _TypeRequest(values[0], target, action)


def registry_intent(question: str) -> bool:
    if _type_request(question) is not None:
        # TaskPanel 也依赖此判定；即使明确过滤后无候选也不泄露问题。
        return True
    text = question or ""
    return any(noun in text for noun in _INTENT_NOUNS) and any(
        hint in text for hint in _INTENT_LIST
    )


def needs_data(question: str) -> bool:
    return any(hint in (question or "") for hint in _DATA_HINTS)


def is_trend_question(question: str) -> bool:
    return any(hint in (question or "") for hint in _TREND_HINTS)


# ── 证据选择 ────────────────────────────────────────────────


def requested_period(question: str) -> str:
    """取问题里的期间（年+月优先于单独年/月）。"""
    match = _PERIOD_RE.search(question or "")
    return match.group(1).replace(" ", "") if match else ""


def period_matches(query: str, fact_period: str, fact_column: str) -> bool:
    """期间匹配：有月份时按数值相等比较，禁止子串误命中。"""
    q_year, q_month = parse_period(query)
    target = f"{fact_period} {fact_column}"
    f_year, f_month = parse_period(target)
    if q_year is None and q_month is None:
        # 季度/无法解析的期间：要求字面精确出现，不做宽松放行
        token = (query or "").strip()
        return bool(token) and (token in target)
    if q_year is not None and f_year != q_year:
        return False
    if q_month is not None:
        return f_month == q_month
    return True


def is_recency_question(question: str) -> bool:
    return any(hint in (question or "") for hint in _RECENCY_HINTS)


def _stale_period_guard(question: str, snapshot: Snapshot) -> Unreadable | None:
    """固定历史页面不能回答「最近/当月」。"""
    if not is_recency_question(question):
        return None
    year, month = parse_period(snapshot.data_as_of)
    if year is None or month is None:
        return None
    now = _now()
    if (year, month) < (now.year, now.month):
        return Unreadable(REASON_STALE_PERIOD, snapshot.data_as_of)
    return None


def _now():
    from datetime import datetime, timezone

    return datetime.now(tz=timezone.utc)


def requested_column(question: str) -> str:
    text = question or ""
    for name, tokens in _COLUMN_HINTS:
        if any(token in text for token in tokens):
            return name
    return ""


def select_facts(
    question: str, record: DashboardRecord, snapshot: Snapshot
) -> tuple[list[EvidenceFact], str]:
    """按指标 → 期间 → 口径列逐层收窄；任一显式条件无匹配即返回原因，不做替代。"""
    facts = snapshot.facts()
    if not facts:
        return [], REASON_STRUCTURE

    haystack = (question or "").casefold()
    metrics = [m for m in record.metrics if m and m.casefold() in haystack]
    matched_on_column = False
    if metrics:
        by_label = [f for f in facts if any(m in f.label for m in metrics)]
        if by_label:
            facts = by_label
        else:
            by_column = [f for f in facts if any(m in f.column for m in metrics)]
            if not by_column:
                return [], REASON_METRIC_MISSING
            facts = by_column
            matched_on_column = True

    narrowed_rows, unknown_row = _narrow_by_row_dimension(question, record, facts)
    if unknown_row:
        return [], REASON_ROW_MISSING
    if narrowed_rows:
        facts = narrowed_rows

    period = requested_period(question)
    if period:
        narrowed = [
            f for f in facts if period_matches(period, f.period, f.column)
        ]
        if not narrowed:
            return [], REASON_PERIOD_MISSING
        facts = narrowed

    column = requested_column(question)
    if column:
        tokens = dict(_COLUMN_HINTS)[column]
        narrowed = [
            f
            for f in facts
            if any(t in f.column or t in f.unit for t in tokens)
        ]
        if not narrowed:
            return [], REASON_COLUMN_MISSING
        if column in {"预算", "参照", "差额", "变化率"}:
            amount_only = [f for f in narrowed if "单均" not in f.unit]
            if amount_only:
                narrowed = amount_only
        facts = narrowed

    if not column and not matched_on_column:
        if not metrics and not narrowed_rows:
            # 未点明指标时不做「默认首列」猜测，交由调用方澄清
            return [], REASON_METRIC_MISSING
        if len({f.period for f in facts if f.period}) <= 1:
            # 跨期数据保留全部列，供趋势判断；同期多口径列才收窄
            facts = _default_column(facts)
    return facts, ""


def _narrow_by_row_dimension(
    question: str, record: DashboardRecord, facts: list[EvidenceFact]
) -> tuple[list[EvidenceFact], bool]:
    """问题点到站点/机型等行维度时，只保留对应行，不混全部行。"""
    text = question or ""
    metric_names = {m for m in record.metrics if m}
    for token in _candidate_tokens(text):
        if token in metric_names:
            continue
        # 只把「确实存在于候选行标签」的词当作维度值，避免「成本」误命中其他指标
        if any(token in m for m in metric_names):
            continue
        matched = [f for f in facts if token in f.label]
        if matched and len(matched) < len(facts):
            return matched, False
        if not matched and len(token) >= 2 and token[-1] in _label_suffixes(facts):
            # 明确点了同类维度值（如「丙仓」）但表里没有 → 不跨维度取全部
            return [], True
    return [], False


def _label_suffixes(facts: list[EvidenceFact]) -> set[str]:
    return {f.label[-1] for f in facts if len(f.label) >= 2}


def _candidate_tokens(text: str) -> list[str]:
    """按「长词优先」切中文片段，避免 4 字窗把站名一起吞掉。"""
    tokens: list[str] = []
    for run in _CJK_RUN_RE.findall(text or ""):
        for size in range(min(4, len(run)), 1, -1):
            tokens.extend(run[i : i + size] for i in range(len(run) - size + 1))
    return tokens


_PREFERRED_COLUMNS = ("预算", "当期", "本期", "合计")


def _default_column(facts: list[EvidenceFact]) -> list[EvidenceFact]:
    if not facts:
        return []
    for token in _PREFERRED_COLUMNS:
        picked = [f for f in facts if token in f.column]
        if picked:
            return picked
    first = facts[0].column
    return [f for f in facts if f.column == first]


def _has_rate_column(facts: list[EvidenceFact]) -> bool:
    return any(
        token in f.column for f in facts for token in ("变化率", "同比", "环比")
    )


def _trend_guard(
    question: str, snapshot: Snapshot, facts: list[EvidenceFact]
) -> Unreadable | None:
    """趋势/涨跌类问题：无多期数据且无现成变化率列时，拒绝推测。"""
    if not is_trend_question(question):
        return None
    periods = {f.period for f in facts if f.period}
    if len(periods) >= 2 or _has_rate_column(facts):
        return None
    return Unreadable(REASON_NO_SERIES)


# ── 数字白名单与校验 ────────────────────────────────────────


def _numbers_in(text: str) -> list[str]:
    return [m.group(0).replace(",", "") for m in _NUMBER_RE.finditer(text or "")]


def allowed_numbers(record: DashboardRecord, snapshot: Snapshot | None) -> set[str]:
    """允许出现在回答里的数字：台账自身内容 + 本次取数的证据。"""
    allowed = set(_numbers_in(record.name))
    allowed.update(_numbers_in(record.data_as_of))
    allowed.update(_numbers_in(record.url))
    allowed.add(str(record.completeness()))
    allowed.update(_numbers_in(" ".join(record.metrics)))
    allowed.update(_numbers_in(" ".join(record.dimensions)))
    for value in record.sections.values():
        allowed.update(_numbers_in(value))
    if snapshot is not None:
        allowed.update(_numbers_in(snapshot.url))
        allowed.update(_numbers_in(snapshot.data_as_of))
        for fact in snapshot.facts():
            allowed.update(_numbers_in(fact.label))
            allowed.update(_numbers_in(fact.column))
            allowed.update(_numbers_in(fact.value))
    return allowed


def guard_numbers(text: str, allowed: set[str]) -> list[str]:
    """返回不在证据白名单里的数字（用于断言不编数）。"""
    return [value for value in _numbers_in(text) if value not in allowed]


# ── 渲染 ────────────────────────────────────────────────────


def _fetch_snapshot(record: DashboardRecord) -> Snapshot | Unreadable:
    """取数入口：默认直连；开启会话缓存时走进程内 TTL 缓存（只缓存成功结果）。"""
    import os

    try:
        from iris.dashboards.session_cache import fetch_cached

        return fetch_cached(
            record,
            fetch=fetch,
            profile=os.environ.get("IRIS_DASHBOARD_PROFILE", ""),
            workspace=os.environ.get("IRIS_AGENT_ID", ""),
            selection=_view_selection(record),
        )
    except Exception:  # noqa: BLE001 - 缓存层异常不影响取数
        return fetch(record)


def _view_selection(record: DashboardRecord) -> str:
    """不同视图/筛选是不同缓存条目，避免看板视图与报表视图互相污染。"""
    return {
        "miaoda": "report-view",
        "zloop": "dashboard-view",
    }.get(record.platform, "default")


def _answer_notes(record: DashboardRecord) -> list[str]:
    """AI 推测字段的「不可当事实」提示；模块缺失时退回空列表。"""
    try:
        from iris.dashboards.suggestions import answer_notes

        return list(answer_notes(record))
    except Exception:  # noqa: BLE001 - 提示缺失不影响主答
        return []


def _caliber_excerpt(record: DashboardRecord, limit: int = 120) -> str:
    text = " ".join((record.sections.get("指标口径") or "").split())
    text = re.sub(r"^-+", "", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def _guide_lines(record: DashboardRecord) -> str:
    raw = (record.sections.get("怎么看") or "").strip()
    lines = [line for line in raw.splitlines() if line.strip()][:3]
    return "\n".join(lines) if lines else "按页面筛选器选择期间与维度后查看。"


def _confidence(
    record: DashboardRecord, facts: list[EvidenceFact], failure: Unreadable | None
) -> str:
    if failure is not None:
        return f"低（未取到可引用证据：{failure.label}）"
    if not facts:
        return "低（未解析出与问题匹配的证据）"
    if record.status == "draft":
        return "中（台账仍为 draft，口径可能不完整）"
    if record.status == "stale":
        return "中（台账标记为 stale，看板可能已失效）"
    return "高（看板已定位，证据按指标与口径列选取）"


def _render_data_section(facts: list[EvidenceFact], snapshot: Snapshot) -> list[str]:
    lines = ["【结论】"]
    lines.extend(f"- {fact.render()}" for fact in facts)
    unit = snapshot.unit_hint()
    if unit:
        lines.append(f"- 表格单位：{unit}")
    if snapshot.data_as_of:
        lines.append(f"- 数据时间：{snapshot.data_as_of}")
    return lines


def _render_unknown_section(failure: Unreadable) -> list[str]:
    return [
        "【结论】",
        f"- 未取到可用证据：{failure.label}",
        "- 只给阅读指引，不推测数值",
    ]


def _list_answer(question: str, records: list[DashboardRecord]) -> DashboardAnswer:
    if is_taskpanel_job():
        return DashboardAnswer(
            answer=TASKPANEL_NOTICE, payload={"mode": "taskpanel_redacted"}
        )
    lines = [f"【理解】{question} → 查询已登记的看板台账", "【结论】"]
    if records:
        lines.extend(f"- {r.name}（{r.platform} · {r.status}）" for r in records)
    else:
        lines.append("- 台账为空，可运行 iris dashboard-add --url <链接> 登记")
    lines.append(f"【引用】SOURCE/{REGISTRY_DIR_NAME}/")
    lines.append("【线索】如需详情，可问「<看板名>的<指标>是多少」")
    lines.append("【置信度】高（直接读取台账目录）")
    return DashboardAnswer(answer="\n".join(lines), payload={"mode": "registry_list"})


def _metric_clarification(record: DashboardRecord) -> list[str]:
    options = "、".join(record.metrics[:8])
    return [f"未识别出具体指标，可选：{options}。", "请指明指标后再取数。"]


def interpret(
    record: DashboardRecord,
    facts: list[EvidenceFact],
    bundle: Any,
) -> str:
    """受限解读：只给指标名与数值，不给口径全文、内部链接与台账正文。

    输入最小化 + 输出校验：出现无来源数字即整段丢弃。
    """
    if not facts:
        return ""
    pairs = "；".join(f"{fact.label}({fact.column})={fact.value}" for fact in facts[:6])
    prompt = (
        "你是数据分析助手。仅依据下列数值写不超过两句中文解读。"
        "禁止编造数字，禁止推断未给出的趋势或期间。\n"
        # 不发送用户原问题：原文可能含金额、链接或口径片段
        f"任务：仅解读下列指标数值\n"
        f"指标：{'、'.join(record.metrics[:8])}\n"
        f"数值：{pairs}\n"
    )
    try:
        from iris.llm.service import LLMService

        result = LLMService(bundle).generate(
            prompt,
            route_context={"input_type": "text", "task_type": "qa", "complexity": "standard"},
            temperature=0.2,
            max_tokens=200,
        )
        text = (result.text or "").strip()
    except Exception:  # noqa: BLE001 - 解读失败不影响主答
        return ""
    if not text or guard_numbers(text, allowed_numbers(record, None)):
        return ""
    return text


def render(
    question: str,
    record: DashboardRecord,
    outcome: Snapshot | Unreadable | None,
    *,
    facts: list[EvidenceFact] | None = None,
    interpretation: str = "",
    clarification: list[str] | None = None,
) -> str:
    snapshot = outcome if isinstance(outcome, Snapshot) else None
    failure = outcome if isinstance(outcome, Unreadable) else None
    lines = [f"【理解】{question} → 命中看板「{record.name}」（{record.platform}）"]
    if snapshot is not None:
        lines.extend(_render_data_section(facts or [], snapshot))
    elif failure is not None:
        lines.extend(_render_unknown_section(failure))
    else:
        lines.extend(["【结论】", "- 本次未触发取数，仅提供阅读指引"])
    if clarification:
        lines.append("【澄清】" + "；".join(clarification))
    if interpretation:
        lines.extend(["【解读】", interpretation])
    lines.extend(["【指引】", _guide_lines(record)])
    lines.append(f"【引用】{record.name} · {record.url}")
    clue = [f"命中指标：{'、'.join(record.metrics[:6]) or '未登记'}"]
    caliber = _caliber_excerpt(record)
    if caliber:
        clue.append(f"口径：{caliber}")
    if record.dimensions:
        clue.append(f"维度：{'、'.join(record.dimensions[:6])}")
    if record.review_needed:
        clue.append(f"待确认字段：{'、'.join(record.review_needed)}")
    lines.append("【线索】" + "；".join(clue))
    for note in _answer_notes(record):
        lines.append(note)
    lines.append(f"【置信度】{_confidence(record, facts or [], failure)}")
    if record.status == "stale" and record.last_verified:
        lines.append(f"【台账状态】stale · 最后核查 {record.last_verified}")
    elif record.status == "draft":
        lines.append(
            f"【台账状态】draft · 完整度 {record.completeness()} · 待补："
            f"{'、'.join(record.review_needed) or '口径'}"
        )
    return "\n".join(lines)


# ── 私有内容剥除（供通用问答 / 日志使用）────────────────────


def redact_blocks(blocks: Iterable[Any]) -> list[Any]:
    """把看板台账的块替换为空壳，防止正文随通用问答外泄。"""
    result: list[Any] = []
    for block in blocks:
        citation = getattr(block, "citation", None)
        path = getattr(citation, "relative_path", "") if citation else ""
        if not is_dashboard_path(path):
            result.append(block)
            continue
        result.append(
            replace(
                block,
                summary=REDACTED_SUMMARY,
                explanation="",
                extracted_fields={},
                tags=[],
            )
        )
    return result


def redact_for_output(payload: dict[str, Any]) -> dict[str, Any]:
    """CLI 输出脱敏：只替换台账块的摘要，保留 dashboard payload。"""
    safe = dict(payload)
    blocks = safe.get("blocks")
    if not isinstance(blocks, list):
        return safe
    safe["blocks"] = [
        {
            **block,
            "summary": REDACTED_SUMMARY,
            "explanation": "",
            "extracted_fields": {},
            "tags": [],
        }
        if is_dashboard_path(((block.get("citation") or {}).get("relative_path", "")))
        else block
        for block in blocks
    ]
    return safe


def redact_for_log(payload: dict[str, Any]) -> dict[str, Any]:
    """日志脱敏：块摘要置空，台账 payload 只留 id 与状态。"""
    safe = dict(payload)
    blocks = safe.get("blocks")
    if isinstance(blocks, list):
        safe["blocks"] = [
            {
                **{k: v for k, v in block.items() if k != "citation"},
                "citation": {
                    **{
                        k: v
                        for k, v in (block.get("citation") or {}).items()
                        if k != "relative_path"
                    },
                    "relative_path": REDACTED_SUMMARY,
                },
                "summary": REDACTED_SUMMARY,
            }
            if is_dashboard_path(((block.get("citation") or {}).get("relative_path", "")))
            else block
            for block in blocks
        ]
    structured = safe.get("structured")
    if isinstance(structured, dict) and isinstance(structured.get("dashboard"), dict):
        info = structured["dashboard"]
        structured = dict(structured)
        structured["dashboard"] = {
            "dashboard_id": info.get("dashboard_id", ""),
            "status": info.get("status", ""),
            "redacted": True,
        }
        safe["structured"] = structured
    return safe


# ── 入口 ────────────────────────────────────────────────────


def _type_summary(request: _TypeRequest, records: list[DashboardRecord]) -> DashboardAnswer:
    label = analysis_type_label(request.value)
    items = [
        {"name": record.name, "platform": record.platform, "status": record.status}
        for record in records
    ]
    if request.action == "find" and not items:
        answer = f"已登记的「{label}」中没有找到匹配看板。请补充名称、别名或业务对象。"
    elif not items:
        answer = f"当前台账没有已登记为「{label}」的看板。"
    else:
        answer = f"「{label}」匹配 {len(items)} 条：\n" + "\n".join(
            f"- {item['name']}（{item['platform']} · {item['status']}）" for item in items
        )
    return DashboardAnswer(answer, {
        "mode": "registry_find" if request.action == "find" else "registry_list",
        "analysis_type": request.value,
        "items": items,
    })


def _type_hits(request: _TypeRequest, records: list[DashboardRecord]) -> list[MatchHit]:
    """类型只约束候选范围，不用分类名为匹配加分。"""
    target = request.target.casefold()
    hits = match(request.target, records, limit=len(records))
    seen = {hit.record.id for hit in hits}
    # 普通匹配要求指标、别名或业务对象证据；显式限定类型后，全名也足以定位。
    for record in records:
        named = bool(record.name and record.name.casefold() in target)
        by_object = request.action == "find" and any(
            len(item.strip()) >= 2 and item.casefold() in target for item in record.business_objects
        )
        if (named or by_object) and record.id not in seen:
            hits.append(score_record(request.target, record))
    hits.sort(key=lambda hit: (-hit.score, hit.record.status != "active", hit.record.name))
    return hits


def _lookup(
    question: str, paths: list[str], registry: Registry, request: _TypeRequest | None,
) -> tuple[list[DashboardRecord], list[MatchHit]]:
    if request is not None:
        scoped = [r for r in registry.load() if r.analysis_type == request.value and r.status != "dead"]
        if request.action == "list":
            return scoped, []
        hits = _type_hits(request, scoped)
        if request.action != "find":
            hits = hits[:3]
        return [hit.record for hit in hits], hits
    records = _pick_records(paths, registry) if paths else []
    if records:
        return records, []
    hits = match(question, registry.load())
    return [hit.record for hit in hits], hits


def _empty_type_result(request: _TypeRequest) -> DashboardAnswer:
    label = analysis_type_label(request.value)
    return DashboardAnswer(
        f"已登记的「{label}」中没有匹配看板，未查询其他类型。请补充看板名称或指标。",
        {"mode": "registry_no_match", "analysis_type": request.value, "fetched": False},
    )


def build(
    question: str,
    blocks: Iterable[Any],
    bundle: Any,
    *,
    mode: str = "local",
) -> DashboardAnswer | None:
    """若命中看板台账，返回看板模式应答；否则返回 None。"""
    request = _type_request(question)
    paths = dashboard_paths(blocks)
    from iris.analysis._dashboard_gate import REFUSAL_MARKDOWN, is_deriving

    if request is not None:
        if is_deriving():
            return DashboardAnswer(REFUSAL_MARKDOWN, {"mode": "refused"})
        if is_taskpanel_job():
            return DashboardAnswer(TASKPANEL_NOTICE, {"mode": "taskpanel_redacted"})
        if request.action == "clarify":
            return DashboardAnswer(
                "请明确要筛选「常规看板」还是「专题分析」。如需查看全部类型，请直接查询看板清单。",
                {"mode": "registry_type_clarification", "fetched": False},
            )
    try:
        registry = Registry.from_bundle(bundle)
        records, hits = _lookup(question, paths, registry, request)
    except DashboardRegistryError:
        if request is not None:
            return DashboardAnswer("无法读取本地看板台账，未查询其他来源。", {"mode": "registry_unavailable"})
        return None
    if request is not None and request.action in {"list", "find"}:
        return _type_summary(request, records)
    if not records:
        if request is not None:
            return _empty_type_result(request)
        if registry_intent(question):
            return _list_answer(question, registry.load())
        return None

    return _build_matching_answer(question, request, records, hits, bundle, mode)


def _build_matching_answer(
    question: str, request: _TypeRequest | None, records: list[DashboardRecord],
    hits: list[MatchHit], bundle: Any, mode: str,
) -> DashboardAnswer:
    from iris.analysis._dashboard_gate import REFUSAL_MARKDOWN, is_deriving

    query = request.target if request is not None else question
    primary = [r for r in records if is_primary(r, query)]
    record = primary[0] if primary else records[0]

    if is_deriving():
        # 衍生链路（报告/导图）内禁止取用台账私有答案：0 取数、0 模型调用
        return DashboardAnswer(
            answer=REFUSAL_MARKDOWN,
            payload={"mode": "refused", "dashboard_id": record.id},
        )
    if is_taskpanel_job():
        # fail closed：作业日志落盘，不输出数值/链接/口径，也不带 blocks
        return DashboardAnswer(
            answer=TASKPANEL_NOTICE,
            payload={"mode": "taskpanel_redacted"},
        )
    clarification = _clarify(record, hits)

    facts: list[EvidenceFact] = []
    failure: Unreadable | None = None
    if clarification:
        outcome = None  # 候选并列时不取数，先澄清（fail closed）
    elif needs_data(query) or (request is not None and any(metric in query for metric in record.metrics)):
        outcome = _fetch_snapshot(record)
        if isinstance(outcome, Snapshot):
            facts, reason = select_facts(query, record, outcome)
            if reason:
                failure = Unreadable(reason)
                if reason == REASON_METRIC_MISSING:
                    clarification = clarification or _metric_clarification(record)
            else:
                failure = _trend_guard(query, outcome, facts) or _stale_period_guard(
                    query, outcome
                )
        else:
            failure = outcome
    else:
        outcome = None

    snapshot = outcome if isinstance(outcome, Snapshot) and failure is None else None
    if snapshot is None:
        facts = []  # 无有效证据时不携带任何数值
    note = (
        interpret(record, facts, bundle)
        if snapshot is not None and facts and mode != "local"
        else ""
    )
    text = render(
        question, record, failure or snapshot, facts=facts,
        interpretation=note, clarification=clarification,
    )
    allowed = allowed_numbers(record, snapshot)
    offending = guard_numbers(text, allowed)
    if offending:  # fail closed：出现无来源数字就退回纯指引
        snapshot, facts, note = None, [], ""
        failure = Unreadable(REASON_GUARD, "数字校验未通过")
        text = render(
            question, record, failure,
            facts=[], clarification=clarification,
        )
        offending = guard_numbers(text, allowed_numbers(record, None))
    payload = {
        "dashboard_id": record.id,
        "dashboard_name": record.name,
        "url": record.url,
        "status": record.status,
        "completeness": record.completeness(),
        "fetched": snapshot is not None,
        "unreadable_reason": failure.reason if failure is not None else "",
        "data_as_of": snapshot.data_as_of if snapshot is not None else "",
        "evidence": [f.render() for f in facts] if snapshot is not None else [],
        "offending_numbers": offending,
        "others": [r.id for r in records[1:]],
        "match": [
            {
                "id": h.record.id,
                "score": h.score,
                "confidence": h.confidence,
                "reasons": h.reasons[:5],
            }
            for h in hits
        ],
        "primary_hit": bool(primary),
        "interpreted": bool(note),
        "clarification": clarification,
    }
    if request is not None:
        payload["analysis_type"] = request.value
    return DashboardAnswer(answer=text, payload=payload)


def _clarify(record: DashboardRecord, hits: list[MatchHit]) -> list[str]:
    """并列候选或命中弱时给出澄清问句。"""
    if len(hits) < 2:
        return []
    first, second = hits[0], hits[1]
    if first.record.id != record.id:
        return []
    if first.score - second.score > 1:
        return []
    return [
        f"你的问题在「{first.record.name}」与「{second.record.name}」上都命中，",
        f"当前按「{record.name}」回答；如需另一个请指明看板名。",
    ]


def _pick_records(paths: list[str], registry: Registry) -> list[DashboardRecord]:
    records: list[DashboardRecord] = []
    for path in paths:
        stem = path.rsplit("/", 1)[-1].removesuffix(".md")
        try:
            record = registry.resolve(stem)
        except DashboardRegistryError:
            continue
        if record.status == "dead":
            continue
        records.append(record)
    return records
