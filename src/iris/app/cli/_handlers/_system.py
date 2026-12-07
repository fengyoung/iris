"""系统管理 + 记忆系统 + 工作上下文 + 密钥 + 用量统计 命令处理器。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

from iris.memory import (
    CorrectionMemoryStore,
    LongTermMemoryManager,
    MemoryLifecycle,
    SessionPatternMiner,
    UserProfileMemoryStore,
    WorkingContextStore,
)

from iris.app.cli.helpers import (
    _build_diagnose_payload, _build_status_payload,
    _build_agent_spec_payload,
    _emit_output,
)


# ── 日常启动 ────────────────────────────────────────────


def handle_daily_start(args, bundle, logger) -> int:
    from iris.memory import MemoryLifecycle
    from iris.app.cli.helpers import _run_sync_memory
    from iris.taskpanel.reporter import TaskReporter

    with TaskReporter("daily-start", command="daily-start") as _tr:
        # 1. 记忆同步
        _tr.report_phase("memory_sync", "第1/9阶段：记忆同步", progress=1 / 9)
        sync_result = _run_sync_memory(bundle)
        if sync_result.get("synced"):
            logger.log("sync_memory", {"corrections_added": sync_result.get("corrections_added", 0)})

        # 2. 记忆自治维护（Phase 3：自动老化归档）
        _tr.report_phase("memory_maintenance", "第2/9阶段：记忆自治维护", progress=2 / 9)
        lifecycle = MemoryLifecycle(bundle)
        maintenance_report = lifecycle.maintenance()
        age_result = lifecycle.age()  # Phase 3：默认自动老化，无需 --auto-age
        maintenance_report["age_result"] = age_result

        # 3. 会话模式挖掘（Phase 2：daily-start 兜底，Q&A 懒触发没跑到时补上）
        _tr.report_phase("session_mine", "第3/9阶段：会话模式挖掘", progress=3 / 9)
        try:
            session_mine_result = SessionPatternMiner(bundle).mine_and_promote()
        except Exception:
            session_mine_result = {"mined": False, "reason": "会话挖掘异常"}

        # 4. 扫描 + 切块 + 向量索引
        _tr.report_phase("scan_chunk", "第4/9阶段：扫描+切块+向量索引", progress=4 / 9)
        scan_info, chunk_summaries, vector_index_result, scan_summaries = _daily_scan_and_chunk(bundle)
        source_index_result = _build_source_index(bundle, scan_summaries)

        # 5. Wiki 自动发现 + 索引维护 + 增量更新
        _tr.report_phase("wiki_maintenance", "第5/9阶段：Wiki 维护", progress=5 / 9)
        wiki_update_result, person_enrich_result, graph_result = _daily_wiki_maintenance(
            bundle, chunk_summaries,
        )

        # 6. LLM 用量概要（今日/本周/本月 + 预算预警）
        _tr.report_phase("usage_summary", "第6/9阶段：LLM 用量概要", progress=6 / 9)
        usage_summary = _compute_daily_usage_summary(bundle)

        # 7. ASR 审计（纯本地，零 LLM 成本；无产物时静默跳过）
        _tr.report_phase("asr_audit", "第7/9阶段：ASR 审计", progress=7 / 9)
        asr_audit_result = _daily_asr_audit(bundle)

        # 8. ASR 资源更新（Wiki 有变化才重建 + 部署 + 重启 VocoType）
        _tr.report_phase("asr_refresh", "第8/9阶段：ASR 资源更新", progress=8 / 9)
        asr_refresh_result = _daily_asr_refresh(bundle, logger)

        # 9. 主动提醒（栏目断供/周报缺失/项目停滞，零 LLM 成本）
        _tr.report_phase("reminders", "第9/9阶段：主动提醒", progress=9 / 9)
        reminders_result = _daily_reminders(bundle)

        # 证据先积累，再生成信号；辅助失败不阻断原有维护。
        _tr.report_phase("intelligence", "OKR 证据积累与主动信号", progress=1.0)
        maintenance = _daily_maintenance_digest(
            scan_info, chunk_summaries, vector_index_result,
            wiki_update_result, graph_result, usage_summary, asr_refresh_result,
        )
        intelligence_result = _daily_intelligence(
            bundle, reminders=reminders_result, maintenance=maintenance,
            dry_run=bool(getattr(args, "dry_run", False)),
            notify=not bool(getattr(args, "no_notify", False)),
            force_notify=bool(getattr(args, "force_notify", False)),
        )

        payload = {"memory_sync": {"scanned": sync_result.get("scanned", 0), "skipped": sync_result.get("skipped", 0),
                                    "corrections_added": sync_result.get("corrections_added", 0),
                                    "cc_files_created": sync_result.get("cc_files_created", 0),
                                    "cc_skipped_covered": sync_result.get("cc_files_skipped_covered", 0)},
                   "memory_maintenance": maintenance_report,
                   "session_mine": session_mine_result,
                   "scan": scan_info,
                   "chunks": [{"source_name": cs.source_name, "chunk_count": cs.chunk_count,
                                "reused_documents": cs.build_stats.get("reused_documents", 0),
                                "rebuilt_documents": cs.build_stats.get("rebuilt_documents", 0),
                                "cleaned_documents": cs.build_stats.get("cleaned_documents", 0)}
                               for cs in chunk_summaries],
                   "vector_index": vector_index_result,
                   "source_index": source_index_result,
                   "wiki_discover": _auto_discover_wiki_for_daily(bundle, chunk_summaries),
                   "wiki_update": wiki_update_result,
                   "person_enrich": person_enrich_result,
                   "graph": graph_result,
                   "usage_summary": usage_summary,
                   "asr_audit": asr_audit_result,
                   "asr_refresh": asr_refresh_result,
                   "reminders": reminders_result,
                   "intelligence": intelligence_result}
        _emit_output(args.command, payload, pretty=args.pretty)
    return 0


def _compute_daily_usage_summary(bundle) -> dict:
    """LLM 用量概要：今日/本周/本月调用与 token 汇总 + 预算预警（静默失败）。

    仅从本地 usage DB 读取，不产生任何 LLM 调用。DB 为空时返回 {"status": "empty"}。
    """
    try:
        from datetime import datetime, timezone
        from iris.llm.usage_tracker import UsageTracker, load_pricing

        tracker = UsageTracker(bundle.root / "data")
        if tracker.total_records() == 0:
            return {"status": "empty"}

        now = datetime.now(tz=timezone.utc)
        today_key = now.strftime("%Y-%m-%d")
        week_key = now.strftime("%Y-W%W")
        month_key = now.strftime("%Y-%m")

        def _pick(rows, key):
            for r in rows:
                if r["period"] == key:
                    return {"calls": r["calls"], "total_tokens": r["total_tokens"]}
            return {"calls": 0, "total_tokens": 0}

        today = _pick(tracker.stats(by="day"), today_key)
        this_week = _pick(tracker.stats(by="week"), week_key)
        this_month = _pick(tracker.stats(by="month"), month_key)

        summary = {"status": "ok", "today": today, "this_week": this_week, "this_month": this_month}

        # 预算预警：本月 token 超过 config/llm_pricing.json 中的 _budget.monthly_token_limit
        pricing = load_pricing(bundle.root / "config")
        limit = (pricing.get("_budget") or {}).get("monthly_token_limit")
        if isinstance(limit, (int, float)) and limit > 0 and this_month["total_tokens"] > limit:
            summary["budget_warning"] = (
                f"本月已用 {this_month['total_tokens']:,} token，超过预算上限 {int(limit):,}"
            )
        return summary
    except Exception as exc:  # noqa: BLE001 - 概要失败不应阻断 daily-start
        return {"status": "error", "reason": str(exc)}


def _daily_scan_and_chunk(bundle) -> tuple:
    """日常扫描、切块、向量索引更新。"""
    from iris.ingest import MarkdownScanner, MarkdownChunker
    scanner = MarkdownScanner(bundle)
    chunker = MarkdownChunker(bundle)
    scan_summaries = scanner.scan_all_enabled_sources()
    chunk_summaries = []
    scan_info = []
    for scan_summary in scan_summaries:
        scanner.write_summary(scan_summary)
        cs = chunker.build_source_chunks(scan_summary.source_name)
        chunker.write_summary(cs)
        chunk_summaries.append(cs)
        scan_info.append({"source_name": scan_summary.source_name,
                          "document_count": scan_summary.document_count})
    vector_index_result = _daily_vector_index(bundle)
    return scan_info, chunk_summaries, vector_index_result, scan_summaries


def _daily_vector_index(bundle) -> dict:
    """向量索引增量更新（静默失败）。"""
    try:
        from iris.retrieval.embedder import build_embedder_from_config
        emb_cfg = bundle.llm.get("embedding", {})
        if not emb_cfg.get("enabled", False):
            return {"status": "skipped", "reason": "embedding_disabled"}
        embedder = build_embedder_from_config(bundle.llm, data_dir=bundle.root / "data")
        if not embedder:
            return {"status": "skipped", "reason": "embedder_not_configured"}
        from iris.retrieval.vector_index import VectorIndex, VectorIndexModelMismatchError, build_vector_index
        ds_name = (bundle.data_source or {}).get("default_source", "main_source")
        summary_path = bundle.root / "data" / "metadata" / f"{ds_name}_chunk_summary.json"
        if not summary_path.exists():
            return {"status": "skipped", "reason": "no_chunk_summary"}
        vi_payload = json.loads(summary_path.read_text(encoding="utf-8"))
        from iris.ingest.chunker import ChunkRecord
        vi_chunks = [ChunkRecord(**item) for item in vi_payload["chunks"]]
        index_path = bundle.root / "data" / "metadata" / f"{ds_name}_vector_index"
        existing = VectorIndex(index_path)
        existing.load()
        try:
            idx = build_vector_index(ds_name, vi_chunks, embedder, index_path, existing_index=existing)
        except VectorIndexModelMismatchError as exc:
            return {"status": "model_mismatch", "reason": str(exc)}
        return {"status": "ok", "indexed": idx.size()}
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}


def _build_source_index(bundle, scan_summaries) -> dict:
    """生成/更新 SOURCE/_INDEX.md — 按一级子目录分组列出文档数量统计与来源规则。

    无 SOURCE 路径或扫描结果为空时静默跳过，不影响 daily-start 主流程。
    """
    try:
        from iris.utils.paths import resolve_source_root
        from iris.core.write_guard import safe_write_text
        from iris.ingest.scanner import SOURCE_INDEX_FILENAME
        from datetime import datetime, timezone

        source_root = resolve_source_root(bundle)
        if not source_root or not source_root.is_dir():
            return {"status": "skipped", "reason": "SOURCE 目录未配置或不存在"}

        # 收集所有文档 —— 合并所有数据源的扫描结果
        all_docs = []
        for ss in scan_summaries:
            all_docs.extend(ss.documents)

        if not all_docs:
            return {"status": "skipped", "reason": "无文档记录"}

        # 按一级子目录分组
        groups: dict[str, list] = {}
        for doc in all_docs:
            try:
                rel = Path(doc.path).relative_to(source_root)
            except ValueError:
                rel = Path(doc.relative_path or Path(doc.path).name)
            parts = rel.parts
            group_key = parts[0] if len(parts) > 1 else "（根目录）"
            groups.setdefault(group_key, []).append((rel, doc))

        now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        total = len(all_docs)
        lines = [
            "# SOURCE 文档索引",
            "",
            f"> 自动生成于 {now}，共 {total} 篇文档。",
            "",
            "## 归档路由规则",
            "",
            "| 目录 | 来源说明 |",
            "|------|------|",
            "| 01-目标管理 | 年度 OP 规划、Q3 OKR、双周检查记录 |",
            "| 02-部门管理 | 组织架构、岗位与能力标准、人员盘点、调薪方案等（目录内**含**敏感文档，逐篇判定，非整目录排除） |",
            "| 03-方案报告 | 技术方案、阶段简报、汇报材料、研究报告 |",
            "| 04-讨论思考 | 1对1 / 双人讨论、内部研讨纪要、方向思考（首要信号） |",
            "| 05-会议纪要 | 多人（≥3 人）正式会议纪要 |",
            "| 06-我的周报 | 本人周报 |",
            "| 07-成员周报 | 团队成员周报 |",
            "| 08-参考资料 | 外部会议 / 大会内容、调研报告、技术文章 |",
            "| 09-工作简报 | 项目 / 部门工作简报 |",
            "| 10-看板台账 | 看板 / 报表链接台账（含内部链接与口径，**不同步飞书、不入 git**） |",
            "",
            "## 文档数量统计",
            "",
            "| 目录 | 文档数 |",
            "|------|-------:|",
        ]

        for group in sorted(groups):
            count = len(groups[group])
            lines.append(f"| {group} | {count} |")

        lines += [
            f"| **合计** | **{total}** |",
            "",
        ]

        index_path = source_root / SOURCE_INDEX_FILENAME
        safe_write_text(index_path, "\n".join(lines), bundle, allow_existing_outside=True)
        return {"status": "ok", "total": total, "groups": len(groups), "path": str(index_path)}
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}


def _auto_discover_wiki_for_daily(bundle, chunk_summaries) -> dict:
    """Wiki 自动发现（封装 helpers 调用）。

    变更计数合并「重建」与「删除」两类：只删不增的一轮（例如清理废弃或已合并的
    文档）同样要让发现链路重跑，否则被删文档相关的候选与页面无人复核。
    """
    from iris.app.cli.helpers import _auto_discover_wiki
    total_rebuilt = sum(cs.build_stats.get("rebuilt_documents", 0) for cs in chunk_summaries)
    total_removed = sum(cs.build_stats.get("cleaned_documents", 0) for cs in chunk_summaries)
    return _auto_discover_wiki(bundle, changed_count=total_rebuilt + total_removed)


def _daily_wiki_maintenance(bundle, chunk_summaries) -> tuple:
    """Wiki 增量更新 + 人物信息丰富。"""
    from iris.wiki import WikiNavigationBuilder, append_changelog

    wiki_update_result = {"status": "skipped", "reason": "无 chunk 数据"}
    person_enrich_result: dict[str, Any] = {"status": "skipped", "reason": "无 wiki_root 配置"}
    graph_result = {"status": "skipped", "reason": "无 wiki_root 配置"}

    if not bundle.wiki:
        return wiki_update_result, person_enrich_result, graph_result

    from iris.wiki.generator import WikiGenerator
    wiki_update_result = WikiGenerator(bundle).update_all_pages(top_k=4)

    # 飞书通讯录人物信息丰富（静默失败，不影响主流程）
    try:
        from iris.wiki.person_enricher import PersonEnricher
        enrich_result = PersonEnricher(bundle).enrich(dry_run=False)
        person_enrich_result = {
            "status": "ok",
            "updated": enrich_result.updated,
            "not_found": enrich_result.not_found,
            "ambiguous": enrich_result.ambiguous,
            "no_change": enrich_result.no_change,
        }
    except Exception as exc:
        person_enrich_result = {"status": "error", "reason": str(exc)}

    # 知识图谱增量刷新（静默失败，仅刷新节点和 wikilink 边，不调用 LLM）
    try:
        from iris.wiki.graph import WikiGraph
        from iris.wiki.context_loader import WikiContextLoader
        from iris.wiki.backlink import BacklinkBuilder
        graph = WikiGraph(bundle)
        graph.load()
        wiki_root_path = graph._wiki_root
        if wiki_root_path.exists():
            loader = WikiContextLoader(wiki_root_path)
            pages = loader.load_pages()
            graph.build_nodes(_pages=pages)
            backlink_builder = BacklinkBuilder(wiki_root_path)
            backlink_index = backlink_builder.build_from_wiki_pages(pages)
            graph.build_edges_from_backlinks(backlink_index)
        graph.save()
        density = graph.density_report()
        graph_result = {"status": "ok", "nodes": density["nodes"], "edges": density["edges"]}
    except Exception as exc:
        logging.getLogger(__name__).warning("daily-start 知识图谱刷新失败: %s", exc, exc_info=True)
        graph_result = {"status": "error", "reason": str(exc)}

    builder = WikiNavigationBuilder(bundle)
    builder.build(write=True)
    append_changelog(Path(bundle.wiki["wiki_root"]), "daily-start 自动维护")

    return wiki_update_result, person_enrich_result, graph_result


def _daily_asr_audit(bundle) -> dict:
    """ASR 热词覆盖审计 — 纯本地计算，零 LLM 成本。

    实现复用 ``asr-audit`` 命令的同一函数（``iris.wiki.asr.audit``）：此前这里
    另有一份实现，读的是 CWD 相对的 ``Path("output")`` 且字段不同，与 CLI 那份
    各漂各的；无产物时返回 skipped，不影响 daily-start 主流程。
    """
    try:
        from iris.wiki.asr.audit import run_asr_audit

        return run_asr_audit(bundle).payload
    except Exception as exc:
        # 不吞异常信息：原先只回「ASR 审计异常」六个字，等于把诊断线索丢掉。
        return {"status": "error", "reason": f"ASR 审计异常：{exc}"}


def _daily_asr_refresh(bundle, logger) -> dict:
    """ASR 资源更新：Wiki 有变化时重建三件套 → 部署 → 重启 VocoType。

    会花 LLM 调用（约 14 次），故按 Wiki 页面指纹增量触发；失败隔离在本阶段内，
    不影响 daily-start 其余维护结果。
    """
    try:
        from iris.app.cli._handlers._wiki import refresh_asr_resources

        return refresh_asr_resources(bundle, logger)
    except Exception as exc:
        return {"status": "error", "reason": f"ASR 资源更新失败：{exc}"}


# ── 系统 ──────────────────────────────────────────────────


def handle_diagnose(args, bundle, logger) -> int:
    _emit_output(args.command, _build_diagnose_payload(bundle, logger), pretty=args.pretty)
    return 0


def handle_status(args, bundle, logger) -> int:
    _emit_output(args.command, _build_status_payload(bundle, logger), pretty=args.pretty)
    return 0


def handle_agent_spec(args, bundle, logger) -> int:
    from iris.core.agent_adapter import IRIS_CAPABILITIES
    _emit_output(args.command, _build_agent_spec_payload(IRIS_CAPABILITIES), pretty=args.pretty)
    return 0


# ── 记忆系统 ────────────────────────────────────────────────


def handle_memory_status(args, bundle, logger) -> int:
    profile_store = UserProfileMemoryStore(bundle)
    correction_store = CorrectionMemoryStore(bundle)
    profile = profile_store.load()
    corrections = correction_store.load()
    payload = {"profile_updated_at": profile.get("updated_at"),
               "likes_count": len(profile.get("user_preferences", {}).get("likes", [])),
               "dislikes_count": len(profile.get("user_preferences", {}).get("dislikes", [])),
               "style_preferences_count": len(profile.get("user_preferences", {}).get("style_preferences", [])),
               "notes_count": len(profile.get("user_preferences", {}).get("notes", [])),
               "correction_count": len(corrections.get("items", {})),
               "correction_updated_at": corrections.get("updated_at"),
               "sample_corrections": correction_store.select_for_prompt(limit=5)}
    _emit_output(args.command, payload, pretty=args.pretty)
    return 0


def handle_memory_list(args, bundle, logger) -> int:
    manager = LongTermMemoryManager(bundle)
    _emit_output(args.command, manager.list_memory(args.memory_type), pretty=args.pretty)
    return 0


def handle_memory_delete(args, bundle, logger) -> int:
    if not args.concept:
        raise ValueError("memory-delete 需要 --concept")
    manager = LongTermMemoryManager(bundle)
    _emit_output(args.command, manager.delete_correction(args.concept), pretty=args.pretty)
    return 0


def handle_memory_confirm(args, bundle, logger) -> int:
    """标记纠正记录为已人工确认，使其不再出现在冲突告警中。"""
    if not args.concept:
        raise ValueError("memory-confirm 需要 --concept")
    manager = LongTermMemoryManager(bundle)
    confirmed = not getattr(args, "unconfirm", False)
    result = manager.confirm_correction(args.concept, confirmed=confirmed)
    if not result.get("confirmed"):
        raise ValueError(f"未找到纠正记录: {args.concept}")
    _emit_output(args.command, result, pretty=args.pretty)
    return 0


def handle_memory_pin(args, bundle, logger) -> int:
    """人工置顶或取消置顶一条纠正规则。"""
    if not args.concept.strip():
        raise ValueError("memory-pin 需要 --concept")
    result = LongTermMemoryManager(bundle).pin_correction(
        args.concept, pinned=not getattr(args, "unpin", False))
    if not result["updated"]:
        raise ValueError(f"未找到纠正记录: {args.concept}")
    _emit_output(args.command, result, pretty=args.pretty)
    return 0


def handle_memory_maintenance(args, bundle, logger) -> int:
    lifecycle = MemoryLifecycle(bundle)
    age_days = getattr(args, "age_days", 90)
    report = lifecycle.maintenance(age_days=age_days)
    # Phase 3：默认自动老化，--no-age 可跳过
    no_age = getattr(args, "no_age", False)
    if not no_age:
        report["age_result"] = lifecycle.age(days=age_days)
    _emit_output("memory-maintenance", report, pretty=args.pretty)
    return 0


def handle_memory_export(args, bundle, logger) -> int:
    if not args.output_file:
        raise ValueError("memory-export 需要 --output-file")
    manager = LongTermMemoryManager(bundle)
    path = manager.export_to_file(Path(args.output_file))
    _emit_output(args.command, {"output_file": str(path)}, pretty=args.pretty)
    return 0


def handle_memory_import(args, bundle, logger) -> int:
    if not args.input_file:
        raise ValueError("memory-import 需要 --input-file")
    manager = LongTermMemoryManager(bundle)
    payload = manager.import_from_file(Path(args.input_file), replace=args.replace)
    _emit_output(args.command, payload, pretty=args.pretty)
    return 0


# ── 工作上下文 ─────────────────────────────────────────────


def handle_working_set(args, bundle, logger) -> int:
    store = WorkingContextStore(bundle)
    kwargs: Dict[str, Any] = {}
    if args.task:
        kwargs["current_task"] = args.task
    if args.pending:
        kwargs["pending_items"] = [item.strip() for item in args.pending.split("|") if item.strip()]
    if args.add_pending:
        kwargs["append_pending"] = [item.strip() for item in args.add_pending.split("|") if item.strip()]
    if args.change:
        kwargs["recent_changes"] = [item.strip() for item in args.change.split("|") if item.strip()]
    if args.add_change:
        kwargs["append_changes"] = [item.strip() for item in args.add_change.split("|") if item.strip()]
    if args.notes:
        kwargs["notes"] = args.notes
    _emit_output(args.command, store.update(**kwargs), pretty=args.pretty)
    return 0


def handle_working_show(args, bundle, logger) -> int:
    _emit_output(args.command, WorkingContextStore(bundle).load(), pretty=args.pretty)
    return 0


def handle_working_clear(args, bundle, logger) -> int:
    _emit_output(args.command, WorkingContextStore(bundle).clear(), pretty=args.pretty)
    return 0


# ── 密钥链管理 ─────────────────────────────────────────────


def handle_secrets_set(args, bundle, logger) -> int:
    key = args.key
    if not key:
        _emit_output("secrets-set", {"status": "失败", "error": "请通过 --key 指定密钥名称"}, pretty=args.pretty)
        return 1
    value = getattr(args, "value", None)
    if not value:
        try:
            import getpass
            value = getpass.getpass(f"请输入 {key} 的值: ")
        except (KeyboardInterrupt, EOFError):
            return 1
    if not value.strip():
        return 1
    from iris.config.secrets import set_secret, KeychainError
    try:
        set_secret(key, value.strip())
        _emit_output("secrets-set", {"key": key, "status": "已存储"}, pretty=args.pretty)
        return 0
    except KeychainError as exc:
        _emit_output("secrets-set", {"key": key, "status": "失败", "error": str(exc)}, pretty=args.pretty)
        return 1


def handle_secrets_list(args, bundle, logger) -> int:
    from iris.config.secrets import list_secrets
    names = list_secrets()
    _emit_output("secrets-list", {"keys": names, "count": len(names)}, pretty=args.pretty)
    return 0


def handle_secrets_delete(args, bundle, logger) -> int:
    key = args.key
    if not key:
        _emit_output("secrets-delete", {"status": "失败", "error": "请通过 --key 指定密钥名称"}, pretty=args.pretty)
        return 1
    from iris.config.secrets import delete_secret
    ok = delete_secret(key)
    _emit_output("secrets-delete", {"key": key, "deleted": ok}, pretty=args.pretty)
    return 0 if ok else 1


# ── 用量统计 ─────────────────────────────────────────────


def handle_usage_stats(args, bundle, logger) -> int:
    from iris.llm.usage_tracker import UsageTracker, load_pricing

    by = getattr(args, "by", "month") or "month"
    model_filter = getattr(args, "model", None) or None
    since = getattr(args, "since", None) or None
    show_cost = getattr(args, "cost", False)

    tracker = UsageTracker(bundle.root / "data")

    unpriced: list = []
    currency = "CNY"
    if show_cost:
        pricing = load_pricing(bundle.root / "config")
        cost_result = tracker.stats_with_cost(by=by, model=model_filter, since=since, pricing=pricing)
        rows = cost_result["rows"]
        unpriced = cost_result["unpriced_models"]
        currency = cost_result["currency"]
    else:
        rows = tracker.stats(by=by, model=model_filter, since=since)

    if not rows:
        if args.pretty:
            print("暂无用量数据（尚未发生任何 LLM 调用，或数据库路径有误）。")
            return 0
        _emit_output("usage-stats", {
            "by": by, "model_filter": model_filter, "since": since,
            "cost": show_cost, "currency": None, "unpriced_models": None,
            "rows": [],
        }, pretty=False)
        return 0

    if args.pretty:
        period_label = {"day": "日期", "week": "周", "month": "月份", "year": "年份"}.get(by, by)
        cost_col = f"{'估算费用':>12}" if show_cost else ""
        header = f"{period_label:<14} {'调用次数':>8} {'输入Token':>11} {'输出Token':>11} {'合计Token':>11}{cost_col}"
        sep = "-" * len(header)
        print(f"\n{header}")
        print(sep)

        total_calls = total_pt = total_ct = 0
        total_cost = 0.0
        for row in rows:
            calls = row["calls"]
            pt = row["prompt_tokens"]
            ct = row["completion_tokens"]
            tot = row["total_tokens"]
            cost_str = ""
            if show_cost:
                cost = row.get("cost")
                cost_str = f"{cost:>12,.4f}" if cost is not None else f"{'—':>12}"
                total_cost += cost or 0.0
            print(f"{row['period']:<14} {calls:>8,} {pt:>11,} {ct:>11,} {tot:>11,}{cost_str}")
            total_calls += calls
            total_pt += pt
            total_ct += ct

        print(sep)
        total_cost_str = f"{total_cost:>12,.4f}" if show_cost else ""
        print(f"{'合计':<14} {total_calls:>8,} {total_pt:>11,} {total_ct:>11,} {total_pt + total_ct:>11,}{total_cost_str}")
        if show_cost:
            print(f"（货币：{currency}）")
            if unpriced:
                print(f"⚠ 未定价模型（未计入费用）：{', '.join(unpriced)}")

        # 最后一个时间段的按模型分布
        if rows:
            last_period = rows[-1]["period"]
            model_rows = tracker.stats_by_model(last_period, by=by)
            if model_rows:
                print(f"\n模型分布（{last_period}）：")
                for r in model_rows:
                    mname = r["model"]
                    print(f"  {mname:<32} {r['calls']:>4} 次  "
                          f"{r['prompt_tokens']:>8,} / {r['completion_tokens']:>8,} tokens")
        return 0

    _emit_output("usage-stats", {
        "by": by,
        "model_filter": model_filter,
        "since": since,
        "cost": show_cost,
        "currency": currency if show_cost else None,
        "unpriced_models": unpriced if show_cost else None,
        "rows": rows,
    }, pretty=False)
    return 0


# ── 指标导出 ─────────────────────────────────────────


def handle_metrics_export(args, bundle, logger) -> int:
    from iris.utils.metrics import MetricsExporter
    exporter = MetricsExporter(bundle)
    if getattr(args, "trend", False):
        result = exporter.trend(weeks=getattr(args, "weeks", 4))
        _emit_output("metrics-export", result, pretty=args.pretty)
        return 0
    snapshot = exporter.snapshot()
    output_path = exporter.export(snapshot)
    _emit_output("metrics-export", {"path": str(output_path), "snapshot": snapshot}, pretty=args.pretty)
    return 0


# ── 主动提醒 ─────────────────────────────────────────────


def handle_reminders(args, bundle, logger) -> int:
    """主动提醒：栏目断供 / 成员周报缺失 / 项目停滞（零 LLM 成本）。"""
    from iris.analysis.reminders import ReminderEngine
    payload = ReminderEngine(bundle).collect()
    logger.log("reminders", {"signal_count": payload.get("signal_count", 0)})
    _emit_output(args.command, payload, pretty=args.pretty)
    return 0


def _daily_reminders(bundle) -> dict:
    """daily-start 集成：主动提醒信号采集（静默失败）。"""
    try:
        from iris.analysis.reminders import ReminderEngine
        return ReminderEngine(bundle).collect()
    except Exception as exc:
        return {"status": "error", "reason": str(exc), "signal_count": 0, "signals": []}


# ── 命令映射 ─────────────────────────────────────────────

SYSTEM_HANDLERS = {
    "daily-start": handle_daily_start,
    "diagnose": handle_diagnose,
    "status": handle_status,
    "agent-spec": handle_agent_spec,
    "memory-status": handle_memory_status,
    "memory-list": handle_memory_list,
    "memory-delete": handle_memory_delete,
    "memory-confirm": handle_memory_confirm,
    "memory-pin": handle_memory_pin,
    "memory-maintenance": handle_memory_maintenance,
    "memory-export": handle_memory_export,
    "memory-import": handle_memory_import,
    "working-set": handle_working_set,
    "working-show": handle_working_show,
    "working-clear": handle_working_clear,
    "secrets-set": handle_secrets_set,
    "secrets-list": handle_secrets_list,
    "secrets-delete": handle_secrets_delete,
    "usage-stats": handle_usage_stats,
    "metrics-export": handle_metrics_export,
    "reminders": handle_reminders,
}


def _daily_intelligence(bundle, *, reminders=None, maintenance=None,
                        dry_run=False, notify=True, force_notify=False):
    """独立失败显式记录，不影响既有维护结果。"""
    from iris.intelligence.context import settings
    cfg = settings(bundle)
    if not cfg.get('enabled', True):
        return {'status': 'disabled'}
    result = {}
    try:
        from iris.okr_evidence.service import tag
        result['okr_evidence'] = tag(bundle)
    except Exception as exc:
        logging.getLogger(__name__).warning('daily-start okr_evidence 失败：%s', exc)
        result['okr_evidence'] = {'status': 'error', 'reason': str(exc)}
    try:
        from iris.signals.service import run as run_signals
        result['signals'] = run_signals(
            bundle, dry_run=dry_run, reminders=reminders,
            maintenance=maintenance, notify=notify,
            force_notify=force_notify,
        )
    except Exception as exc:
        logging.getLogger(__name__).warning('daily-start signals 失败：%s', exc)
        result['signals'] = {'status': 'error', 'reason': str(exc)}
    return result


def _daily_maintenance_digest(scan_info, chunk_summaries, vector_index_result,
                              wiki_update_result, graph_result, usage_summary,
                              asr_refresh_result) -> dict:
    """给飞书日报的一行维护回执；异常项逐条列出，避免通知只报信号。"""
    docs = sum(int(row.get("document_count", 0) or 0)
               for row in (scan_info or []) if isinstance(row, dict))
    rebuilt = sum(int((cs.build_stats or {}).get("rebuilt_documents", 0) or 0)
                  for cs in (chunk_summaries or []))
    wiki_updated = 0
    if isinstance(wiki_update_result, dict):
        wiki_updated = int(wiki_update_result.get("updated", 0) or 0)
    graph = ""
    if isinstance(graph_result, dict) and graph_result.get("status") == "ok":
        graph = f'{graph_result.get("nodes", 0)} 节点 / {graph_result.get("edges", 0)} 边'
    usage_calls = 0
    if isinstance(usage_summary, dict) and usage_summary.get("status") == "ok":
        usage_calls = int((usage_summary.get("today") or {}).get("calls", 0) or 0)
    issues = []
    if isinstance(vector_index_result, dict) and vector_index_result.get("status") not in (None, "ok", "skipped"):
        issues.append("向量索引 " + str(vector_index_result.get("status", "")) + "："
                      + str(vector_index_result.get("reason", "")))
    if isinstance(wiki_update_result, dict) and wiki_update_result.get("status") in ("error", "skipped"):
        issues.append("Wiki 更新 " + str(wiki_update_result.get("status", "")) + "："
                      + str(wiki_update_result.get("reason", "")))
    if isinstance(wiki_update_result, dict) and int(wiki_update_result.get("errors", 0) or 0) > 0:
        issues.append(f"Wiki 更新错误 {int(wiki_update_result['errors'])} 页")
    if isinstance(graph_result, dict) and graph_result.get("status") == "error":
        issues.append("知识图谱刷新失败：" + str(graph_result.get("reason", "")))
    if isinstance(asr_refresh_result, dict) and asr_refresh_result.get("status") in ("deploy_only", "error"):
        detail = asr_refresh_result.get("warning") or asr_refresh_result.get("reason", "")
        issues.append("ASR " + str(asr_refresh_result.get("status", "")) + "：" + str(detail))
    if isinstance(usage_summary, dict) and usage_summary.get("budget_warning"):
        issues.append(str(usage_summary["budget_warning"]))
    return {"documents": docs, "rebuilt": rebuilt, "wiki_updated": wiki_updated,
            "graph": graph, "usage_calls": usage_calls, "issues": issues}
