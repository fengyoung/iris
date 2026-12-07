"""衍生链路闸门：问答命中看板台账私有数据时，禁止继续生成报告/导图等衍生制品。

背景（P0）：``build_report`` / ``build_mindmap`` 会先用 ``QAService.ask`` 取答案，
再把答案拼进给大模型的 prompt、并把结果写日志。若该问答走了看板模式
（``mode="dashboard"``），答案里含台账口径、内部链接与实时数值——即使 chunk 已隔离，
仍会经由「先问再衍进」的路径外发。因此必须在**模型调用与日志之前**拦截。

普通 ``iris ask`` 不受影响：用户直接提问仍然返回看板模式答案。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from iris.core.exceptions import IrisRuntimeError

#: 拒绝文案：不含查询、答案、路径或任何台账内容
REFUSAL_MARKDOWN = (
    "该问题命中了看板台账私有数据（内部链接 / 口径 / 实时数值），"
    "不能用于生成衍生报告或导图。\n\n"
    "如需分析，请直接提问具体指标（会走看板台账的本地应答），"
    "或先把看板数据导出为人工确认过的材料。"
)

#: 日志事件只记固定字段，绝不带 query / answer / blocks
_REFUSAL_EVENT = "dashboard_derivation_refused"


_DERIVING: ContextVar[bool] = ContextVar("iris_dashboard_deriving", default=False)


@contextmanager
def deriving() -> Iterator[None]:
    """声明「当前处于衍生生成链路」：期间禁止取用看板台账私有答案。

    用 contextvar 而非参数，外部 ``QAService.ask`` 签名保持不变。
    """
    token = _DERIVING.set(True)
    try:
        yield
    finally:
        _DERIVING.reset(token)


def is_deriving() -> bool:
    return bool(_DERIVING.get())


class DashboardDerivationRefused(IrisRuntimeError):
    """衍生链路拒绝基于看板台账私有答案继续。"""


def is_dashboard_response(response: Any) -> bool:
    """问答结果是否来自看板台账私有数据。"""
    if response is None:
        return False
    mode = getattr(response, "mode", "")
    if isinstance(mode, str) and mode.strip().lower() == "dashboard":
        return True
    structured = getattr(response, "structured", None)
    if isinstance(structured, dict) and "dashboard" in structured:
        return True
    # 兜底：结构化载荷里出现台账模式标记
    if isinstance(structured, dict):
        marker = structured.get("mode")
        if isinstance(marker, str) and marker.strip().lower() == "dashboard":
            return True
    return False


def log_refusal(logger: Any, surface: str) -> None:
    """记录拒绝事件——只写来源与固定原因，不写任何内容。"""
    try:
        logger.log(_REFUSAL_EVENT, {"surface": surface, "reason": "dashboard_private"})
    except Exception:  # noqa: BLE001 - 日志失败不能反过来阻断拒绝
        pass


def ensure_derivable(response: Any, *, surface: str, logger: Any = None) -> None:
    """命中看板模式时抛 :class:`DashboardDerivationRefused`（含日志）。"""
    if not is_dashboard_response(response):
        return
    if logger is not None:
        log_refusal(logger, surface)
    raise DashboardDerivationRefused(
        "看板台账私有答案不可用于衍生生成（内部链接 / 口径 / 数值）"
    )
