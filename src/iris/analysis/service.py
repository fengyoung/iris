"""分析报告生成服务。"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import as_completed, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from iris.config.loader import ConfigBundle
from iris.core.thread_pool import shared_pool
from iris.llm import LLMProviderError
from iris.llm.service import LLMService
from iris.qa import QAService
from iris.utils.logging import IrisLogger
from iris.utils.prompting import PromptTemplateLoader
from iris.utils.paths import resolve_source_root as _resolve_source_root

from ._helpers import render_evidence_blocks, render_structured_evidence
from ._biweekly_collector import BiweeklyCollector
from ._biweekly_cache import BiweeklyCache
from ._biweekly_helpers import (
    _build_boundaries_text,
    _s3_build_direction_index,
    _s3_index_briefs_by_direction,
    _s3_build_concept_boundaries,
    _s3_load_historical_context,
    _s3_extract_strategic_insights,
    _s3_check_subarea_order,
    _sort_briefs_by_priority,
    _group_briefs_by_subarea,
    _parse_owner_list,
    _build_file_manifest,
    _build_local_fallback,
    _try_parse_json,
    _parse_review_json,
    _load_report_sections,
    _build_local_report,
    _strip_review_scaffolding,
    _normalize_key_progress_heading,
    _strip_direction_quotes,
    DEFAULT_STYLE_GUIDE,
    align_biweekly_period,
    assemble_biweekly_sections,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReportResponse:
    query: str
    mode: str
    markdown: str
    blocks: List[Dict[str, Any]]
    structured: Dict[str, Any] | None = None
    llm: Dict[str, Any] | None = None
    review: Dict[str, Any] | None = None
    revised: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"query": self.query, "mode": self.mode, "markdown": self.markdown,
                "blocks": self.blocks, "structured": self.structured,
                "llm": self.llm, "review": self.review, "revised": self.revised}


_S1_LEVELS = ("high", "medium", "low", "none")


def _s1_build_inventory(files: list) -> str:
    """Stage 1 文件清单：一行一个文件（标签 | 日期 | 目录 | 字数 | 作者 | 摘要）。"""
    lines = []
    for f in files:
        preview = f["content"][:300].replace("\n", " ")
        author_tag = f"| 作者: {f['author']}" if f.get("author") else ""
        lines.append(
            f"[{f['label']}] | {f['date'].strftime('%m%d')} | {f['dir']} | "
            f"{f['char_count']}字{author_tag} | 摘要：{preview}"
        )
    return "\n".join(lines)


def _s1_build_owner_map(directions: list) -> str:
    """owner → 子方向映射文本，供 S1 prompt 使用。"""
    lines: list[str] = []
    for d in directions:
        for sa in d.get("sub_areas", []) or []:
            for owner_name in _parse_owner_list(sa.get("owner", "")):
                if owner_name:
                    lines.append(f"  - {owner_name} → {d.get('name','')} / {sa.get('name','')}")
    return "\n".join(lines) if lines else "（无）"


def _s1_all_low(d_name: str, all_labels: set) -> dict:
    """Stage 1 失败兜底：所有文件归入 low。"""
    return {"direction_name": d_name, "high": [], "medium": [],
            "low": [{"label": label} for label in all_labels], "none": []}


def _s1_fallback_assign(parsed: dict, direction: dict, files: list) -> None:
    """LLM 全空时的规则分配：作者是本方向 owner → high；成员周报 → medium；其余 → low。"""
    dir_owners = {
        on
        for sa in (direction.get("sub_areas") or [])
        for on in _parse_owner_list(sa.get("owner", ""))
        if on
    }
    for f in files:
        label = f.get("label", "")
        if not label:
            continue
        if f.get("author") and f["author"] in dir_owners:
            level, reason = "high", "owner 匹配兜底（LLM 全空）"
        elif f.get("dir") == "成员周报":
            level, reason = "medium", "成员周报兜底（LLM 全空）"
        else:
            level, reason = "low", "全空兜底（LLM 全空）"
        parsed.setdefault(level, []).append({"label": label, "reason": reason})


class AnalysisReportService:
    def __init__(self, config: ConfigBundle):
        self._config = config
        self._qa = QAService(config)
        self._llm = LLMService(config)
        self._prompt_loader = PromptTemplateLoader(config)
        self._logger = IrisLogger(config)
        self._collector = BiweeklyCollector(config)
        self._cache = BiweeklyCache(config.root / "data" / "build-biweekly-report")

    # ── 缓存路径（向后兼容属性） ─────────────────────────────────

    @property
    def _biweekly_cache_dir(self):
        return self._cache.cache_dir

    @staticmethod
    def _content_hash(text: str, prefix_len: int = 2000) -> str:
        return BiweeklyCache.content_hash(text, prefix_len)

    @staticmethod
    def _sanitize_log_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
        """日志安全处理：截断 markdown 全文，精简 blocks 证据原文，避免完整知识库内容写入日志。"""
        result = dict(payload)
        if "markdown" in result and isinstance(result["markdown"], str):
            result["markdown"] = result["markdown"][:200] + "…" if len(result["markdown"]) > 200 else result["markdown"]
        if "blocks" in result and isinstance(result["blocks"], list):
            result["blocks"] = [
                {"relative_path": b.get("relative_path", ""), "score": b.get("score", 0)}
                for b in result["blocks"]
            ]
        return result

    # ── _review_and_revise（供 build_report 使用）────────────────

    def build_report(self, query: str, *, top_k: int = 6, mode: str = "llm", two_stage: bool = False) -> ReportResponse:
        from iris.analysis._dashboard_gate import (
            REFUSAL_MARKDOWN,
            deriving,
            is_dashboard_response,
            log_refusal,
        )

        with deriving():
            qa_response = self._qa.ask(query, top_k=top_k, mode=mode)
        if is_dashboard_response(qa_response):
            # P0：看板台账私有答案不得进入 prompt / 日志 / 衍生制品
            log_refusal(self._logger, "build-report")
            return ReportResponse(query=query, mode="refused", markdown=REFUSAL_MARKDOWN,
                                  blocks=[], structured={}, llm={"refused": "dashboard"})
        blocks = [{"title": b.title, "summary": b.summary, "relative_path": b.citation.relative_path,
                    "line_start": b.citation.line_start, "section_path": b.citation.section_path,
                    "score": b.score, "evidence_type": b.evidence_type, "tags": b.tags}
                  for b in qa_response.blocks]
        structured = qa_response.structured or {}

        if mode == "llm":
            try:
                prompt = self._prompt_loader.render("analysis_report.md",
                    {"query": query, "answer": qa_response.answer, "blocks": render_evidence_blocks(blocks),
                     "structured_context": render_structured_evidence(structured)})
                markdown = self._llm.generate(prompt=prompt,
                    route_context={"input_type": "text", "task_type": "analysis", "complexity": "complex", "use_case": "analysis_basic"}).text
                markdown = markdown.strip()
                llm_payload = {"fallback_used": False}
                review_result = None
                revised = False
                if two_stage:
                    markdown, review_result, revised = self._review_and_revise(query=query, draft=markdown, structured=structured, llm_payload=llm_payload)
                result = ReportResponse(query=query, mode="llm", markdown=markdown, blocks=blocks, structured=structured, llm=llm_payload, review=review_result, revised=revised)
                self._logger.log("analysis_report", self._sanitize_log_payload(result.to_dict()))
                return result
            except LLMProviderError as exc:
                self._logger.log("analysis_llm_fallback", {"query": query, "reason": str(exc)})
                sections = _load_report_sections(self._config.app)
                markdown = _build_local_report(query, qa_response.answer, blocks, structured, sections=sections)
                result = ReportResponse(query=query, mode="local_fallback", markdown=markdown, blocks=blocks, structured=structured, llm={"fallback_used": True, "reason": str(exc)})
                self._logger.log("analysis_report", self._sanitize_log_payload(result.to_dict()))
                return result

        sections = _load_report_sections(self._config.app)
        markdown = _build_local_report(query, qa_response.answer, blocks, structured, sections=sections)
        result = ReportResponse(query=query, mode="local", markdown=markdown, blocks=blocks, structured=structured, llm={"fallback_used": False})
        self._logger.log("analysis_report", self._sanitize_log_payload(result.to_dict()))
        return result

    def build_biweekly_report(self, *, query: str = "", mode: str = "llm",
                              style_from: Optional[str] = None,
                              dry_run: bool = False,
                              as_of: Optional[str] = None) -> ReportResponse:
        """多阶段流水线：文件圈选 → 智能摘要 → 方向合成 → 终稿审查。

        Stage 0a: OP 文档解析 → 结构化方向定义（缓存）
        Stage 0b: 风格指南加载（条件，默认读缓存）
        Stage 1:  按方向过滤文件（LLM 语义判定）
        Stage 2:  文件深度摘要（全文不截断，每文件独立 LLM）
        Stage 3:  单方向章节合成
        Stage 4:  终稿组装 + 质量审查修订

        dry_run=True 时：仅收集文件 + 解析 OP，输出清单和方向匹配预览，不执行 LLM 阶段。

        as_of: 复现历史周期（如 "20260830"），窗口 = [as_of - lookback_days, as_of]，
               历史去重把 as_of 当日报告视为"当天"排除。默认 None = 今天。
        """
        now = datetime.now()  # 本地时间，与文件名日期语义一致
        if as_of:
            try:
                now = datetime.strptime(as_of, "%Y%m%d")
            except ValueError:
                logger.warning("  as_of 格式应为 YYYYMMDD，忽略并回退到今天: %s", as_of)
                now = datetime.now()
        biweekly_cfg = self._config.app.get("biweekly_report", {})
        lookback_days = biweekly_cfg.get("lookback_days", 14)
        # 周期对齐自然周（周日收尾）：按运行日滚动会在非周日运行时错位一天
        start_date, end_date = align_biweekly_period(now, lookback_days)
        period = f"{start_date.strftime('%Y.%m.%d')}～{end_date.strftime('%Y.%m.%d')}"

        if not query:
            query = f"近两周({period})工作进展"

        op_doc = self._collector.load_op_document()
        files = self._collector.collect_recent_files(start_date, end_date=end_date)

        if not files:
            return ReportResponse(query=query, mode="llm",
                markdown=f"*时间周期：{period}*\n\n近两周无数据源文件。",
                blocks=[], structured={}, llm={"fallback_used": False})

        if dry_run:
            # 仅输出文件清单和 OP 方向预览，不调用 LLM
            op_result = self._stage0a_parse_op(op_doc, cache_only=True)
            directions = op_result.get("directions", [])
            dir_summary = "\n".join(
                f"- 方向{d.get('id', '?')}: {d.get('name', '?')} — {d.get('scope_summary', '')[:120]}"
                for d in directions
            )
            file_list = "\n".join(
                f"- [{f['dir']}] {f['label']} ({f['date'].strftime('%Y-%m-%d')}, {f['char_count']}字)"
                for f in files
            )
            markdown = (
                f"*时间周期：{period}*\n\n"
                f"## 📋 数据源文件清单（{len(files)} 份）\n\n{file_list}\n\n"
                f"## 🎯 OP 方向定义（{len(directions)} 个）\n\n{dir_summary}\n\n"
                f"---\n> 这是 dry-run 预览模式，未执行 LLM 生成。"
                f"去掉 --dry-run 参数即可正式生成双周报。\n"
            )
            return ReportResponse(query=query, mode="dry_run", markdown=markdown,
                                  blocks=[], structured={"op_directions": directions},
                                  llm={"fallback_used": False})

        if mode == "local":
            file_manifest = _build_file_manifest(files)
            markdown = _build_local_fallback(period, op_doc, file_manifest)
            return ReportResponse(query=query, mode="local", markdown=markdown,
                                  blocks=[], structured={})

        try:
            # ── Stage 0a: OP 文档解析 ──
            logger.info("Stage 0a: 解析 OP 文档…")
            op_result = self._stage0a_parse_op(op_doc)
            directions = op_result.get("directions", [])
            if not directions:
                raise LLMProviderError("Stage 0a 未能解析出任何方向")

            # ── Stage 0b: 风格指南 ──
            style_guide = self._stage0b_load_style(style_from)

            # ── Stage 1: 方向-文件匹配 ──
            logger.info("Stage 1: 方向-文件匹配 (%d 个方向)…", len(directions))
            dir_file_map = self._stage1_filter_files(directions, files)

            # ── Stage 2: 文件深度摘要 ──
            logger.info("Stage 2: 文件深度摘要…")
            file_briefs = self._stage2_summarize_files(directions, dir_file_map, files)

            # ── Stage 3: 单方向章节合成 ──
            logger.info("Stage 3: 单方向章节合成…")
            max_items = biweekly_cfg.get("max_items_per_direction", 4)
            sections = self._stage3_synthesize_directions(
                directions, style_guide, dir_file_map, file_briefs,
                max_items=max_items, as_of=now)

            # ── Stage 4a: 纯结构组装（无 LLM） ──
            logger.info("Stage 4a: 终稿结构组装…")
            assembled = self._stage4a_assemble(period, sections, directions)

            # ── Stage 4b: LLM 质量审查 ──
            logger.info("Stage 4b: LLM 质量审查修订…")
            markdown = self._stage4b_review(period, assembled, directions, max_items=max_items)

            # 后处理：剔除 Stage4b 偶发回吐的 prompt 辅助标题段（OP 方向摘要/指标等）
            markdown = _strip_review_scaffolding(markdown)
            # 「关键进展」统一为 ### 标题；去掉方向下 OP 定位引用块（w35 风格）
            markdown = _normalize_key_progress_heading(markdown)
            markdown = _strip_direction_quotes(markdown)
            markdown = re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', markdown)  # 折叠多余空行
            # 去掉 Stage4b 偶发复述的纯文本「时间周期」行（斜体 *时间周期* 头保留）
            markdown = re.sub(r'(?m)^\s*时间周期\s*[:：][^\n]*\n', '', markdown)
            markdown = markdown.strip()
            if not markdown.startswith("*时间周期"):
                markdown = f"*时间周期：{period}*\n\n{markdown}"
            report_author = (self._config.app.get("biweekly_report", {}).get("report_author") or "").strip()
            if report_author:
                footer = f"\n\n---\n> This report was written by Iris and revised by {report_author}."
                if not markdown.endswith(footer.strip()):
                    markdown += footer

            llm_payload = {
                "fallback_used": False,
                "file_count": len(files),
                "brief_count": len(file_briefs),
                "direction_count": len(directions),
                "period": period,
            }
            result = ReportResponse(query=query, mode="llm", markdown=markdown,
                                     blocks=[], structured={}, llm=llm_payload)
            self._logger.log("biweekly_report", result.to_dict())
            return result

        except LLMProviderError as exc:
            self._logger.log("biweekly_llm_fallback", {"query": query, "reason": str(exc)})
            file_manifest = _build_file_manifest(files)
            markdown = _build_local_fallback(period, op_doc, file_manifest)
            return ReportResponse(query=query, mode="local_fallback", markdown=markdown,
                                  blocks=[], structured={},
                                  llm={"fallback_used": True, "reason": str(exc)})

    # ── Stage 0a: OP 文档解析 ──────────────────────────────────

    def _stage0a_parse_op(self, op_doc: str, *, cache_only: bool = False) -> dict:
        """解析 OP 文档为结构化方向定义（content_hash 缓存）。"""
        if not op_doc:
            return {"directions": []}

        content_hash = self._cache.content_hash(op_doc, len(op_doc))

        cached_directions = self._cache.load_op_directions(content_hash)
        if cached_directions is not None:
            return {"directions": cached_directions}

        if cache_only:
            return {"directions": []}

        prompt = self._prompt_loader.render("biweekly_stage0a_op.md", {"op_doc": op_doc})
        result = self._llm.generate(prompt=prompt, route_context={
            "input_type": "text", "task_type": "analysis",
            "complexity": "standard", "use_case": "biweekly_report_stage0a",
        })

        parsed = _try_parse_json(result.text)
        directions = parsed.get("directions", []) if parsed else []

        if directions:
            self._cache.save_op_directions(content_hash, directions)
        else:
            logger.warning("  Stage 0a 未能解析出方向，返回空")

        return {"directions": directions}

    # ── Stage 0b: 风格指南 ──────────────────────────────────

    _DEFAULT_STYLE_GUIDE: dict = DEFAULT_STYLE_GUIDE  # 向后兼容别名

    def _stage0b_load_style(self, style_from: Optional[str] = None) -> dict:
        """加载风格指南：--style-from 时分析并缓存，否则读缓存/默认。"""
        if style_from:
            style_source = Path(style_from)
            if not style_source.is_absolute():
                source_root = _resolve_source_root(self._config)
                if source_root:
                    report_dir = source_root / "06-我的周报"
                    if report_dir.exists():
                        # 递归搜索 YYYY/ 子目录（按年归档）以及遗留的扁平文件
                        matches = sorted(report_dir.rglob(style_from))
                        if matches:
                            style_source = matches[0]
            if not style_source.exists():
                logger.warning("  风格源文件不存在: %s，回退", style_from)
                cached = self._cache.load_style_guide()
                return cached if cached else dict(self._DEFAULT_STYLE_GUIDE)

            content = style_source.read_text(encoding="utf-8")
            content = re.sub(r'\n*---\n> This report was.*$', '',
                             content, flags=re.DOTALL | re.MULTILINE).strip()

            prompt = self._prompt_loader.render("biweekly_stage0b_style.md",
                                                {"previous_report": content[:8000]})
            result = self._llm.generate(prompt=prompt, route_context={
                "input_type": "text", "task_type": "analysis",
                "complexity": "standard", "use_case": "biweekly_report_stage0b",
            })

            guide = _try_parse_json(result.text)
            if guide:
                guide.setdefault("version", 1)
                guide["source_file"] = str(style_source)
                self._cache.save_style_guide(guide)
                logger.info("  风格指南已更新并缓存: %s", style_source.name)
                return guide
            logger.warning("  Stage 0b 风格解析失败，回退")

        cached = self._cache.load_style_guide()
        if cached:
            return cached

        logger.info("  使用内置默认风格指南")
        return dict(self._DEFAULT_STYLE_GUIDE)

    def _read_style_cache(self, cache_path: Path) -> dict:
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return dict(self._DEFAULT_STYLE_GUIDE)

    # ── Stage 1: 方向-文件匹配 ────────────────────────────────

    def _stage1_filter_files(self, directions: list, files: list) -> dict:
        """按方向并行过滤文件（LLM 语义判定，结果缓存）。"""
        file_inventory = _s1_build_inventory(files)
        all_labels = {f["label"] for f in files}
        owner_map_text = _s1_build_owner_map(directions)

        inv_hash = self._cache.content_hash(file_inventory, len(file_inventory))
        direction_json = json.dumps(directions, ensure_ascii=False, sort_keys=True)
        dir_hash = self._cache.content_hash(direction_json, len(direction_json))

        cached = self._cache.load_stage1_filter(inv_hash, dir_hash, len(directions))
        if cached is not None:
            return cached

        def _filter_one(direction: dict) -> dict:
            return self._s1_filter_direction(
                direction, files, file_inventory, all_labels, owner_map_text)

        def _dir_name(d: dict) -> str:
            return d.get("name", f"方向{d.get('id','?')}")

        dir_file_map: dict = {}
        _s1_timeout = max(240, len(directions) * 60)
        with shared_pool.executor(max_workers=min(len(directions), 6)) as executor:
            futures = {executor.submit(_filter_one, d): d for d in directions}
            try:
                for future in as_completed(futures, timeout=_s1_timeout):
                    try:
                        r = future.result()
                        dir_file_map[r["direction_name"]] = r
                    except Exception:
                        d_name = _dir_name(futures[future])
                        logger.exception("  Stage 1 过滤失败 %s", d_name)
                        dir_file_map[d_name] = _s1_all_low(d_name, all_labels)
            except FuturesTimeoutError:
                logger.error("Stage 1 过滤超时（%ds），已处理 %d/%d 个方向",
                             _s1_timeout, len(dir_file_map), len(directions))
                # 补跑超时的方向（逐个调用，不再并行）
                for d in directions:
                    d_name = _dir_name(d)
                    if d_name in dir_file_map:
                        continue
                    logger.warning("  → 补跑超时方向: %s", d_name[:30])
                    try:
                        r = _filter_one(d)
                        dir_file_map[r["direction_name"]] = r
                    except Exception:
                        logger.exception("  Stage 1 补跑失败 %s", d_name)
                        dir_file_map[d_name] = _s1_all_low(d_name, all_labels)

        self._cache.save_stage1_filter(inv_hash, dir_hash, dir_file_map)
        return dir_file_map

    def _s1_filter_direction(self, direction: dict, files: list, file_inventory: str,
                             all_labels: set, owner_map_text: str) -> dict:
        """单方向 LLM 语义过滤：解析失败 → 全 low；四级全空 → owner-map/成员周报兜底。"""
        d_id = direction.get("id", 0)
        d_name = direction.get("name", f"方向{d_id}")

        prompt = self._prompt_loader.render("biweekly_stage1_filter.md", {
            "direction_def": json.dumps(direction, ensure_ascii=False, indent=2),
            "file_inventory": file_inventory,
            "direction_id": str(d_id),
            "owner_map": owner_map_text,
        })
        result = self._llm.generate(prompt=prompt, route_context={
            "input_type": "text", "task_type": "analysis",
            "complexity": "standard", "use_case": "biweekly_report_stage1",
        })

        parsed = _try_parse_json(result.text)
        if not parsed:
            logger.warning("  Stage 1 过滤 %s 失败，所有文件归入 low", d_name)
            return _s1_all_low(d_name, all_labels)

        for level in _S1_LEVELS:
            parsed[level] = [i for i in parsed.get(level, [])
                             if isinstance(i, dict) and i.get("label", "") in all_labels]

        # ── 全空兜底：LLM 返回有效 JSON 但四个级别全空时触发 ──
        if sum(len(parsed.get(lv, [])) for lv in _S1_LEVELS) == 0:
            logger.warning("  Stage 1 过滤 %s: LLM 返回全空，触发 owner-map + 成员周报兜底", d_name)
            _s1_fallback_assign(parsed, direction, files)

        parsed["direction_name"] = d_name
        logger.info("  %s: high=%d medium=%d low=%d",
                    d_name[:25], len(parsed.get("high", [])),
                    len(parsed.get("medium", [])), len(parsed.get("low", [])))
        return parsed

    # ── Stage 2: 文件深度摘要 ─────────────────────────────────

    def _stage2_summarize_files(self, directions: list, dir_file_map: dict,
                                files: list) -> dict:
        """对 high+medium+low 文件并集进行深度摘要（缓存感知）。"""
        needed_labels: dict = {}
        for d_name, mapping in dir_file_map.items():
            for level in ("high", "medium", "low"):
                for item in mapping.get(level, []):
                    label = item.get("label", "")
                    if label:
                        needed_labels.setdefault(label, []).append(d_name)

        if not needed_labels:
            logger.info("  Stage 2: 无 high/medium 文件，跳过")
            return {}

        file_by_label = {f["label"]: f for f in files}
        brief_index = self._cache.load_brief_index()

        to_summarize: list = []
        briefs: dict = {}
        brief_hash_keys: dict = {}  # label → hash_key（含方向上下文签名）

        for label, dir_names in needed_labels.items():
            f_data = file_by_label.get(label)
            if not f_data:
                continue

            # 包含方向上下文签名，当文件的方向分配变化时缓存自动失效
            # 全文、方向定义和文件元数据共同决定摘要，不能只取前 2000 字。
            cache_input = json.dumps({
                "content": f_data["content"], "label": label,
                "date": f_data["date"].isoformat(), "dir": f_data["dir"],
                "directions": [d for d in directions if d.get("name") in dir_names],
            }, ensure_ascii=False, sort_keys=True)
            hash_key = self._cache.content_hash(cache_input, len(cache_input))
            brief_hash_keys[label] = hash_key

            cached_brief = self._cache.load_brief(label, hash_key, brief_index)
            if cached_brief is not None:
                briefs[label] = cached_brief
                continue

            f_copy = dict(f_data)
            f_copy["_dir_names"] = dir_names
            to_summarize.append(f_copy)

        if cached := len(briefs):
            logger.info("  命中缓存: %d 份", cached)
        if to_summarize:
            logger.info("  需要摘要: %d 份", len(to_summarize))

        if not to_summarize:
            return briefs

        _s2_timeout = max(300, len(to_summarize) * 60)
        with shared_pool.executor(max_workers=min(len(to_summarize), 8)) as executor:
            futures = {executor.submit(self._summarize_one_file, f, directions): f["label"]
                       for f in to_summarize}
            try:
                for future in as_completed(futures, timeout=_s2_timeout):
                    label = futures[future]
                    try:
                        brief = future.result()
                        if brief:
                            brief["dir_type"] = file_by_label.get(label, {}).get("dir", "")

                            # 合并 Stage 1 的方向分类（LLM 可能只标注了 primary）
                            s1_dir_names = needed_labels.get(label, [])
                            if s1_dir_names:
                                s1_dir_ids = set()
                                for d in directions:
                                    d_name = d.get("name", "")
                                    if d_name in s1_dir_names:
                                        s1_dir_ids.add(int(d.get("id", 0)))
                                relevant = brief.get("relevant_directions", [])
                                brief["relevant_directions"] = sorted(set(relevant) | s1_dir_ids)

                            briefs[label] = brief
                            f_data = file_by_label.get(label)
                            if f_data:
                                hk = brief_hash_keys.get(label) or self._cache.content_hash(f_data["content"], 2000)
                                self._cache.save_brief(label, hk, brief, brief_index)
                    except Exception:
                        logger.exception("  Stage 2 摘要失败 [%s]", label)
            except FuturesTimeoutError:
                logger.error("Stage 2 摘要超时（%ds），已完成 %d/%d 份", _s2_timeout, len(briefs), len(to_summarize))

        self._cache.flush_brief_index(brief_index)
        logger.info("  Stage 2 完成: %d 份 Brief", len(briefs))
        return briefs

    def _summarize_one_file(self, f_data: dict, _directions: list) -> Optional[dict]:
        """对单份文件进行深度摘要。"""
        MAX_CHARS = 50000

        content = f_data["content"]
        original_len = len(content)
        if len(content) > MAX_CHARS:
            logger.warning("  文件过长 [%s]: %d 字 → 截断至 %d 字",
                           f_data["label"], original_len, MAX_CHARS)
            content = content[:MAX_CHARS] + (
                "\n\n---\n[文件过长，已截断。"
                f"原始文件共 {original_len} 字，仅展示了前 {MAX_CHARS} 字。"
                "如文件中与关联方向相关的信息未在以上内容中出现，"
                "请降低对该文件'无相关信息'的置信度。]"
            )

        dir_names = f_data.get("_dir_names", [])
        dir_parts = []
        for d in _directions:
            d_name = d.get("name", "")
            d_id = d.get("id", 0)
            if d_name in dir_names:
                sub_info = []
                for sa in (d.get("sub_areas") or []):
                    owners = "、".join(_parse_owner_list(sa.get("owner", "")))
                    goal = sa.get("goal", "")
                    sub_info.append(f"  · {sa.get('name','')}（owner: {owners}，目标: {goal}）")
                sub_lines = "\n".join(sub_info) if sub_info else ""
                dir_parts.append(
                    f"方向{d_id}: {d_name} — {d.get('scope_summary', '')}\n"
                    f"  子方向与责任人（Owner）：\n{sub_lines}"
                )
        dir_context = "\n".join(dir_parts) if dir_parts else "通用"

        prompt = self._prompt_loader.render("biweekly_stage2_summarize.md", {
            "direction_context": dir_context,
            "file_label": f_data["label"],
            "dir_type": f_data["dir"],
            "file_date": f_data["date"].strftime("%Y-%m-%d"),
            "file_content": content,
        })

        result = self._llm.generate(prompt=prompt, route_context={
            "input_type": "text", "task_type": "extraction",
            "complexity": "standard", "use_case": "biweekly_report_stage2",
        })

        return _try_parse_json(result.text)

    # ── Brief 缓存管理（向后兼容，委托给 BiweeklyCache）──────────

    @staticmethod
    def _load_brief_index(index_path: Path) -> dict:
        try:
            return json.loads(index_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _save_brief_index(index_path: Path, brief_index: dict, briefs_dir: Path) -> None:
        from iris.core.locks import FileLock
        with FileLock(index_path):
            index_path.write_text(json.dumps(brief_index, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
            cutoff = (datetime.now() - timedelta(days=30)).timestamp()
            valid_hashes = set(brief_index.values())
            for f in briefs_dir.glob("*.json"):
                if f.name == "index.json":
                    continue
                if f.name.replace(".json", "") not in valid_hashes:
                    try:
                        if f.stat().st_mtime < cutoff:
                            f.unlink()
                    except OSError:
                        logger.debug("过期 brief 清理失败: %s", f)

    # ── Stage 3: 单方向章节合成 ───────────────────────────────

    def _stage3_synthesize_directions(self, directions: list, style_guide: dict,
                                      dir_file_map: dict, file_briefs: dict,
                                      max_items: int = 4,
                                      as_of: Optional[datetime] = None) -> dict:
        """按方向并行合成章节。Returns {direction_name: markdown_section}."""
        style_text = json.dumps(style_guide, ensure_ascii=False, indent=2)

        # 构建方向索引
        dir_by_name, dir_by_id = _s3_build_direction_index(directions)
        # 按方向收集 brief
        dir_brief_index = _s3_index_briefs_by_direction(
            file_briefs, dir_by_name, dir_by_id)
        # 概念边界
        boundary_by_dir = _s3_build_concept_boundaries(directions)
        # 历史上下文（去重 + 风格参考）；as_of 视为"当天"排除基准期报告
        ctx = _s3_load_historical_context(self._collector, directions, as_of=as_of)
        multi_dedup, prev_by_dir = ctx

        # 并行合成每个方向的章节
        sections: dict = {}
        _s3_timeout = max(240, len(directions) * 60)
        with shared_pool.executor(max_workers=min(len(directions), 4)) as executor:
            futures = {
                executor.submit(
                    self._s3_synthesize_direction_section,
                    direction=d,
                    dir_brief_index=dir_brief_index,
                    boundary_by_dir=boundary_by_dir,
                    multi_dedup=multi_dedup,
                    prev_by_dir=prev_by_dir,
                    style_text=style_text,
                    dir_file_map=dir_file_map,
                    max_items=max_items,
                ): d for d in directions
            }
            try:
                for future in as_completed(futures, timeout=_s3_timeout):
                    try:
                        name, section = future.result()
                        sections[name] = section
                    except Exception:
                        d = futures[future]
                        d_name = d.get("name", "?")
                        logger.exception("  Stage 3 合成失败 %s", d_name)
                        sections[d_name] = f"## {d_name}\n\n> 战略定位待补充\n\n本期无显著进展。\n"
            except FuturesTimeoutError:
                logger.error("Stage 3 合成超时（%ds）", _s3_timeout)

        return sections

    def _s3_synthesize_direction_section(
        self, *, direction: dict, dir_brief_index: dict,
        boundary_by_dir: dict, multi_dedup: dict, prev_by_dir: dict,
        style_text: str, dir_file_map: dict | None = None,
        max_items: int = 4,
    ) -> tuple:
        """合成单个方向的章节内容。返回 (direction_name, markdown_section)。"""
        d_name = direction.get("name", "")
        briefs_for_dir = dir_brief_index.get(d_name, [])

        # 按优先级排序 brief，并限制传入的 brief 数量
        # 每方向最终只产出 2-4 个聚合条目 × 每条引用 ≤3 份 brief，素材上限无需过大；
        # 保留余量覆盖低相关背景，但避免海量 brief 稀释提炼（子方向数 × 4）
        sub_count = len(direction.get("sub_areas", [])) or 3
        max_briefs = max(sub_count * 4, 8)  # 至少 8 份，确保有足够素材
        if len(briefs_for_dir) > max_briefs:
            briefs_for_dir = _sort_briefs_by_priority(briefs_for_dir, direction, dir_file_map)
            briefs_for_dir = briefs_for_dir[:max_briefs]
            logger.info("  %s: %d 份 brief → 按优先级保留 %d 份", d_name[:25],
                        len(dir_brief_index.get(d_name, [])), max_briefs)
        else:
            briefs_for_dir = _sort_briefs_by_priority(briefs_for_dir, direction, dir_file_map)

        brief_text = self._s3_format_briefs(briefs_for_dir, direction)
        insights_text = _s3_extract_strategic_insights(briefs_for_dir)

        # 概念边界
        bounds = boundary_by_dir.get(d_name, {"own": [], "others": {}})
        boundaries_text = _build_boundaries_text(d_name, bounds)

        # 去重上下文
        dedup_text = multi_dedup.get(d_name, "")
        if dedup_text:
            prev_text = (
                "## 历史去重参考（仅供去重检查，禁止作为信息来源）\n\n"
                "⚠️ 以下内容来自历史双周报，**仅供检查本期是否重复**。"
                "**绝对禁止**从以下内容中提取进展、数据或来源标签用于本期报告。"
                "本期所有进展必须且只能来自「本期相关素材」中的 brief。\n\n"
                "去重规则：如果本期某条进展在历史中已出现（即使措辞不同，但事实相同），"
                "则不要重复输出。同一项工作的增量更新，只输出增量部分，"
                "并在表述中体现连续性（如'继上期xxx后，本期进一步yyy'）。\n\n"
                f"{dedup_text}\n"
            )
        else:
            prev_text = prev_by_dir.get(d_name, "")
            if prev_text:
                prev_text = f"## 上期双周报中该方向的内容（本期不要重复以下已提过的进展）\n\n{prev_text[:1500]}\n"

        dir_def = json.dumps(direction, ensure_ascii=False, indent=2)

        # 提取 key_indicators 作为结构化提示
        indicators = direction.get("key_indicators", []) or []
        indicators_text = "\n".join(f"- {ind}" for ind in indicators) if indicators else "（未定义）"

        prompt = self._prompt_loader.render("biweekly_stage3_direction.md", {
            "direction_def": dir_def,
            "key_indicators": indicators_text,
            "style_guide": style_text,
            "direction_boundaries": boundaries_text,
            "previous_direction_content": prev_text or "",
            "strategic_insights": insights_text,
            "file_briefs": brief_text,
        })

        result = self._llm.generate(prompt=prompt, route_context={
            "input_type": "text", "task_type": "analysis",
            "complexity": "standard", "use_case": "biweekly_report_stage3",
        })

        section = result.text.strip()
        if section.startswith("```"):
            section = re.sub(r'^```\w*\n?', '', section)
            section = re.sub(r'\n?```$', '', section)

        _s3_check_subarea_order(d_name, section, direction.get("sub_areas", []))
        logger.info("  %s: 合成完成 (%d 字)", d_name[:25], len(section))
        return d_name, section

    def _s3_format_briefs(self, briefs_for_dir: list, direction: dict) -> str:
        """将 brief 列表格式化为 LLM 输入文本。按子领域或 dir_type 分组。"""
        brief_lines = []
        if not briefs_for_dir:
            return "（本期无相关文件）"

        has_sub_areas = bool(direction.get("sub_areas"))
        many_briefs = len(briefs_for_dir) > 8

        if has_sub_areas and many_briefs:
            sub_groups = _group_briefs_by_subarea(briefs_for_dir, direction)
            for sub_name, items in sub_groups.items():
                brief_lines.append(f"### {sub_name}（{len(items)} 份）")
                for b in items:
                    self._append_brief_block(brief_lines, b)
        else:
            by_dir_type: dict = {}
            for b in briefs_for_dir:
                by_dir_type.setdefault(b.get("dir_type", "其他"), []).append(b)
            for dir_type, items in by_dir_type.items():
                brief_lines.append(f"### {dir_type}（{len(items)} 份）")
                for b in items:
                    self._append_brief_block(brief_lines, b)

        return "\n".join(brief_lines) if brief_lines else "（本期无相关文件）"

    def _append_brief_block(self, brief_lines: list, b: dict) -> None:
        """追加一份 brief 的 markdown；Stage 1 判为 low 的加警示标记（供模型区分主次）。"""
        md = b.get("brief_md", "")
        if not md:
            return
        if b.get("_s1_level") == "low":
            brief_lines.append("> ⚠️ 相关度：低（仅供总结段背景参考，默认不作为关键进展来源）")
            brief_lines.append("")
        brief_lines.append(md)
        brief_lines.append("")

    # ── Stage 4a: 纯结构组装（无 LLM） ──────────────────────

    def _stage4a_assemble(self, period: str, sections: dict, directions: list) -> str:
        """按方向顺序拼接各章节——委托给纯函数 assemble_biweekly_sections。"""
        assembled = assemble_biweekly_sections(period, sections, directions)
        logger.info("  Stage 4a 完成 (%d 字)", len(assembled))
        return assembled

    # ── Stage 4b: LLM 质量审查修订 ───────────────────────────

    def _stage4b_review(self, period: str, assembled: str, directions: list,
                         max_items: int = 4) -> str:
        """对已组装的终稿执行 LLM 质量审查修订。"""
        directions_summary = "\n".join(
            f"- {d.get('name', '')}: {d.get('scope_summary', '')[:100]}"
            for d in directions
        )

        # 提取所有方向的 key_indicators 供审查
        indicators_parts = []
        for d in directions:
            d_name = d.get("name", "")
            inds = d.get("key_indicators", []) or []
            if inds:
                indicators_parts.append(f"### {d_name}\n" + "\n".join(f"- {ind}" for ind in inds))
        indicators_summary = "\n\n".join(indicators_parts) if indicators_parts else "（无）"

        prompt = self._prompt_loader.render("biweekly_stage4_assemble.md", {
            "period": period,
            "assembled_report": assembled,
            "directions_summary": directions_summary,
            "key_indicators_summary": indicators_summary,
        })

        try:
            result = self._llm.generate(prompt=prompt, route_context={
                "input_type": "text", "task_type": "analysis",
                "complexity": "standard", "use_case": "biweekly_report_stage4",
            })
        except LLMProviderError:
            # 审查失败时安全降级：返回 Stage 4a 组装稿，绝不写入失败产物
            logger.warning("  Stage 4b LLM 调用失败，回退使用 Stage 4a 组装稿")
            return assembled

        markdown = result.text.strip()
        if markdown.startswith("```"):
            markdown = re.sub(r'^```\w*\n?', '', markdown)
            markdown = re.sub(r'\n?```$', '', markdown)

        # 剔除 S4b LLM 可能生成的重复时间周期标题（S4a 已生成 *时间周期* 头）
        markdown = re.sub(r'^#+\s*时间周期[：:][^\n]*\n+', '', markdown, flags=re.MULTILINE)

        if not markdown.startswith("*时间周期"):
            markdown = f"*时间周期：{period}*\n\n{markdown}"

        logger.info("  Stage 4b 完成 (%d 字)", len(markdown))
        return markdown

    def _review_and_revise(self, query, draft, structured, llm_payload) -> Tuple[str, Optional[Dict], bool]:
        structured_ctx = render_structured_evidence(structured)
        try:
            review_prompt = self._prompt_loader.render("report_review.md", {"query": query, "draft": draft, "structured_context": structured_ctx})
            review_resp = self._llm.generate(prompt=review_prompt, route_context={"input_type": "text", "task_type": "analysis", "complexity": "complex", "user_selected_role": "adv_model"}).text
            review_data = _parse_review_json(review_resp)
            if not review_data:
                return draft, review_data, False
            score = review_data.get("quality_score")
            if score is None:
                logger.warning("review_data 缺少 quality_score 字段，跳过修订")
                return draft, review_data, False
            if score >= 4:
                return draft, review_data, False
            issues_text = "\n".join(f"- {i}" for i in review_data.get("issues", []))
            suggestions_text = "\n".join(f"- {s}" for s in review_data.get("suggestions", []))
            revise_prompt = self._prompt_loader.render("report_revise.md", {"query": query, "issues": issues_text or "无", "suggestions": suggestions_text or "无", "draft": draft, "structured_context": structured_ctx})
            revise_resp = self._llm.generate(prompt=revise_prompt, route_context={"input_type": "text", "task_type": "analysis", "complexity": "complex", "use_case": "analysis_basic"}).text
            return revise_resp.strip(), review_data, True
        except LLMProviderError:
            return draft, None, False


# ── 模块级辅助函数已迁移至 _biweekly_helpers.py ──
