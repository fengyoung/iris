"""看板入库：平台判定、探测、规则预填。

预填遵循「抽取优先，生成其次」：能从页面结构直接拿到的字段一律照抄，
只有别名等无来源字段才留给 LLM（见 §10.5）。
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import urlsplit

from iris.dashboards.adapters import _data_as_of
from iris.dashboards.browser import PageCapture, capture, capture_state
from iris.dashboards.models import (
    STATUS_DRAFT,
    DashboardRecord,
    make_fingerprint,
    make_id,
    sanitize_filename,
)

ENV_PLATFORM_RULES = "IRIS_DASHBOARD_PLATFORM_RULES"
ENV_CLICKS = "IRIS_DASHBOARD_CLICKS"
ENV_CALIBER_CLICKS = "IRIS_DASHBOARD_CALIBER_CLICKS"

#: 未匹配任何规则时的手动登记兜底
GENERIC_PLATFORM = "other"

#: 内建通用 path 规则（不含任何主机名）；主机仍需显式写入 ALLOWED_HOSTS
BUILTIN_PLATFORM_RULES: tuple[tuple[str, str], ...] = (
    (r"/app/(?P<ref>app_[A-Za-z0-9]+)", "miaoda"),
    (r"/drive/shares/(?P<ref>[A-Za-z0-9-]+)", "zloop"),
    (r"/base/(?P<ref>[A-Za-z0-9]+)", "feishu_base"),
    (r"/sheets/(?P<ref>[A-Za-z0-9]+)", "feishu_sheet"),
    (r"/wiki/(?P<ref>[A-Za-z0-9]+)", "feishu_wiki"),
)

_ADAPTER_BY_PLATFORM = {
    "miaoda": "miaoda",
    "zloop": "zloop",
    "feishu_base": "feishu_base",
    "feishu_sheet": "feishu_sheet",
}

_CALIBER_RE = re.compile(r"^口径[：:]\s*(.+)$", re.MULTILINE)
_METRIC_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,10}(?:率|量|额|利润|成本|收入|单均|占比)"
    r"|[\u4e00-\u9fa5]{2,8}数(?!据))"
)
_PITFALL_HINTS = ("注意", "误读", "不要混", "参照含", "不可比", "暂无可比", "需加回")
_PERIOD_TOKENS = ("全年", "季度", "月度", "日", "周")
#: 开箱可用的非敏感默认：仅 UI 文案，不含任何主机或租户信息
DEFAULT_CLICKS: dict[str, str] = {"miaoda": "报表视图"}
DEFAULT_CALIBER_CLICKS: dict[str, str] = {}
_LABEL_NOISE = {
    "合计", "更多指标", "更新数据", "打开预算套表", "预算说明", "看板视图", "报表视图",
    "取数配置", "全部展开", "全部折叠", "来源", "上版预算", "期间", "返回看板 / 报表",
}


@dataclass
class Prefill:
    """预填结果：字段 + 来源 + 置信度 + 待人工确认项。"""

    record: DashboardRecord
    provenance: dict[str, str] = field(default_factory=dict)
    review_needed: list[str] = field(default_factory=list)

    analysis_type_suggestion: tuple[str, str] | None = None

    def summary(self) -> list[str]:
        lines = []
        for key in ("name", "metrics", "dimensions", "caliber", "pitfalls"):
            value = self.provenance.get(key, "")
            lines.append(f"{key}: {value}")
        return lines


def _parse_pairs(raw: str) -> dict[str, str]:
    """解析 ``name=value;name=value`` 形式的配置。"""
    result: dict[str, str] = {}
    for chunk in (raw or "").split(";"):
        name, sep, value = chunk.partition("=")
        if sep and name.strip() and value.strip():
            result[name.strip().lower()] = value.strip()
    return result


def platform_rules(
    env: Mapping[str, str] | None = None,
) -> list[tuple[re.Pattern[str], str]]:
    """内建通用 path 规则 + 环境变量追加/覆盖（同平台名后者优先）。"""
    source = env if env is not None else os.environ
    merged: dict[str, str] = {name: pattern for pattern, name in BUILTIN_PLATFORM_RULES}
    merged.update(_parse_pairs(source.get(ENV_PLATFORM_RULES, "")))
    rules: list[tuple[re.Pattern[str], str]] = []
    for name, regex in merged.items():
        try:
            rules.append((re.compile(regex), name))
        except re.error:
            continue
    return rules


def click_labels(platform: str, env: Mapping[str, str] | None = None) -> list[str]:
    source = env if env is not None else os.environ
    merged = dict(DEFAULT_CLICKS)
    merged.update(_parse_pairs(source.get(ENV_CLICKS, "")))
    label = merged.get(platform, "")
    return [label] if label else []


def caliber_click_labels(
    platform: str, env: Mapping[str, str] | None = None
) -> list[str]:
    source = env if env is not None else os.environ
    merged = dict(DEFAULT_CALIBER_CLICKS)
    merged.update(_parse_pairs(source.get(ENV_CALIBER_CLICKS, "")))
    label = merged.get(platform, "")
    return [label] if label else []


def detect_platform(url: str, env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """由 URL 判定平台与平台内标识；未配置规则时返回 GENERIC_PLATFORM。"""
    for pattern, platform in platform_rules(env):
        match = pattern.search(url or "")
        if match and "ref" in (match.groupdict() or {}):
            return platform, match.group("ref")
        if match:
            return platform, ""
    return GENERIC_PLATFORM, ""


def probe(url: str, platform: str) -> PageCapture:
    """按平台配置的点击文案打开页面（如「报表视图」）。"""
    return capture(url, clicks=click_labels(platform), wait_ms=8_000)


def probe_caliber(url: str, platform: str) -> PageCapture | None:
    """部分看板的口径写在独立说明页；未配置入口文案时跳过。"""
    labels = caliber_click_labels(platform)
    if not labels:
        return None
    captured = capture(url, clicks=labels, wait_ms=6_000)
    return captured if captured.ok else None


def extract_caliber_table(captured: PageCapture | None, limit: int = 10) -> str:
    """从口径说明表中抽取「科目 → 编制说明」条目。"""
    if captured is None:
        return ""
    lines: list[str] = []
    for table in captured.tables:
        for row in table:
            if len(row) < 2:
                continue
            subject = _clean(row[0]).replace("来源 ↗", "").lstrip("▸▾▶▼ ").strip()
            detail = (
                _clean(row[1]).replace("来源 ↗", "").replace("部门例子", "").strip()
            )
            if not (2 <= len(subject) <= 14) or len(detail) < 15:
                continue
            if subject in _LABEL_NOISE:
                continue
            if len(detail) > MAX_CALIBER_ENTRY:
                detail = detail[:MAX_CALIBER_ENTRY] + "…"
            lines.append(f"- **{subject}**：{detail}")
            if len(lines) >= limit:
                break
    text = "\n".join(lines)
    return text[:MAX_CALIBER_CHARS]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip()
        if key and key not in seen and key not in _LABEL_NOISE:
            seen.add(key)
            out.append(key)
    return out


def _title_objects(title: str) -> list[str]:
    """业务对象取自标题分段；年份/预算等修饰语不是业务对象。"""
    parts = re.split(r"[·|—\-,，/]", title or "")
    cleaned = [_clean(part) for part in parts]
    return _unique(
        [
            part
            for part in cleaned
            if len(part) >= 2 and not re.match(r"^\d{4}\s*年", part)
        ]
    )


_DIMENSION_HEADERS = ("站点", "机型", "系列", "品类", "期间", "原因", "日期", "月份", "仓库")
_UNIT_SUFFIX = re.compile(r"\s*(千单|千元|万元|元|%|单|个)$")
_DROP_LABEL_HINTS = ("衔接", "合计", "小计", "占位")
_DROP_LABEL_EXACT = frozenset({"划入", "划出", "变化率", "差额", "占比", "合计"})

#: 口径正文上限：防止把整篇财务说明灌进台账
MAX_CALIBER_CHARS = 4000
#: 单条口径说明上限
MAX_CALIBER_ENTRY = 400
#: 金额/比例特征：只做标注，不改写（是否脱敏由台账策略决定）
_AMOUNT_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?\s*(?:万元|亿元|千元|元|%)")


def _strip_unit(label: str) -> str:
    text = _clean(label).lstrip("▸▾▶▼└├─ ").strip()
    return _UNIT_SUFFIX.sub("", text).strip()


def _looks_like_metric(label: str) -> bool:
    if not (2 <= len(label) <= 14):
        return False
    if label in _DROP_LABEL_EXACT:
        return False
    if any(hint in label for hint in _DROP_LABEL_HINTS):
        return False
    if label.endswith(("库", "中心", "仓")):
        return False
    return not any(ch.isdigit() for ch in label)


def _header_row(table: list[list[str]]) -> list[str]:
    return [_clean(cell) for cell in table[0]] if table else []


def _is_dimension_table(headers: list[str]) -> bool:
    first = headers[0] if headers else ""
    return any(key in first for key in _DIMENSION_HEADERS)


def extract_metrics(captured: PageCapture) -> list[str]:
    """指标抽取规则：

    - 首列表头含「科目」→ 首列即指标名（损益表形态）
    - 首列表头是维度名（站点/机型/…）→ 指标在表头其余列
    - 其余情况取表头 + 正文指标词
    """
    candidates: list[str] = []
    for table in captured.tables:
        headers = _header_row(table)
        if not headers:
            continue
        if any("科目" in h for h in headers[:1]):
            for row in table[1:]:
                label = _strip_unit(row[0]) if row else ""
                if _looks_like_metric(label):
                    candidates.append(label)
            continue
        if _is_dimension_table(headers):
            for cell in headers[1:]:
                label = _strip_unit(cell)
                if _looks_like_metric(label):
                    candidates.append(label)
            continue
        for cell in headers:
            label = _strip_unit(cell)
            if _looks_like_metric(label):
                candidates.append(label)
    for match in _METRIC_RE.finditer(captured.text):
        label = _strip_unit(match.group(1))
        if (
            _looks_like_metric(label)
            and len(label) <= 10
            and not any(ch in label for ch in "按及与的")
            and captured.text.count(label) >= 2
        ):
            candidates.append(label)
    return _unique(candidates)[:24]


def extract_dimensions(captured: PageCapture) -> list[str]:
    found = [token for token in _PERIOD_TOKENS if token in captured.text]
    dims = [f"期间-{token}" for token in found]
    for candidate in ("重质检", "轻质检", "站点", "机型"):
        if candidate in captured.text:
            dims.append(candidate)
    return _unique(dims)


def extract_caliber(captured: PageCapture) -> str:
    match = _CALIBER_RE.search(captured.text)
    if match:
        return _clean(match.group(1))
    return ""


def extract_pitfalls(captured: PageCapture, limit: int = 5) -> list[str]:
    hits = [
        _clean(line)
        for line in captured.text.splitlines()
        if any(hint in line for hint in _PITFALL_HINTS)
    ]
    return _unique([line for line in hits if 6 <= len(line) <= 160])[:limit]


MIN_CONTENT_CHARS = 80


def has_meaningful_content(captured: PageCapture) -> bool:
    """页面是否真的渲染出内容。

    登录态失效时平台常把分享链接重定向到公开首页：标题正常、正文为空、
    无表格无画布。这种页面不能当作预填依据，否则会写入无指标的假台账。
    """
    return capture_state(captured) == "ready"


def build_manual_draft(
    url: str,
    note: str = "",
    *,
    platform: str = GENERIC_PLATFORM,
    platform_ref: str = "",
) -> Prefill:
    """未配置该平台的抓取规则时的兜底：不打开浏览器，只登记链接。"""
    name = _guess_name_from_url(url)
    # 手工登记没有平台 token，用 URL 指纹保证 id 唯一，避免互相覆盖
    token = platform_ref or hashlib.sha1(
        (url or "").strip().encode("utf-8")
    ).hexdigest()[:10]
    record = DashboardRecord(
        id=make_id(platform, token),
        name=name,
        url=url,
        platform=platform,
        platform_ref=platform_ref,
        status=STATUS_DRAFT,
        access_adapter="manual",
        access_readable="false",
        review_needed=["aliases"],
        sections={
            "这个看板能回答什么": f"{name}：待人工补充。",
            "指标口径": "",
            "怎么看": "1. 打开链接确认数据期间与统计范围",
            "常见误读": "",
        },
    )
    record.fingerprint = make_fingerprint(record.name, record.metrics, record.business_objects)
    return Prefill(
        record=record,
        provenance={"name": f"URL 推断 → {sanitize_filename(name)}.md",
                    "note": note or "未配置平台规则，按手动登记处理"},
        review_needed=["aliases"],
    )


def _guess_name_from_url(url: str) -> str:
    path = urlsplit(url or "").path.rstrip("/")
    tail = path.rsplit("/", 1)[-1] if path else ""
    return tail or "未命名看板"


def build_draft(
    url: str,
    captured: PageCapture,
    *,
    caliber_capture: PageCapture | None = None,
) -> Prefill:
    """把抓取结果转成 draft 台账（规则抽取，不含 LLM）。"""
    platform, ref = detect_platform(url)
    name = _clean(captured.title) or "未命名看板"
    metrics = extract_metrics(captured)
    objects = _title_objects(name) or [name]
    dimensions = extract_dimensions(captured)
    caliber = extract_caliber_table(caliber_capture) or extract_caliber(captured)
    pitfalls = extract_pitfalls(captured)

    sections = {
        "这个看板能回答什么": f"{name}：{('、'.join(objects))} 相关指标的口径与现状。",
        "指标口径": caliber,
        "怎么看": _reading_guide(platform, captured),
        "常见误读": "\n".join(f"- {line}" for line in pitfalls) if pitfalls else "",
    }
    record = DashboardRecord(
        id=make_id(platform, ref),
        name=name,
        url=url,
        platform=platform,
        platform_ref=ref,
        status=STATUS_DRAFT,
        business_objects=objects,
        metrics=metrics,
        dimensions=dimensions,
        update_frequency="",
        data_as_of=_data_as_of(f"{captured.title}\n{captured.text}"),
        access_adapter=_ADAPTER_BY_PLATFORM.get(platform, "manual"),
        access_readable="true" if captured.ok else "false",
        review_needed=["aliases"],
        sections=sections,
    )
    record.fingerprint = make_fingerprint(record.name, record.metrics, record.business_objects)
    provenance = {
        "name": f"页面标题 → {sanitize_filename(name)}.md",
        "metrics": f"表格/正文抽到 {len(metrics)} 个指标",
        "dimensions": f"抽出 {len(dimensions)} 个维度",
        "caliber": "页面口径段" if caliber else "未找到口径段",
        "pitfalls": f"页面提示语 {len(pitfalls)} 条",
        "sensitive_amounts": str(len(_AMOUNT_RE.findall(caliber))),
    }
    return Prefill(
        record=record, provenance=provenance, review_needed=["aliases"],
        analysis_type_suggestion=suggest_analysis_type(captured.title, captured.text),
    )


def suggest_analysis_type(title: str, page_text: str) -> tuple[str, str] | None:
    """只用本地页面中的用途证据；日期、刷新频率等不参与判断。"""
    text = f"{title}\n{page_text[:6000]}"
    routine = any(hint in text for hint in (
        "常规看板", "日常监控", "日常经营跟踪", "日常查看", "常态化监控", "核心指标总览", "经营指标总览",
    ))
    thematic = any(hint in text for hint in (
        "专题分析", "专项分析", "归因分析", "研究问题", "验证假设", "效果评估", "根因分析", "标注对照",
    ))
    if routine == thematic:
        return None
    if routine:
        return "routine", "页面说明指向日常监控、经营跟踪或核心指标总览"
    return "thematic", "页面说明指向具体问题、归因、对照或效果评估"


def _reading_guide(platform: str, captured: PageCapture) -> str:
    """阅读指引只依赖抓取到的事实，不依赖具体平台名称。"""
    lines: list[str] = ["1. 先确认页面标注的数据期间与统计范围"]
    if captured.tables:
        lines.append(f"2. 页面含 {len(captured.tables)} 张表格，优先看表格取数")
    else:
        lines.append("2. 若页面有「报表视图 / 表格」入口，优先切过去获取明细")
    if captured.canvas_count:
        lines.append(
            f"3. 图表为画布渲染（{captured.canvas_count} 个），明细需切表格或看报表视图"
        )
    else:
        lines.append("3. 按页面筛选器选择期间与维度后下钻")
    return "\n".join(lines)
