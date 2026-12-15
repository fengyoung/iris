"""台账索引页（`_DASHBOARD_INDEX.md`）的渲染与写回。

设计约束（docs §8.5）：

- 只做导航：不含指标口径与数值，避免成为敏感数据的集中副本
- 双链接：``[[台账]]`` 供 Obsidian 内跳转，外链供浏览器打开看板
- 缺失即写：永远排在最前，且必须能被 ``is_generated_source_file`` 排除出检索
- 内容不变不写：避免 iCloud 反复同步与 mtime 抖动
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from iris.dashboards.models import (
    OVERVIEW_FILENAME,
    STATUS_ACTIVE,
    STATUS_DEAD,
    STATUS_DRAFT,
    STATUS_STALE,
    DashboardRecord,
    analysis_type_label,
    section_filled,
)

def _cell(text: str) -> str:
    """表格单元格转义：竖线会破坏 Markdown 表格，换行会破坏行结构。"""
    value = " ".join(str(text or "").split())
    return value.replace("|", "\\|")


def _status_label_map() -> dict[str, str]:
    return _STATUS_LABEL


_STATUS_LABEL = {
    STATUS_DRAFT: "draft（待补全）",
    STATUS_ACTIVE: "active（可用）",
    STATUS_STALE: "stale（看板已失效）",
    STATUS_DEAD: "dead（已停用）",
}


def _count_by_status(records: list[DashboardRecord]) -> str:
    parts = []
    for status in (STATUS_ACTIVE, STATUS_DRAFT, STATUS_STALE):
        count = sum(1 for r in records if r.status == status)
        if count:
            parts.append(f"{status} {count}")
    return " / ".join(parts) or "空"


def _pending_rows(records: list[DashboardRecord], stems: dict[str, str]) -> list[str]:
    rows: list[str] = []
    for record in records:
        gaps: list[str] = []
        if not record.metrics:
            gaps.append("指标")
        for title in ("这个看板能回答什么", "指标口径", "怎么看", "常见误读"):
            if not section_filled(record.sections.get(title)):
                gaps.append(f"{title}（未填/占位符）")
        if record.status == STATUS_STALE:
            gaps.append("看板已失效，待确认")
        if not record.aliases:
            gaps.append("别名")
        if record.review_needed:
            gaps.append("待确认:" + "/".join(record.review_needed))
        if gaps:
            stem = stems.get(record.id, "")
            link = f"[[{_cell(stem)}\\|{_cell(record.name)}]]" if stem else _cell(record.name)
            rows.append(f"| {link} | {'、'.join(_cell(g) for g in gaps)} | `dashboard-fill` |")
    return rows


def _domain_table(records: list[DashboardRecord], stems: dict[str, str]) -> list[str]:
    lines = [
        "| 台账 | 看板类型 | 状态 | 完整度 | 指标 | 数据时间 | 平台 | 看板 |",
        "|---|---|---|---:|---:|---|---|---|",
    ]
    for record in records:
        stem = stems.get(record.id, "")
        link = f"[[{_cell(stem)}\\|{_cell(record.name)}]]" if stem else _cell(record.name)
        lines.append(
            f"| {link} | {_cell(analysis_type_label(record.analysis_type))} | "
            f"{_cell(record.status)} | {record.completeness()} | "
            f"{len(record.metrics)} | {_cell(record.data_as_of) or '—'} | "
            f"{_cell(record.platform)} | [打开]({record.url}) |"
        )
    return lines


def render_overview(
    records: list[DashboardRecord],
    stems: dict[str, str],
    *,
    now: str | None = None,
) -> str:
    """渲染索引页正文（纯函数，便于测试）。"""
    generated_at = now or datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    alive = [r for r in records if r.status != STATUS_DEAD]
    dead = [r for r in records if r.status == STATUS_DEAD]
    lines = [
        "# 看板台账索引",
        "",
        f"> 自动生成于 {generated_at} · 共 {len(alive)} 条（{_count_by_status(alive)}）"
        + (f" · 已停用 {len(dead)} 条" if dead else ""),
        "> 本页仅作导航，**不含口径与数值**，且已排除检索。",
        "> 由 `iris dashboard-overview` 生成，写操作后自动重建，请勿手工编辑。",
        "",
        "## 待处理",
        "",
    ]
    pending = _pending_rows(alive, stems)
    if pending:
        lines += ["| 台账 | 缺什么 | 建议命令 |", "|---|---|---|", *pending]
    else:
        lines.append("无（所有台账均 active 且无待确认字段）")
    lines += ["", "## 按业务域", ""]

    groups: dict[str, list[DashboardRecord]] = {}
    for record in alive:
        groups.setdefault(record.business_domain or "未分类", []).append(record)
    for domain in sorted(groups):
        lines += [f"### {_cell(domain)}", "", *_domain_table(groups[domain], stems), ""]

    if dead:
        lines += [
            "## 已停用",
            "",
            *[
                f"- {_cell(record.name)}（{_cell(record.platform)}）"
                for record in dead
            ],
            "",
        ]

    lines += [
        "## 字段说明",
        "",
        "- **状态**：" + " · ".join(f"`{k}` {v.split('（')[1][:-1]}" for k, v in _STATUS_LABEL.items()),
        "- **完整度**：必填 30 + 指标口径 25 + 五节 25 + 别名与误读 20",
        "- **数据时间**：上次取到数据的时间，**不是**台账维护频率",
        "",
        "## 常用命令",
        "",
        "```bash",
        "python3 scripts/run_cli.py dashboard-add --url <链接>     # 登记",
        "python3 scripts/run_cli.py dashboard-fill --dash-id <id>  # 补口径与别名",
        "python3 scripts/run_cli.py dashboard-check --deep        # 体检",
        "python3 scripts/run_cli.py dashboard-archive --dash-id <id>  # 停用",
        "```",
        "",
    ]
    return "\n".join(lines)


def write_overview(registry: object, bundle: Any = None) -> Path | None:
    """写回索引页；内容未变则跳过。返回写入路径或 None。"""
    load = getattr(registry, "load", None)
    root = getattr(registry, "root", None)
    stems_fn = getattr(registry, "_file_stems", None)
    if load is None or root is None:
        return None
    from iris.dashboards.registry import registry_lock

    target = Path(root) / OVERVIEW_FILENAME
    # 防逃逸：索引文件不得是符号链接，也不得落在台账根之外
    if target.is_symlink():
        raise OSError(f"拒绝写入符号链接: {target}")
    if target.parent.resolve() != Path(root).resolve():
        raise OSError(f"拒绝写入台账根之外的索引: {target}")
    with registry_lock():
        # 读也放在锁内：否则并发写入会让索引落后一次更新
        records = load()
        from iris.dashboards.registry import DashboardRegistryError, Registry
        if isinstance(registry, Registry) and (
            registry.unreadable_entries() or registry.symlinked_entries() or registry.duplicate_ids()
        ):
            raise DashboardRegistryError("扫描不完整或存在重复 id；保留已有索引，请先运行 dashboard-check")
        stems = stems_fn() if callable(stems_fn) else {}
        content = render_overview(records, stems)
        if target.exists():
            try:
                old = target.read_text(encoding="utf-8")
                if _digest(_stable(old)) == _digest(_stable(content)):
                    return None
            except OSError:
                pass
        if bundle is not None:
            from iris.core.write_guard import safe_write_text

            safe_write_text(target, content, bundle)
        else:
            from iris.utils.shared import atomic_write_text

            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target, content)
    return target


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


_STAMP_LINE = re.compile(r"^>[^\n]*自动生成于[^\n]*$", re.MULTILINE)


def _stable(text: str) -> str:
    """抹掉生成时间行，用于幂等比较。

    时间戳每次都不同，直接比全文会导致「内容没变也重写」，
    在 iCloud 上会反复触发同步。
    """
    return _STAMP_LINE.sub("> 自动生成于 <stamp>", text)
