"""取数适配器：把看板页面转成结构化证据，失败则返回不可读原因。

约定：**任何适配器都不抛异常**，失败一律返回 :class:`Unreadable`。

证据模型（v2）：表格被解析成 :class:`EvidenceFact`，保留「行标签 / 列名 / 单位 /
期间」四要素，避免调用方从一行里随手挑第一个数字。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from iris.dashboards.browser import BrowserUnavailable, capture, capture_state
from iris.dashboards.freshness import extract_data_stamp as extract_data_stamp, generated_stamp
from iris.dashboards.models import DashboardRecord

REASON_LOGIN = "login_required"
REASON_TIMEOUT = "timeout"
REASON_NO_ADAPTER = "no_adapter"
REASON_MANUAL = "manual"
REASON_STRUCTURE = "structure_changed"
REASON_GUARD = "guard_failed"
REASON_NO_SERIES = "no_time_series"
REASON_PERIOD_MISSING = "period_not_found"
REASON_METRIC_MISSING = "metric_not_found"
REASON_COLUMN_MISSING = "column_not_found"
REASON_STALE_PERIOD = "stale_period"
REASON_ROW_MISSING = "row_not_found"

REASON_LABELS: dict[str, str] = {
    REASON_LOGIN: "请在现有专用窗口完成平台登录（勿另开会话）",
    "origin_not_allowed": "常驻进程未获准访问该主机",
    "client_origin_not_allowed": "调用侧未配置此访问主机",
    "origin_not_allowed_after_redirect": "跳转目的地未获准",
    "preview_pending": "页面仍在准备预览，等待预算已用完",
    "redirect_mismatch": "最终页面不是请求的分享页",
    "permission_denied": "平台提示无权限",
    "no_evidence": "页面未呈现有效数据",
    "network_error": "页面读取失败，未获得数据",
    "server_unavailable": "常驻浏览器不可用",
    "lock_unavailable": "浏览器配置正被占用",
    "server_capture_failed": "常驻浏览器未完成读取",
    "browser_unavailable": "未安装或无法启动专用浏览器",
    REASON_TIMEOUT: "抓取超时，页面未在限定时间内渲染完成",
    REASON_NO_ADAPTER: "该平台暂未接入取数通道",
    REASON_MANUAL: "该看板需人工提供数据（导出或截图）",
    REASON_STRUCTURE: "页面结构已变化，未解析到表格",
    REASON_GUARD: "回答中的数字缺少证据来源，已降级为阅读指引",
    REASON_NO_SERIES: "只取到单期数据，无法判断趋势（不推测）",
    REASON_PERIOD_MISSING: "看板未提供所问期间的数据（不跨期间替代）",
    REASON_METRIC_MISSING: "看板中未找到所问指标（不用其他指标替代）",
    REASON_COLUMN_MISSING: "看板中未找到所问口径列（不用其他列替代）",
    REASON_STALE_PERIOD: "该看板为固定历史期间，不能当作「最近/当月」数据",
    REASON_ROW_MISSING: "问句指定的维度值在表格中不存在（不跨维度替代）",
}

_NUMBER_RE = re.compile(r"^[-+−]?[\d,]+(?:\.\d+)?\s*(?:万元|元|%|千元|千单)?$")
_NUMERIC_ANY = re.compile(r"^[-+−]?[\d,]+(?:\.\d+)?\s*(?:万元|元|%|千元|千单)?$")
_UNIT_TOKENS = ("千元", "万元", "%", "千单", "元")
_DATA_AS_OF_RE = re.compile(r"取数于\s*([0-9]{1,2}/[0-9]{1,2}\s*[0-9]{1,2}:[0-9]{2})")
_PERIOD_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月")
_PERIOD_IN_TEXT = re.compile(
    r"(20\d{2}\s*年|全年|第?\s*[1-4]\s*季度|\d{1,2}\s*月|Q[1-4])"
)
_TREE_MARKS = "▸▾▶▼└├─ "


def _clean_label(label: str) -> str:
    """去掉树形折叠标记与换行，拼成单行标签。"""
    text = " ".join(part.strip() for part in (label or "").splitlines())
    return text.strip(_TREE_MARKS)


def _is_number(cell: str) -> bool:
    return bool(_NUMERIC_ANY.match((cell or "").strip()))


def _unit_from_text(text: str) -> str:
    for token in _UNIT_TOKENS:
        if token in (text or ""):
            return token
    return ""


def parse_period(text: str) -> tuple[int | None, int | None]:
    """把期间文本解析成 (年, 月)；无法解析的维度返回 (None, None)。

    月份必须按数值比较，不能做子串匹配（「1 月」不应命中「11 月」）。
    """
    source = text or ""
    match = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", source)
    if match:
        return int(match.group(1)), int(match.group(2))
    compact = re.search(r"(20\d{2})[-/](\d{1,2})", source)
    if compact:
        return int(compact.group(1)), int(compact.group(2))
    year = re.search(r"(20\d{2})\s*年", source)
    month = re.search(r"(?<!\d)(\d{1,2})\s*月", source)
    return (
        int(year.group(1)) if year else None,
        int(month.group(1)) if month else (None if not year else None),
    )


def _period_from_text(text: str) -> str:
    """按「年+月 > 年 > 季度 > 月」的优先级取期间，避免把 2026 年 11 月截成 2026 年。"""
    source = text or ""
    for pattern, build in (
        (r"(20\d{2})[-/.年]\s*(\d{1,2})[-/.月]\s*(\d{1,2})(?:日)?", lambda m: f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}"),
        (r"(20\d{2})\s*年?\s*(Q[1-4]|第?[1-4]季度)", lambda m: f"{m[1]}年{m[2]}"),
        (r"(?:近|最近)?\s*(\d+)\s*天", lambda m: f"{m[1]}天"),
        (r"(20\d{2})[-/](\d{1,2})", lambda m: f"{m[1]}-{int(m[2]):02}"),
        (r"(20\d{2})\s*年\s*(\d{1,2})\s*月", lambda m: f"{m.group(1)}年{m.group(2)}月"),
        (r"(20\d{2})\s*年", lambda m: f"{m.group(1)}年"),
        (r"(第?\s*[1-4]\s*季度|Q[1-4])", lambda m: m.group(1).replace(" ", "")),
        (r"(\d{1,2})\s*月", lambda m: f"{m.group(1)}月"),
    ):
        match = re.search(pattern, source)
        if match:
            return build(match)
    return ""


@dataclass(frozen=True)
class EvidenceFact:
    """一条可引用的证据：指标行 × 口径列。"""

    label: str
    column: str
    value: str
    unit: str = ""
    period: str = ""
    table_index: int = 0

    def render(self) -> str:
        """带列名与单位的展示文本，避免把不同口径的数字混为一谈。"""
        head = f"{self.label}"
        if self.column:
            head += f"（{self.column}"
            head += f"，{self.unit}）" if self.unit and self.unit not in self.column else "）"
        elif self.unit:
            head += f"（{self.unit}）"
        return f"{head}：{self.value}"


@dataclass
class Unreadable:
    reason: str
    detail: str = ""

    @property
    def label(self) -> str:
        return REASON_LABELS.get(self.reason, self.reason)


@dataclass
class Snapshot:
    """一次成功取数的结果。数值不落盘，只在本次应答内使用。"""

    dashboard_id: str
    url: str
    title: str
    source: str
    tables: list[list[list[str]]] = field(default_factory=list)
    text: str = ""
    data_as_of: str = ""
    captured_at: str = field(
        default_factory=lambda: datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )

    generated_at: str = ""
    data_stamp_label: str = ""

    # ── 表格布局解析 ────────────────────────────────────────

    @staticmethod
    def _layout(
        table: list[list[str]],
    ) -> tuple[list[str], list[str], int]:
        """返回 (列名, 单位, 数据起始行)。

        两种布局：
        1. 双层表头：首行含「科目」等，次行为列名（如 2027 预算 / 2026 参照 / 差额）
        2. 单层表头：首行即列名，其余为数据
        """
        if not table:
            return [], [], 0
        header = [_clean_label(cell) for cell in table[0]]
        if len(header) > 1 and any("·" in cell for cell in header[1:]):
            # JS 已把多层 thead 展平为「组 · 列名」的单行表头
            columns, units = [], []
            for cell in header[1:]:
                group, _, column = cell.partition("·")
                columns.append(column.strip() or group.strip())
                units.append(group.strip())
            return columns, units, 1
        if len(table) >= 3:
            second = [_clean_label(cell) for cell in table[1]]
            data_len = len(table[2])
            looks_subheader = (
                bool(second)
                and not _is_number(second[0])
                and len(second) == data_len - 1
                and any(_is_number(c) for c in table[2][1:])
            )
            if looks_subheader:
                units = _distribute_units(header[1:], len(second))
                return second, units, 2
        columns = header[1:]
        units = [_unit_from_text(col) for col in columns]
        return columns, units, 1

    # ── 证据提取 ────────────────────────────────────────────

    def facts(self, limit: int = 400) -> list[EvidenceFact]:
        """把表格拆成「指标行 × 口径列」的证据列表。"""
        facts: list[EvidenceFact] = []
        for index, table in enumerate(self.tables):
            columns, units, start = self._layout(table)
            if not columns:
                continue
            for row in table[start:]:
                if not row:
                    continue
                label = _clean_label(row[0])
                if not label or len(label) > 40 or _is_number(label):
                    continue
                cells = row[1:]
                for position, column in enumerate(columns):
                    if position >= len(cells):
                        break
                    value = (cells[position] or "").strip()
                    lines = value.splitlines()
                    if len(lines) > 1 and all(line.strip().startswith(("占 ", "=", "＝")) for line in lines[1:]):
                        value = lines[0].strip()
                    if not _is_number(value):
                        continue
                    base_unit = units[position] if position < len(units) else ""
                    unit = "" if value.endswith("%") else _unit_for_label(label, base_unit)
                    period = _period_from_text(column) or _period_from_text(label)
                    facts.append(
                        EvidenceFact(
                            label=label,
                            column=column,
                            value=value,
                            unit=unit if unit not in column else "",
                            period=period,
                            table_index=index,
                        )
                    )
                    if len(facts) >= limit:
                        return facts
        return facts

    def numeric_facts(self, limit: int = 40) -> list[tuple[str, str]]:
        """兼容旧接口：默认口径列（预算/首列）的 (指标, 数值) 对。"""
        chosen = _default_column(self.facts())
        return [(fact.label, fact.value) for fact in chosen[:limit]]

    def unit_hint(self) -> str:
        """从表头里找单位说明（如「金额及单量 千元 / 千单」）。"""
        for table in self.tables:
            for cell in table[0] if table else []:
                text = _clean_label(cell)
                if 2 <= len(text) <= 24 and any(token in text for token in _UNIT_TOKENS):
                    return text
        return ""

    def has_time_series(self) -> bool:
        """是否存在两期及以上数据（用于判断能否谈趋势）。"""
        periods = {f.period for f in self.facts() if f.period}
        return len(periods) >= 2

    def headline(self, limit: int = 6) -> list[str]:
        return [fact.render() for fact in _default_column(self.facts())[:limit]]


_QUANTITY_HINTS = ("单量", "数量", "单数", "台数", "件数", "单")
_AMOUNT_HINTS = ("金额", "成本", "收入", "营收", "收益", "利润", "效益", "费用", "额")


def _unit_for_label(label: str, base_unit: str) -> str:
    """金额/单量混合表按行标签选单位，避免质检单量被标成「千元」。"""
    if not base_unit:
        return ""
    if "单均" in base_unit:
        return base_unit  # 保留「单均」组标记，供口径列选择使用
    if any(hint in label for hint in _QUANTITY_HINTS):
        if "千单" in base_unit:
            return "千单"
        if "单" in base_unit:
            return "单"
        return base_unit
    if any(hint in label for hint in _AMOUNT_HINTS):
        for token in ("千元", "万元", "元"):
            if token in base_unit:
                return token
    if "千元" in base_unit and "千单" in base_unit:
        return ""  # 混合单位且行标签无法判断时不给单位，避免误标
    return base_unit


def _distribute_units(groups: list[str], count: int) -> list[str]:
    """把上层表头单位按列数均分到每个列名上。"""
    groups = [g for g in groups if g]
    if not groups or count <= 0:
        return [""] * count
    if len(groups) == count:
        return groups
    if count % len(groups) == 0:
        size = count // len(groups)
        return [groups[min(i // size, len(groups) - 1)] for i in range(count)]
    return [""] * count


_PREFERRED_COLUMNS = ("预算", "当期", "本期", "合计")


def _default_column(facts: list[EvidenceFact]) -> list[EvidenceFact]:
    """默认口径列：优先「预算/当期/合计」，否则取首列。"""
    if not facts:
        return []
    for token in _PREFERRED_COLUMNS:
        picked = [f for f in facts if token in f.column]
        if picked:
            return picked
    first_column = facts[0].column
    return [f for f in facts if f.column == first_column]


def _data_as_of(text: str) -> str:
    return extract_data_stamp(text)[0]


def _classify(captured: Any) -> Unreadable | None:
    state = capture_state(captured)
    return None if state == "ready" else Unreadable(state)


def _fetch_browser(
    record: DashboardRecord, clicks: list[str]
) -> Snapshot | Unreadable:
    try:
        captured = capture(record.url, clicks=clicks, wait_ms=8_000)
    except BrowserUnavailable:
        return Unreadable("browser_unavailable")
    failure = _classify(captured)
    if failure is not None:
        return failure
    if not captured.tables and not captured.text.strip():
        return Unreadable(REASON_STRUCTURE, "页面无文本与表格")
    page_text = f"{captured.title}\n{captured.text}"
    cutoff, label = extract_data_stamp(page_text)
    return Snapshot(
        dashboard_id=record.id,
        url=record.url,
        title=captured.title or record.name,
        source=record.access_adapter or "browser",
        tables=captured.tables,
        text=captured.text,
        data_as_of=cutoff, data_stamp_label=label, generated_at=generated_stamp(page_text),
    )


def fetch_miaoda(record: DashboardRecord) -> Snapshot | Unreadable:
    return _fetch_browser(record, ["报表视图"])


def fetch_zloop(record: DashboardRecord) -> Snapshot | Unreadable:
    return _fetch_browser(record, [])


def fetch_manual(record: DashboardRecord) -> Snapshot | Unreadable:
    return Unreadable(REASON_MANUAL)


_ADAPTERS: dict[str, Callable[[DashboardRecord], Snapshot | Unreadable]] = {
    "miaoda": fetch_miaoda,
    "zloop": fetch_zloop,
    "manual": fetch_manual,
}


def fetch(record: DashboardRecord) -> Snapshot | Unreadable:
    """按台账记录选择适配器取数。"""
    if record.status == "dead":
        return Unreadable(REASON_NO_ADAPTER, "台账已停用")
    if record.access_readable == "false":
        return Unreadable(REASON_NO_ADAPTER, "台账标记为不可读")
    handler = _ADAPTERS.get(record.platform, fetch_manual)
    return handler(record)
