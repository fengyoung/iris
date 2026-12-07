"""导出外发防线（来源感知）。

拦截优先级：

1. **来源**：内容引用了 ``SOURCE/10-看板台账/`` 下的文档（最权威，与内容措辞无关）
2. **台账专属标记**：frontmatter 类型、索引页标题、台账目录路径、看板平台深链
3. **提示（不拦截）**：普通金额、一般内网链接

设计要点：**不凭普通金额封杀报告**。业务报告里出现「1,200 万元」是常态，
按金额拦截会把绝大多数正常导出挡掉；金额只作为提示返回。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from iris.core.exceptions import IrisRuntimeError
from iris.ingest.scope import LEDGER_DIR, is_ledger_path

#: 台账专属标记（命中即拦截）
_LEDGER_MARKERS: tuple[str, ...] = (
    "type: 看板台账",
    "# 看板台账索引",
    f"SOURCE/{LEDGER_DIR}",
    f"{LEDGER_DIR}/",
)

#: 看板深链的**通用路径签名**（不绑定任何真实域名/租户）：
#:   /app/app_<token>            妙搭类应用
#:   /drive/shares/<token>       分享页类看板
#: 宿主可由调用方通过 ``hosts`` 传入（已配置宿主），未传时按路径形状判定（fail closed）。
_DASHBOARD_PATH_RE = re.compile(
    r"https?://[^\s)\]]*/(?:app/app_?[A-Za-z0-9]+|drive/shares/[A-Za-z0-9][A-Za-z0-9-]*)"
)

#: 仅提示：普通金额（不再凭域名判定「内网」）
_AMOUNT_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?\s*(?:万元|千元)")


class DashboardExportBlocked(IrisRuntimeError):
    """导出内容命中看板台账来源或专属标记。"""


@dataclass(frozen=True)
class ExportRisk:
    reason: str
    blocking: bool


def _source_risks(sources: Iterable[str]) -> list[ExportRisk]:
    """来源命中台账时拦截。**不回显任何路径/文件名**，只报数量。"""
    count = 0
    for item in sources or ():
        if is_ledger_path(str(item)):
            count += 1
    if not count:
        return []
    return [ExportRisk(f"内容来源包含看板台账（{count} 处）", True)]


def _marker_risks(text: str, hosts: Iterable[str] = ()) -> list[ExportRisk]:
    body = text or ""
    risks: list[ExportRisk] = []
    hit = [marker for marker in _LEDGER_MARKERS if marker in body]
    if hit:
        risks.append(ExportRisk(f"含台账专属标记（{', '.join(hit)}）", True))
    if _DASHBOARD_PATH_RE.search(body) and _host_allowed(body, hosts):
        risks.append(ExportRisk("含看板深链（分享页/应用路径）", True))
    return risks


def _host_allowed(body: str, hosts: Iterable[str]) -> bool:
    """给了已配置宿主就按宿主过滤；未配置时按路径形状 fail closed。"""
    configured = [h.strip().casefold() for h in hosts or () if h and h.strip()]
    if not configured:
        return True
    lowered = body.casefold()
    return any(host in lowered for host in configured)


def _advisory_risks(text: str) -> list[ExportRisk]:
    body = text or ""
    risks: list[ExportRisk] = []
    amounts = _AMOUNT_RE.findall(body)
    if amounts:
        risks.append(ExportRisk(f"含金额数据（{len(amounts)} 处），请确认外发对象", False))
    return risks


def scan_export_risk(
    text: str, *, sources: Iterable[str] = (), hosts: Iterable[str] = ()
) -> list[ExportRisk]:
    """返回外发风险；``blocking=True`` 的条目才拦截。

    ``hosts`` 是**已配置宿主**（如台账记录里的域名）；不传则按通用路径签名判定。
    """
    return [
        *_source_risks(sources),
        *_marker_risks(text, hosts),
        *_advisory_risks(text),
    ]


def blocking_reasons(risks: Iterable[ExportRisk]) -> list[str]:
    return [risk.reason for risk in risks if risk.blocking]


def ensure_exportable(
    text: str,
    *,
    sources: Iterable[str] = (),
    hosts: Iterable[str] = (),
    force: bool = False,
) -> list[ExportRisk]:
    """命中阻断项且未强制放行时抛异常；返回全部风险（含提示项）。"""
    risks = scan_export_risk(text, sources=sources, hosts=hosts)
    blocked = blocking_reasons(risks)
    if blocked and not force:
        raise DashboardExportBlocked(
            "导出被拦截：" + "；".join(blocked)
            + "。确认无外发风险后可加 --force-export"
        )
    return risks
