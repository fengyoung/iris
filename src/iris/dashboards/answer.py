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
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from iris.dashboards.adapters import (
    REASON_COLUMN_MISSING,
    REASON_STALE_PERIOD,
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
from iris.dashboards.match import MatchHit, is_primary, match, metric_hits, named_record, score_record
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
    "多少", "怎样", "怎么样", "情况", "走势", "趋势", "变化", "涨", "下降", "增长", "同比", "环比",
    "对比", "数值", "分布", "最新", "近况", "最近", "昨日", "昨天", "今天", "本月", "上月",
)
_TREND_HINTS = ("趋势", "走势", "变化", "涨", "降", "增长", "下降", "同比", "环比", "提升", "下滑")
_RECENCY_HINTS = ("最近", "最新", "现在", "当前", "当月", "本月", "这几天", "近期", "today")
_COLUMN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("同比", ("同比",)), ("环比", ("环比",)), ("变化率", ("变化率", "增幅")),
    ("差额", ("差额", "差异")), ("单均", ("单均", "均价")),
    ("参照", ("参照",)), ("同期", ("同期",)), ("上期", ("上期",)),
    ("预算", ("预算",)), ("当期", ("当期", "本期")),
)
_META_HINTS = ("链接", "地址", "入口", "怎么用", "怎么看", "有哪些指标", "有什么指标", "指标清单", "指标列表", "指标口径")
_ADVICE = re.compile(r"(如何|怎样|怎么|建议|策略|办法|方法论).{0,8}(提高|提升|改善|降低|优化|分析|理解|制定)|(?:策略|方法论|改进建议)")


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


def explicit_board_request(question: str) -> bool:
    """A named dashboard lookup must not fall through to memory or remote RAG."""
    return (registry_intent(question) or (any(n in question for n in _INTENT_NOUNS)
            and (needs_data(question) or any(h in question for h in _META_HINTS))))


def needs_data(question: str) -> bool:
    return (not any(hint in question for hint in _META_HINTS) and _ADVICE.search(question) is None
            and (any(hint in question for hint in _DATA_HINTS) or bool(requested_period(question))))


def is_trend_question(question: str) -> bool:
    return any(hint in (question or "") for hint in _TREND_HINTS)


# ── 证据选择 ────────────────────────────────────────────────


_YEAR = r"20\d{2}"
_ABS_PERIOD = re.compile(
    rf"(?:(?P<qy>{_YEAR})\s*年?\s*)?(?:[Qq]\s*(?P<q>[1-4])|第?\s*(?P<cq>[1-4一二三四])\s*季度)"
    rf"|(?P<dy>{_YEAR})\s*[-/.年]\s*(?P<dm>\d{{1,2}})\s*[-/.月]\s*(?P<dd>\d{{1,2}})(?:日|号)?"
    rf"|(?P<my>{_YEAR})\s*(?:[-/.]|年\s*)(?P<mm>\d{{1,2}})\s*月?"
    rf"|(?P<sy>{_YEAR})(?:\s*年(?:度|全年)?|(?=\s*(?:预算|参照|合计)))|(?P<sm>\d{{1,2}})\s*月(?:\s*(?P<sd>\d{{1,2}})[日号])?"
)
_WINDOW = re.compile(r"(?<!\d)(\d{1,3})\s*(?:天|日(?=窗口|滚动))")
_RELATIVE = {"昨天": -1, "昨日": -1, "前天": -2, "今天": 0, "今日": 0}


def _now() -> datetime:
    return datetime.now().astimezone()


def _period_keys(text: str) -> list[str]:
    keys = []
    for m in _ABS_PERIOD.finditer(text):
        if m['q'] or m['cq']:
            q = (m['q'] or m['cq']).translate(str.maketrans('一二三四', '1234'))
            key = f"{m['qy'] or '*'}Q{q}"
        elif m['dy']:
            key = f"{m['dy']}-{int(m['dm']):02}-{int(m['dd']):02}"
        elif m['my'] or m['sm']:
            key = f"{m['my'] or '*'}-{int(m['mm'] or m['sm']):02}"
            if m['sd']:
                key += f"-{int(m['sd']):02}"
        else:
            key = m['sy']
        keys.append(key)
    return list(dict.fromkeys(keys))


def _query_period_keys(question: str) -> list[str]:
    keys = _period_keys(question)
    today = _now().date()
    keys.extend((today + timedelta(days=delta)).isoformat() for word, delta in _RELATIVE.items() if word in question)
    if any(word in question for word in ("上月", "上个月")):
        keys.append((today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m'))
    if any(word in question for word in ("本月", "当月", "这个月")):
        keys.append(today.strftime('%Y-%m'))
    if "全年" in question and not keys:
        keys.append('全年')
    if "去年" in question:
        keys.append(str(today.year - 1))
    if "今年" in question or "本年" in question:
        keys.append(str(today.year))
    quarter = re.search(r"(上|本|这)个?季度", question)
    if quarter:
        quarter_index = today.year * 4 + (today.month - 1) // 3 - int(quarter[1] == "上")
        keys.append(f"{quarter_index // 4}Q{quarter_index % 4 + 1}")
    for relative in ("上周", "本周", "这周", "上星期", "本星期", "上个星期"):
        if relative in question:
            # No ISO-week series contract yet: an unsupported week is not an unscoped request.
            keys.append(relative)
    # Rolling windows are independent of the business date and must also match.
    keys.extend(f"{int(n)}天" for n in _WINDOW.findall(question))
    return list(dict.fromkeys(keys))


def requested_period(question: str) -> str:
    return ' '.join(_query_period_keys(question))


def _matches_keys(keys: list[str], local: str, fact_period: str) -> bool:
    absolute = [k for k in keys if not k.endswith('天')]
    explicit = _period_keys(local)
    periods = explicit or _period_keys(fact_period)
    if len(set(absolute)) > 1:
        # No cross-range aggregation or multi-period composites without explicit schema.
        return False
    for k in absolute:
        if k == '全年' and '全年' in local + fact_period:
            continue
        if not any(k == e or (k.startswith('*') and k[1:] == e[4:]) for e in periods):
            return False
    windows = {int(n) for n in _WINDOW.findall(local + ' ' + fact_period)}
    return all(int(k[:-1]) in windows for k in keys if k.endswith('天'))


def period_matches(query: str, fact_period: str, fact_column: str) -> bool:
    keys = _query_period_keys(query)
    return bool(keys) and _matches_keys(keys, fact_column, fact_period)


def is_recency_question(question: str) -> bool:
    return any(hint in (question or "") for hint in _RECENCY_HINTS)


def _fresh_key(key: str, today: date) -> bool:
    if key == today.strftime('%Y-%m'):
        return True
    try:
        return 0 <= (today - date.fromisoformat(key)).days <= 1
    except ValueError:
        return False


def _current_business_stamp(snapshot: Snapshot) -> bool:
    return any(_fresh_key(k, _now().date()) for k in _period_keys(snapshot.data_as_of))


def _stale_period_guard(question: str, snapshot: Snapshot) -> Unreadable | None:
    if is_recency_question(question) and not _current_business_stamp(snapshot):
        return Unreadable(REASON_STALE_PERIOD, snapshot.data_as_of)
    return None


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

    metrics = metric_hits(question, record)
    if not metrics:
        return [], REASON_METRIC_MISSING
    matched = [f for f in facts if _fact_metric_matches(f, metrics, record)]
    if not matched:
        return [], REASON_METRIC_MISSING
    narrowed, unknown_row = _narrow_by_row_dimension(question, record, matched)
    if unknown_row:
        return [], REASON_ROW_MISSING
    facts = narrowed or matched
    keys = _query_period_keys(question)
    if keys:
        facts = [f for f in facts if _matches_keys(keys, f"{f.label} {f.column}", f.period)]
        if not facts:
            return [], REASON_PERIOD_MISSING
    if is_recency_question(question):
        facts = [f for f in facts if _current_fact(f, snapshot)]
        if not facts:
            return [], REASON_STALE_PERIOD
    # Every requested comparison basis and unit must hold on the same fact.
    columns = [tokens for _, tokens in _COLUMN_HINTS if any(t in question for t in tokens)]
    units = _requested_units(question)
    if units:
        facts = [f for f in facts if _matches_units(f, units)]
        if not facts:
            return [], REASON_COLUMN_MISSING
    if columns:
        facts = _filter_columns(facts, columns)
        if not facts:
            return [], REASON_COLUMN_MISSING
    elif not any(any(m.casefold() in f.column.casefold() for m in metrics) for f in facts):
        if len({f.period for f in facts if f.period}) <= 1:
            facts = _default_column(facts)
            if not facts:
                return [], REASON_COLUMN_MISSING
    return facts, ""


def _fact_metric_matches(fact: EvidenceFact, metrics: list[str], record: DashboardRecord) -> bool:
    # A substring alone is not proof: 不一致率 must not answer 一致率 and
    # non-operating revenue must not answer total revenue. Strip only known
    # decorations (period, unit, sorting glyph) before requiring equality.
    for text in (fact.label, fact.column):
        if text in metrics:
            return True
        present = metric_hits(text, record)
        if present and not set(present).intersection(metrics):
            continue
        bare = _ABS_PERIOD.sub('', text)
        bare = re.sub(r"(?:近|最近|滚动)?\s*\d+\s*天(?:滚动)?", '', bare)
        bare = re.sub(r"[（(][^（）()]*[）)]", '', bare)
        bare = bare.strip(' ·:：/（）()▾▼%')
        if any(bare.casefold() == metric.casefold() for metric in metrics):
            return True
    return False


def _current_fact(fact: EvidenceFact, snapshot: Snapshot) -> bool:
    # Timestamp of a render/refresh never upgrades a historical fact.
    local = _period_keys(f"{fact.label} {fact.column}") or _period_keys(fact.period)
    return _current_business_stamp(snapshot) and (not local or all(_fresh_key(k, _now().date()) for k in local))


_UNITS = re.compile(r"万元|千元|元/单|(?<![千万])元|千单|%")


def _requested_units(question: str) -> set[str]:
    # Currency or '%' in a supplied target is not a requested display unit.
    return {m[1] for m in re.finditer(r"(?:单位(?:为|是)?|以|按|多少|[（(])\s*(万元|千元|元/单|元|千单|%)", question)}


def _matches_units(fact: EvidenceFact, units: set[str]) -> bool:
    return units.issubset(set(_UNITS.findall(fact.unit + ' ' + fact.column + ' ' + fact.value)))


def _filter_columns(facts: list[EvidenceFact], columns: list[tuple[str, ...]]) -> list[EvidenceFact]:
    result = [f for f in facts if all(any(t in f.column or t in f.unit for t in tokens) for tokens in columns)]
    if not any('单均' in tokens for tokens in columns):
        return [f for f in result if '单均' not in f.unit and '单均' not in f.column]
    return result


def _narrow_by_row_dimension(
    question: str, record: DashboardRecord, facts: list[EvidenceFact]
) -> tuple[list[EvidenceFact], bool]:
    """Use full row values, not arbitrary n-grams ending in the same character."""
    labels = {f.label.strip() for f in facts} - set(record.metrics)
    lowered = question.casefold()
    matches = {label for label in labels if label and re.search(
        r"(?<![a-z0-9])" + re.escape(label.casefold()) + r"(?![a-z0-9])", lowered
    )}
    for model in re.findall(r"(?i)(?:iphone|pixel|mate|galaxy|redmi)\s*[a-z]*\d+(?:\s*(?:pro|max|plus|ultra))*", question):
        if labels and model.strip().casefold() not in {label.casefold() for label in matches}:
            return [], True
    if matches:
        matches = {lab for lab in matches if not any(lab != other and lab in other for other in matches)}
        return [f for f in facts if f.label in matches], False
    # Reject a named site/model missing from that table. Suffixes are domain
    # types, not the final character of an arbitrary metric such as 营收.
    suffixes = ("仓", "库", "站", "中心", "门店")
    for suffix in suffixes:
        if any(label.endswith(suffix) for label in labels) and re.search(r"[\w-]+" + suffix, question):
            return [], True
    if labels and re.search(r"(?:机型|站点|仓别|门店)\s*(?:为|是|[:：])\s*[^，。？? ]+", question):
        return [], True
    return [], False


_PREFERRED_COLUMNS = ("预算", "当期", "本期", "合计")


def _default_column(facts: list[EvidenceFact]) -> list[EvidenceFact]:
    if not facts:
        return []
    for token in _PREFERRED_COLUMNS:
        picked = [f for f in facts if token in f.column]
        if picked:
            return picked
    first = facts[0].column
    return [f for f in facts if f.column == first] if len({f.column for f in facts}) == 1 else []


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


def _fact_numbers(facts: Iterable[EvidenceFact]) -> set[str]:
    return {n for f in facts for n in _numbers_in(f.value)}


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


def _fetch_snapshot(record: DashboardRecord, *, source_dir: str = "", live: bool = False) -> Snapshot | Unreadable:
    """取数入口：默认直连；开启会话缓存时走进程内 TTL 缓存（只缓存成功结果）。"""
    import os

    from iris.dashboards.session_cache import fetch_cached

    if live or not source_dir:
        return fetch(record)
    return fetch_cached(
        record,
        fetch=fetch,
        source_dir=source_dir,
        profile=os.environ.get("IRIS_DASHBOARD_PROFILE", ""),
        workspace=os.environ.get("IRIS_AGENT_ID", ""),
        selection=_view_selection(record),
    )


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
    # Units belong to each selected fact, not to an arbitrary table on the page.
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
    if not text or guard_numbers(text, _fact_numbers(facts[:6])):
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
    available = registry.load()
    hits = match(question, available, limit=len(available))
    named = [hit for hit in hits if named_record(question, hit.record)]
    if named:
        hits = named
    elif not (needs_data(question) or explicit_board_request(question)):
        hits = []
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
        if request is not None or explicit_board_request(question):
            return DashboardAnswer("无法读取本地看板台账，未查询其他来源。", {"mode": "registry_unavailable"})
        return None
    if request is not None and request.action in {"list", "find"}:
        return _type_summary(request, records)
    if not records:
        if request is not None:
            return _empty_type_result(request)
        if registry_intent(question) and not any(h in question for h in _META_HINTS):
            if is_deriving():
                return DashboardAnswer(REFUSAL_MARKDOWN, {"mode": "refused"})
            return _list_answer(question, registry.load())
        if explicit_board_request(question):
            return DashboardAnswer("没有定位到已登记的看板；请提供准确名称或别名。未查询其他来源。",
                                   {"mode": "registry_no_match", "fetched": False})
        return None

    root = getattr(registry, "root", None)
    source_dir = str(Path(root).resolve().parent) if root else ""
    return _build_matching_answer(question, request, records, hits, bundle, mode, source_dir)


def _build_matching_answer(
    question: str, request: _TypeRequest | None, records: list[DashboardRecord],
    hits: list[MatchHit], bundle: Any, mode: str, source_dir: str,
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
    clarification = [] if len(primary) == 1 else _clarify(record, hits)
    if not clarification and any(h in query for h in _META_HINTS):
        details = ("已登记指标：" + "、".join(record.metrics)) if "指标" in query else ""
        return DashboardAnswer(f"{record.name}：{record.url}" + (f"\n{details}" if details else ""),
                               {"mode": "registry_detail", "dashboard_id": record.id, "fetched": False})

    facts: list[EvidenceFact] = []
    failure: Unreadable | None = None
    if clarification:
        outcome = None  # 候选并列时不取数，先澄清（fail closed）
    elif (needs_data(query) or bool(metric_hits(query, record))) and _ADVICE.search(query) is None:
        if not metric_hits(query, record):
            failure = Unreadable(REASON_METRIC_MISSING)
            clarification = _metric_clarification(record)
            outcome = None
        else:
            outcome = _fetch_snapshot(record, source_dir=source_dir, live=is_recency_question(query))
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
        elif isinstance(outcome, Unreadable):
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
    # Only generated assertions need a numeric guard. Echoed question, URL,
    # guide and completeness are attributed metadata, never business evidence.
    offending = guard_numbers(note, _fact_numbers(facts[:6]))
    if offending:
        snapshot, facts, note = None, [], ""
        failure = Unreadable(REASON_GUARD, "数字校验未通过")
        text = render(question, record, failure, facts=[], clarification=clarification)
    payload = {
        "dashboard_id": record.id,
        "dashboard_name": record.name,
        "url": record.url,
        "status": record.status,
        "completeness": record.completeness(),
        "fetched": snapshot is not None,
        "unreadable_reason": failure.reason if failure is not None else "",
        "data_as_of": snapshot.data_as_of if snapshot is not None else "",
        "data_stamp_label": snapshot.data_stamp_label if snapshot is not None else "",
        "generated_at": snapshot.generated_at if snapshot is not None else "",
        "captured_at": snapshot.captured_at if snapshot is not None else "",
        "evidence": [f.render() for f in facts] if snapshot is not None else [],
        "selected_facts": [{"row": f.label, "column": f.column, "unit": f.unit, "period": f.period,
                            "value": f.value, "table_index": f.table_index} for f in facts],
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
        "请指定一份看板后再取数。",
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
