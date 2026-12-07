"""看板台账的「用途归纳 / 别名建议」。

设计前提（与 docs §7.5 / §17.5 一致）：

- **默认纯规则**：不发任何网络请求，LLM 必须显式 opt-in 才启用。
- **隐私最小化**：发出去的只有经过清洗的「指标名 / 维度名」短标签，
  **不发**页面原文、表格、链接、金额、用户原始问题；不缓存任何数值。
- **推测不当事实**：所有建议都带 ``needs_confirmation=True``，
  正文写入时附 ⚠️ 标记，并进入 ``review_needed``，直到用户确认。

调用方（登记/应答）只需：

    from iris.dashboards.suggestions import apply, preview_block, suggest

    items = suggest(record, options=SuggestOptions(use_llm=flag))
    apply(record, items)        # 写正文 + review_needed + ⚠️ 标记
    print(preview_block(record, items))

LLM 路由：优先复用配置里已存在的 ``dashboard_suggest`` 规则；不存在时
回退到标准 ``task_type=qa`` 规则，**不修改用户的本地配置**。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from iris.core.exceptions import IrisRuntimeError
from iris.dashboards.models import DashboardRecord

PURPOSE_FIELD = "purpose"
ALIASES_FIELD = "aliases"

#: 正文中的醒目标记（用户确认后手动删除）
INFERRED_MARK = "> ⚠️ **AI 推测，未经确认** —— 核对后请删除本行标记"

#: 主开关：未设置为 "1" 时即使调用方传 use_llm 也走纯规则
ENV_LLM_OPT_IN = "IRIS_DASHBOARD_LLM_SUGGEST"

#: 发往模型的最大标签数 / 单标签长度
MAX_TOKENS = 12
MAX_TOKEN_LEN = 16

_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://", re.IGNORECASE),
    re.compile(r"\d[\d,]*\s*(?:万元|亿元|千元|元|人民币)"),
    re.compile(r"\d+(?:\.\d+)?\s*%"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    re.compile(r"\d{7,}"),
)
_AMOUNTISH_RE = re.compile(r"\d[\d,]*\s*(?:万元|亿元|千元|元|%)")
_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fa5.+-]")
_YEAR_PREFIX_RE = re.compile(r"^\d{4}\s*年?")
_GENERIC_SUFFIXES = ("看板", "报表", "台账", "总览", "对照表", "明细表")


class SuggestionPrivacyError(IrisRuntimeError):
    """待发送内容命中隐私红线。"""


@dataclass(frozen=True)
class SuggestOptions:
    """LLM 建议的开关。两个条件同时满足才会联网。"""

    use_llm: bool = False
    max_aliases: int = 4

    def llm_enabled(self) -> bool:
        if not self.use_llm:
            return False
        return os.environ.get(ENV_LLM_OPT_IN, "0").strip() == "1"


@dataclass(frozen=True)
class Suggestion:
    field: str
    value: Any
    source: str = "rule"
    confidence: str = "low"
    needs_confirmation: bool = True
    note: str = ""


@dataclass
class SuggestionResult:
    items: list[Suggestion] = field(default_factory=list)
    used_llm: bool = False
    fallback_reason: str = ""

    def by_field(self, name: str) -> Suggestion | None:
        for item in self.items:
            if item.field == name:
                return item
        return None


# ── 隐私：清洗与校验 ────────────────────────────────────────────


def redact_token(text: str) -> str:
    """把单个标签清洗成可外发 token：去链接、金额、邮箱、超长内容。"""
    value = (text or "").strip()
    value = re.sub(r"https?://\S+", "", value, flags=re.IGNORECASE)
    value = _AMOUNTISH_RE.sub("", value)
    value = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "", value)
    value = _PUNCT_RE.sub("", value)
    return value[:MAX_TOKEN_LEN].strip()


def assert_payload_safe(text: str) -> None:
    """发送前自检；命中任一红线即抛异常（宁可降级也不外发）。"""
    for pattern in _FORBIDDEN_PATTERNS:
        if pattern.search(text or ""):
            raise SuggestionPrivacyError(
                f"建议负载命中隐私红线：{pattern.pattern}"
            )


def build_payload(record: DashboardRecord) -> dict[str, list[str]]:
    """构造最小外发负载：只有清洗后的短标签，无原文、无链接、无金额。"""
    tokens: dict[str, list[str]] = {}
    for key, values in (
        ("metrics", record.metrics),
        ("dimensions", record.dimensions),
        ("objects", record.business_objects),
    ):
        cleaned = [redact_token(v) for v in values]
        tokens[key] = [v for v in dict.fromkeys(cleaned) if v][:MAX_TOKENS]
    text = json.dumps(tokens, ensure_ascii=False)
    assert_payload_safe(text)
    return tokens


# ── 纯规则建议 ──────────────────────────────────────────────────


def _clean_name_parts(name: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[·|—\-,，/\s]+", name or "") if p.strip()]
    out: list[str] = []
    for part in parts:
        stripped = _YEAR_PREFIX_RE.sub("", part).strip()
        if stripped and stripped not in out:
            out.append(stripped)
    return out


def rule_aliases(record: DashboardRecord, limit: int = 4) -> list[str]:
    """从名称结构派生别名候选（低置信，必须人工确认）。"""
    name = record.name.strip()
    parts = _clean_name_parts(name)
    candidates: list[str] = []
    if parts:
        candidates.append("".join(parts))
        candidates.append("-".join(parts))
        if len(parts) >= 2:
            candidates.append(parts[0] + parts[-1])
    for part in parts:
        for suffix in _GENERIC_SUFFIXES:
            if part.endswith(suffix) and len(part) > len(suffix) + 1:
                candidates.append(part[: -len(suffix)])
    cleaned = [c for c in dict.fromkeys(candidates) if c and c != name]
    return cleaned[:limit]


def rule_purpose(record: DashboardRecord) -> str:
    """不联网的用途归纳：只拼接结构信息，不引入任何外部事实。"""
    objects = "、".join(record.business_objects[:3]) or "该主题"
    metrics = "、".join(record.metrics[:3])
    if metrics:
        return f"用于查看{objects}相关指标（{metrics} 等）的数值、口径与分布。"
    return f"用于查看{objects}相关指标的数值与口径。"


# ── LLM 建议（可选） ────────────────────────────────────────────


def _resolve_bundle(bundle: Any) -> Any:
    """允许调用方不传 bundle：仅在真正要联网时才惰性读取配置。"""
    if bundle is not None:
        return bundle
    from iris.config import load_config_bundle
    from iris.utils.paths import get_project_root

    return load_config_bundle(get_project_root())


def _route_context(bundle: Any) -> dict[str, Any]:
    """优先复用已有 dashboard_suggest 规则，否则回退标准 qa 规则。"""
    base: dict[str, Any] = {"input_type": "text", "task_type": "qa"}
    try:
        rules = bundle.llm["routing"]["rules"]
    except Exception:  # noqa: BLE001 - 配置不可读时按标准规则走
        return base
    for rule in rules or []:
        match = rule.get("match") or {}
        if match.get("task_type") == "dashboard_suggest":
            return {"input_type": "text", "task_type": "dashboard_suggest"}
    return base


def _llm_prompt(payload: dict[str, list[str]]) -> str:
    return (
        "下面是某个数据看板的指标名与维度名（仅标签，无原文、无链接、无金额）。"
        "请给出：1) 一句话用途归纳；2) 最多 4 个口语别名。"
        "只输出 JSON：{\"purpose\": \"...\", \"aliases\": [\"...\"]}\n"
        f"指标：{'、'.join(payload.get('metrics', []))}\n"
        f"维度：{'、'.join(payload.get('dimensions', []))}\n"
        f"对象：{'、'.join(payload.get('objects', []))}\n"
    )


def _parse_llm_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型未返回 JSON 对象")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型返回不是对象")
    return data


def _llm_suggestions(
    record: DashboardRecord, bundle: Any, llm: Any, limit: int
) -> list[Suggestion]:
    payload = build_payload(record)
    prompt = _llm_prompt(payload)
    assert_payload_safe(prompt)
    if llm is None:
        from iris.llm.service import LLMService

        llm = LLMService(bundle)
    result = llm.generate(
        prompt,
        route_context=_route_context(bundle),
        temperature=0.2,
        max_tokens=300,
        use_cache=False,  # 不缓存：避免把看板标签留在缓存里
    )
    data = _parse_llm_json(getattr(result, "text", ""))

    items: list[Suggestion] = []
    purpose = str(data.get("purpose") or "").strip()
    if purpose:
        assert_payload_safe(purpose)
        items.append(
            Suggestion(
                field=PURPOSE_FIELD,
                value=purpose[:120],
                source="llm",
                confidence="medium",
                note="模型归纳，需人工核对",
            )
        )
    aliases = data.get("aliases")
    if isinstance(aliases, list):
        cleaned = [
            redact_token(str(a))
            for a in aliases
            if isinstance(a, str) and str(a).strip()
        ]
        cleaned = [a for a in dict.fromkeys(cleaned) if a and a != record.name]
        if cleaned:
            items.append(
                Suggestion(
                    field=ALIASES_FIELD,
                    value=cleaned[:limit],
                    source="llm",
                    confidence="low",
                    note="模型建议，需人工核对",
                )
            )
    return items


def suggest(
    record: DashboardRecord,
    *,
    options: SuggestOptions | None = None,
    bundle: Any = None,
    llm: Any = None,
) -> SuggestionResult:
    """返回建议。默认纯规则；LLM 需 env + 参数双重 opt-in，失败即降级。"""
    opts = options or SuggestOptions()
    rules = [
        Suggestion(field=PURPOSE_FIELD, value=rule_purpose(record), source="rule"),
        Suggestion(
            field=ALIASES_FIELD,
            value=rule_aliases(record, opts.max_aliases),
            source="rule",
        ),
    ]
    rules = [item for item in rules if item.value]
    if not opts.llm_enabled():
        reason = (
            f"opt-in 未开启（需设置 {ENV_LLM_OPT_IN}=1）" if opts.use_llm else ""
        )
        return SuggestionResult(items=rules, used_llm=False, fallback_reason=reason)
    try:
        bundle = _resolve_bundle(bundle)
    except Exception as exc:  # noqa: BLE001 - 取配置失败不阻断登记
        return SuggestionResult(
            items=rules,
            used_llm=False,
            fallback_reason=f"配置不可用（{type(exc).__name__}），已降级为规则",
        )
    try:
        llm_items = _llm_suggestions(record, bundle, llm, opts.max_aliases)
    except SuggestionPrivacyError:
        return SuggestionResult(
            items=rules, used_llm=False, fallback_reason="隐私校验未通过，已降级为规则"
        )
    except Exception as exc:  # noqa: BLE001 - 任何失败都降级，不阻断登记
        return SuggestionResult(
            items=rules,
            used_llm=False,
            fallback_reason=f"模型建议不可用（{type(exc).__name__}），已降级为规则",
        )
    if not llm_items:
        return SuggestionResult(
            items=rules, used_llm=False, fallback_reason="模型未给出有效建议，已降级为规则"
        )
    merged = {item.field: item for item in rules}
    for item in llm_items:
        merged[item.field] = item
    return SuggestionResult(items=list(merged.values()), used_llm=True)


# ── 落地：正文标记 / 预览 / 问答提示 ────────────────────────────


def apply(record: DashboardRecord, result: SuggestionResult) -> DashboardRecord:
    """把建议写进台账：正文附 ⚠️ 标记，并登记 review_needed。"""
    for item in result.items:
        if item.field == PURPOSE_FIELD:
            current = (record.sections.get("这个看板能回答什么") or "").strip()
            if current and current != "TODO":
                continue
            record.sections["这个看板能回答什么"] = (
                f"{INFERRED_MARK}\n{item.value}"
            )
            if PURPOSE_FIELD not in record.review_needed:
                record.review_needed.append(PURPOSE_FIELD)
        elif item.field == ALIASES_FIELD and item.value:
            for alias in item.value:
                if alias not in record.aliases:
                    record.aliases.append(alias)
            if ALIASES_FIELD not in record.review_needed:
                record.review_needed.append(ALIASES_FIELD)
    return record


def preview_block(record: DashboardRecord, result: SuggestionResult) -> str:
    """给 CLI diff 审查用的预览块（含来源与置信度）。"""
    lines = ["预填建议（⚠️ 均未经确认）:"]
    for item in result.items:
        value = item.value if isinstance(item.value, str) else "、".join(item.value)
        lines.append(
            f"  [{item.field}] {value}  ← {item.source} / {item.confidence}"
            + (f" · {item.note}" if item.note else "")
        )
    if result.fallback_reason:
        lines.append(f"  （{result.fallback_reason}）")
    return "\n".join(lines)


def answer_notes(record: DashboardRecord) -> list[str]:
    """给问答层的一行提示；未确认字段存在时返回非空列表。"""
    pending = [f for f in (PURPOSE_FIELD, ALIASES_FIELD) if f in record.review_needed]
    if not pending:
        return []
    labels = {PURPOSE_FIELD: "用途归纳", ALIASES_FIELD: "别名"}
    shown = "、".join(labels.get(f, f) for f in pending)
    return [f"⚠️ {shown}为 AI 推测，未经确认，不要当作事实引用"]


# ── 配置规则：幂等合并（不写用户本地配置） ──────────────────────


def build_rule() -> dict[str, Any]:
    """`dashboard_suggest` 路由规则定义（priority 14，避开既有 1-13）。"""
    return {
        "name": "dashboard_suggest",
        "enabled": True,
        "priority": 14,
        "match": {"task_type": "dashboard_suggest"},
        "route_to": "base_model",
        "fallback_to": "adv_model",
        "description": "看板用途/别名建议：短标签结构化输出，走基础模型",
    }


def merge_rule(rules: list[dict[str, Any]]) -> bool:
    """幂等增量：已存在同名或同 task_type 规则则不重复添加。"""
    for rule in rules:
        if rule.get("name") == "dashboard_suggest":
            return False
        if (rule.get("match") or {}).get("task_type") == "dashboard_suggest":
            return False
    rules.append(build_rule())
    return True
