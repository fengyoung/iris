"""SOURCE 知识范围判定：哪些路径允许进入通用知识索引 / Wiki / 报告 / 同步 / 导出。

核心边界（2026-12 决策）：``SOURCE/10-看板台账/`` 只由本地 registry 检索，
**不进入通用切块索引、不做远程 embedding、不参与 Wiki 生成、不参与同步与导出**。

默认 fail closed：任何路径只要不能确定「不是台账」，就按台账处理（排除）。
所有判定都先做规范化（反斜杠、``./`` 前缀、NFC），避免用别的写法绕过。
"""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any, Iterable, Iterator

#: 看板台账目录名（SOURCE 下的一级目录）
LEDGER_DIR = "10-看板台账"

#: Iris 自动生成的制品（相对 SOURCE 根目录，POSIX 风格）
GENERATED_RELPATHS: frozenset[str] = frozenset(
    {
        "_INDEX.md",
        f"{LEDGER_DIR}/_DASHBOARD_INDEX.md",
    }
)

_CHUNK_SEP = "::"
#: 零宽与格式控制字符（可用于伪装路径，比对前必须剥掉）
_INVISIBLE = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD] + list(range(0x00, 0x20)), None
)


def normalize(relative_path: Any) -> str:
    """把各种写法规整成 POSIX 路径；无法判定时返回空串。

    处理：反斜杠、``./`` 前缀、重复分隔符、NFKC（兼容全角）、
    零宽/控制字符、Unicode 规范化。**不剥离前导 ``/``**，绝对路径需单独识别。
    """
    if not isinstance(relative_path, str):
        return ""
    text = relative_path.translate(_INVISIBLE)
    text = text.replace("\\", "/")
    text = unicodedata.normalize("NFKC", text)
    text = unicodedata.normalize("NFC", text)
    while "/./" in text or text.startswith("./"):
        text = text.replace("/./", "/")
        if text.startswith("./"):
            text = text[2:]
    while "//" in text:
        text = text.replace("//", "/")
    return text.strip()


def _norm_literal(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


_LEDGER_KEY = _norm_literal(LEDGER_DIR)
_GENERATED_KEYS = frozenset(_norm_literal(item) for item in GENERATED_RELPATHS)


def _segments(norm: str) -> list[str]:
    return [part for part in norm.split("/") if part]


def is_ledger_path(relative_path: Any) -> bool:
    """路径是否位于台账目录内（含子目录与索引页）。

    任意层级出现台账目录名即判定为台账 —— absolute 路径、``./``、``..`` 迂回、
    嵌套目录都能覆盖（fail closed：宁可多排除）。空路径同样 fail closed。
    """
    norm = normalize(relative_path)
    if not norm:
        return True
    return any(_norm_literal(part) == _LEDGER_KEY for part in _segments(norm))


def is_generated_relpath(relative_path: Any) -> bool:
    norm = normalize(relative_path)
    return bool(norm) and _norm_literal(norm) in _GENERATED_KEYS


def is_knowledge_path(relative_path: Any) -> bool:
    """该路径是否允许进入通用知识面（索引 / Wiki / 报告 / 同步）。"""
    norm = normalize(relative_path)
    if not norm:
        return False
    return not is_ledger_path(norm) and not is_generated_relpath(norm)


def is_ledger_location(path: Any, roots: Iterable[Any] = ()) -> bool:
    """判断一个可能是绝对路径的路径是否落在台账目录内（含符号链接解析）。

    ``roots`` 是 SOURCE 根目录候选；相对路径会依次拼到每个 root 上再解析。
    符号链接指向台账时，``resolve()`` 之后即可识破别名。
    """
    raw = normalize(str(path) if isinstance(path, Path) else path)
    if not raw:
        return True
    if is_ledger_path(raw):
        return True
    candidates: list[Path] = []
    candidate_path = Path(raw)
    if candidate_path.is_absolute():
        candidates.append(candidate_path)
    else:
        for root in roots or ():
            if str(root).strip():
                candidates.append(Path(str(root)) / candidate_path)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        if is_ledger_path(str(resolved)):
            return True
    return False


def chunk_relative_path(chunk_id: Any) -> str:
    """从 ``<relative_path>::<n>`` 形式的 chunk_id 取回文档相对路径。"""
    if not isinstance(chunk_id, str):
        return ""
    return normalize(chunk_id.split(_CHUNK_SEP, 1)[0])


def is_knowledge_chunk_id(chunk_id: Any) -> bool:
    return is_knowledge_path(chunk_relative_path(chunk_id))


def filter_chunk_items(items: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """过滤已落盘 chunk 条目（存量索引里可能残留台账 chunk）。

    判定口径：**只要记录带 ``relative_path`` 字段就必须过 scope**（空串也 fail closed）；
    完全没有该字段的记录不属于台账泄漏面（无法被引用到台账路径），原样放行，
    以免把历史上结构不完整的 chunk 摘要整体吞掉。
    """
    for item in items:
        if not isinstance(item, dict):
            continue
        if "relative_path" not in item:
            yield item
            continue
        if is_knowledge_path(item.get("relative_path")):
            yield item


def filter_relative_paths(values: Iterable[Any]) -> list[str]:
    return [normalize(item) for item in values if is_knowledge_path(item)]
