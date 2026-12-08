"""看板台账命令处理器：入库、补全、列表、核查、总览、停用、浏览器登录。"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from iris.app.cli.helpers import _emit_output
from iris.dashboards.models import (
    ANALYSIS_TYPES,
    FREQUENCIES,
    analysis_type_label,
    parse_analysis_type,
    REGISTRY_DIR_NAME,
    SECTIONS,
    make_fingerprint,
    normalize_url,
    section_filled,
)
from iris.dashboards.models import (
    STATUS_ACTIVE,
    STATUS_DEAD,
    STATUS_DRAFT,
    DashboardRecord,
)
from iris.dashboards.registry import Registry


def _today() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _is_tty() -> bool:
    try:
        return sys.stdin.isatty()
    except Exception:  # noqa: BLE001
        return False


def _ask(prompt: str, default: str = "") -> str:
    if not _is_tty():
        return default
    try:
        answer = input(prompt).strip()
    except EOFError:
        return default
    return answer or default


def _gap_list(record: DashboardRecord) -> list[str]:
    gaps: list[str] = []
    for title in SECTIONS:
        if not section_filled(record.sections.get(title)):
            gaps.append(title)
    if not record.metrics:
        gaps.append("metrics")
    if not record.aliases:
        gaps.append("aliases")
    return gaps


def _merge_prefill(existing: DashboardRecord, fresh: DashboardRecord) -> DashboardRecord:
    """更新模式：只补 frontmatter 缺失字段，不覆盖手写正文。"""
    for field_name in (
        "platform",
        "platform_ref",
        "kind",
        "analysis_type",
        "business_objects",
        "business_domain",
        "metrics",
        "primary_metrics",
        "aliases",
        "dimensions",
        "update_frequency",
        "data_as_of",
        "access_adapter",
        "access_readable",
    ):
        current = getattr(existing, field_name)
        incoming = getattr(fresh, field_name)
        if not current and incoming:
            setattr(existing, field_name, incoming)
    for title in SECTIONS:
        if not (existing.sections.get(title) or "").strip():
            value = (fresh.sections.get(title) or "").strip()
            if value and value != "TODO":
                existing.sections[title] = value
    if fresh.url and fresh.url != existing.url and fresh.url not in existing.url_history:
        existing.url_history.append(fresh.url)
    return existing


def _suggestion_payload(
    record: DashboardRecord, result: Any
) -> Dict[str, Any]:
    """把建议结果转成可安全进日志的结构（不含 URL / 正文口径）。"""
    items = [
        {
            "field": item.field,
            "value": item.value if isinstance(item.value, str) else list(item.value),
            "source": item.source,
            "confidence": item.confidence,
            "needs_confirmation": item.needs_confirmation,
            "note": item.note,
        }
        for item in getattr(result, "items", [])
    ]
    return {
        "items": items,
        "used_llm": bool(getattr(result, "used_llm", False)),
        "fallback_reason": str(getattr(result, "fallback_reason", "") or ""),
    }


def _apply_suggestions(
    record: DashboardRecord, *, bundle: Any, use_llm: bool
) -> Dict[str, Any]:
    """生成并落地建议。任何失败都降级为「无建议」，不抛异常、不阻断登记。"""
    try:
        from iris.dashboards.suggestions import (
            SuggestOptions,
            apply,
            preview_block,
            suggest,
        )

        result = suggest(
            record, options=SuggestOptions(use_llm=use_llm), bundle=bundle
        )
        payload = _suggestion_payload(record, result)
        payload["preview"] = preview_block(record, result)
        apply(record, result)
        return payload
    except Exception as exc:  # noqa: BLE001 - 建议是增强项，不影响登记
        return {
            "items": [],
            "used_llm": False,
            "fallback_reason": f"建议生成失败: {type(exc).__name__}",
            "preview": "",
        }


def _probe_and_build(url: str) -> tuple[Any, Any]:
    """探测并预填。未配置规则的平台走手动登记（不打开浏览器）。"""
    from iris.dashboards.browser import ensure_allowed_url
    from iris.dashboards.enroll import (
        GENERIC_PLATFORM,
        build_draft,
        build_manual_draft,
        detect_platform,
        probe,
        probe_caliber,
    )

    platform, ref = detect_platform(url)
    if platform == GENERIC_PLATFORM:
        return platform, build_manual_draft(url)
    # 已配置平台但 origin 未获批：直接报错，不降级为手动（避免静默丢数据）
    ensure_allowed_url(url)
    captured = probe(url, platform)
    if captured.error or captured.login_wall:
        # 错误页/授权页全文不得入库；保留已识别的平台，降级为手动登记
        return platform, build_manual_draft(
            url,
            note=f"探测未通过（{captured.error or 'login_wall'}），按手动登记处理",
            platform=platform,
            platform_ref=ref,
        )
    caliber_capture = probe_caliber(url, platform) if captured.ok else None
    return platform, build_draft(url, captured, caliber_capture=caliber_capture)


def _review_prefill(prefilled: Any, *, assume_yes: bool) -> list[str]:
    """diff 审查：逐项展示预填值与来源，允许现场改写。

    非交互环境或 --assume-yes 时直接接受，并在返回值里标记 "auto"。
    """
    record = prefilled.record
    if assume_yes or not _is_tty():
        return ["auto: 非交互环境，全部按预填结果接受"]
    print("\n预填结果（回车接受，输入新值则覆盖）:")
    print(f"  名称      : {record.name}")
    print(f"  业务对象  : {'、'.join(record.business_objects)}")
    print(f"  指标({len(record.metrics)}) : {'、'.join(record.metrics[:8])}"
          + ("…" if len(record.metrics) > 8 else ""))
    print(f"  更新频率  : {record.update_frequency or '（空）'}")
    changes: list[str] = []

    name = _ask(f"  名称[{record.name}]: ")
    if name:
        record.name = name
        changes.append("name")
    objects = _ask(f"  业务对象[{'、'.join(record.business_objects)}]: ")
    if objects:
        record.business_objects = [x.strip() for x in objects.split(",") if x.strip()]
        changes.append("business_objects")
    metrics = _ask("  指标（逗号分隔，留空不改）: ")
    if metrics:
        record.metrics = [x.strip() for x in metrics.split(",") if x.strip()]
        changes.append("metrics")
    freq = _ask(f"  更新频率[{record.update_frequency or 'ad_hoc'}]: ")
    if freq:
        record.update_frequency = freq.strip()
        changes.append("update_frequency")
    record.fingerprint = make_fingerprint(
        record.name, record.metrics, record.business_objects
    )
    return changes


def _confirm_duplicate(
    existing: DashboardRecord,
    fresh: DashboardRecord,
    reason: str,
    *,
    assume_yes: bool,
) -> str:
    """疑似重复时询问处置方式，返回 merge / new / skip。"""
    if assume_yes or not _is_tty():
        return "merge"
    print("\n⚠️ 疑似重复登记:")
    print(f"  已有: {existing.name}（{existing.id} · {existing.status}）")
    print(f"  本次: {fresh.name}（{fresh.id}）")
    print(f"  依据: {reason}")
    choice = _ask("  [m]合并到已有 [n]作为新看板 [q]跳过 (默认 m): ", "m").strip().lower()[:1]
    return {"n": "new", "q": "skip"}.get(choice, "merge")


def _unique_id(registry: Registry, base_id: str) -> str:
    """为「作为新看板」生成不冲突的 id（base-2、base-3 …）。"""
    candidate = base_id
    index = 2
    while registry.path_of(candidate) is not None:
        candidate = f"{base_id}-{index}"
        index += 1
    return candidate


def _write_allowed(args: Any) -> bool:
    """写入门槛：--dry-run 永远只预览；非 TTY 必须 --assume-yes 才允许落盘。"""
    if bool(getattr(args, "dry_run", False)):
        return False
    if _is_tty():
        return True
    return bool(getattr(args, "assume_yes", False))


def _split_csv(value: Any) -> list[str]:
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


DUPLICATE_POLICIES = ("merge", "new", "skip")


def _decide_duplicate(
    registry: Registry,
    incoming: DashboardRecord,
    url: str,
    policy: str,
    *,
    interactive: bool,
) -> str:
    """锁外征询处置策略（仅建议）；锁内会再次复核。

    返回 ``merge`` / ``new`` / ``skip`` / ``""``（未决，交由锁内安全默认）。
    """
    if policy:
        return policy
    if not interactive:
        return ""
    by_url, by_fp = registry.find_duplicates(
        url, incoming.name, incoming.metrics, incoming.business_objects
    )
    target = by_url or by_fp
    if target is None:
        return ""
    reason = "URL 归一化后相同" if by_url else "标题+指标+业务对象指纹相同"
    return _confirm_duplicate(target, incoming, reason, assume_yes=False)


def _policy_decision(
    policy: str,
    by_url: DashboardRecord | None,
    by_fp: DashboardRecord | None,
) -> str:
    """锁内最终决策：URL 命中视为同一看板；指纹命中必须显式指定才合并。"""
    if policy:
        return policy
    if by_url is not None:
        return "merge"
    if by_fp is not None:
        return "skip"
    return "new"


def _save_draft(
    registry: Registry,
    prefilled: Any,
    url: str,
    *,
    policy: str = "",
    assume_yes: bool = False,
    commit: bool = True,
) -> Dict[str, Any]:
    """登记落盘（预览与写入走同一条计算路径）。

    - 重复决策在**单锁内**复核，锁外征询只是建议
    - ``--assume-yes`` 只授权写入，**不授权**按指纹合并
    - 预览返回最小化元数据的前后 diff，不含 URL、路径与正文口径
    """
    from iris.dashboards.registry import metadata_diff

    record = prefilled.record
    effective = _decide_duplicate(
        registry, record, url, policy,
        interactive=_is_tty() and not assume_yes and commit,
    )

    def _decide(by_url, by_fp):
        return _policy_decision(effective, by_url, by_fp)

    def _merge(target: DashboardRecord, incoming: DashboardRecord) -> None:
        _merge_prefill(target, incoming)

    result = registry.reconcile(record, url, _decide, _merge, commit=commit)
    action = result["action"]
    target = result["record"]
    dups = result.get("duplicates") or {}
    payload: Dict[str, Any] = {
        "action": action,
        "id": target.id,
        "status": target.status,
        "analysis_type": target.analysis_type,
        "analysis_type_label": analysis_type_label(target.analysis_type),
        "completeness": target.completeness(),
        "duplicates": {k: v for k, v in dups.items() if v},
        "diff": metadata_diff(result.get("before"), result.get("after")),
    }
    if not commit:
        payload["preview"] = True
        payload["before"] = result.get("before")
        payload["after"] = result.get("after")
    else:
        path = result.get("path")
        payload["path"] = str(path) if path else ""
    if action == "skipped":
        payload["suspect_duplicate"] = bool(dups.get("by_fingerprint")) and not dups.get("by_url")
        payload["hint"] = "若非重复，用 --on-duplicate=new 另建，或 --on-duplicate=merge 合并"
    return payload


def _review_analysis_type(prefilled: Any, specified: str, *, interactive: bool) -> dict[str, Any]:
    """登记确认与分类确认独立；不把机器建议写入台账。"""
    record = prefilled.record
    if specified:
        record.analysis_type = specified
        return {"source": "manual", "confirmed": True, "label": analysis_type_label(specified)}
    suggestion = getattr(prefilled, "analysis_type_suggestion", None)
    proposed, reason = suggestion or ("", "页面未提供足够明确的用途证据")
    source = "suggestion" if proposed else "none"
    if interactive:
        if proposed:
            print(f"看板类型建议：{analysis_type_label(proposed)}（{reason}）")
        else:
            print(f"未给出看板类型建议：{reason}")
        accept = "、y 接受建议" if proposed else ""
        while True:
            choice = _ask(f"看板类型 [1 常规看板、2 专题分析{accept}，回车暂不分类]: ").lower()
            if not choice:
                break
            chosen = {"1": "routine", "2": "thematic", "y": proposed}.get(choice, parse_analysis_type(choice))
            if chosen in ANALYSIS_TYPES:
                record.analysis_type = chosen
                source = "confirmed_suggestion" if choice == "y" else "manual"
                break
            print("请选择有效的类型，或回车暂不分类。")
    return {
        "source": source,
        "confirmed": bool(record.analysis_type),
        "label": analysis_type_label(record.analysis_type),
        "suggested": proposed or None,
        "suggested_label": analysis_type_label(proposed) if proposed else None,
        "reason": reason,
    }


def handle_dashboard_add(args: Any, bundle: Any, logger: Any) -> int:
    urls = _split_csv(args.url)
    batch_file = getattr(args, "batch_file", "") or ""
    if batch_file:
        try:
            text = Path(batch_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            _emit_output(
                "dashboard-add",
                {"ok": False, "error": f"读取批量文件失败: {exc}"},
                pretty=args.pretty,
            )
            return 2
        urls.extend(
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        )
    # 批内去重（同一链接重复出现只处理一次）
    seen: set[str] = set()
    unique_urls: list[str] = []
    for url in urls:
        key = normalize_url(url) or url
        if key in seen:
            continue
        seen.add(key)
        unique_urls.append(url)
    if not unique_urls:
        _emit_output(
            "dashboard-add",
            {"ok": False, "error": "缺少 --url 或 --batch-file"},
            pretty=args.pretty,
        )
        return 2

    assume_yes = bool(getattr(args, "assume_yes", False))
    policy = str(getattr(args, "on_duplicate", "") or "").strip()
    if policy and policy not in DUPLICATE_POLICIES:
        _emit_output(
            "dashboard-add",
            {"ok": False, "error": f"--on-duplicate 只能是 {'/'.join(DUPLICATE_POLICIES)}"},
            pretty=args.pretty,
        )
        return 2
    commit = _write_allowed(args)
    registry = Registry.from_bundle(bundle)
    results: list[Dict[str, Any]] = []
    for url in unique_urls:
        try:
            _, prefilled = _probe_and_build(url)
            suggestion = _apply_suggestions(
                prefilled.record,
                bundle=bundle,
                use_llm=bool(getattr(args, "llm_suggest", False)),
            )
            changes = _review_prefill(prefilled, assume_yes=assume_yes or not commit)
            classification = _review_analysis_type(
                prefilled, getattr(args, "analysis_type", None) or "",
                interactive=commit and not assume_yes and _is_tty(),
            )
            outcome = _save_draft(
                registry, prefilled, url,
                policy=policy, assume_yes=assume_yes, commit=commit,
            )
            outcome["review_changes"] = changes
            outcome["url"] = url
            outcome["review_needed"] = prefilled.record.review_needed
            outcome["provenance"] = prefilled.provenance
            outcome["gaps"] = _gap_list(prefilled.record)
            outcome["suggestions"] = suggestion
            if outcome["analysis_type"] and outcome["analysis_type"] != prefilled.record.analysis_type:
                classification = {
                    "source": "existing", "confirmed": True,
                    "label": outcome["analysis_type_label"],
                    "reason": "保留已登记类型；如需修改请使用 dashboard-fill",
                }
            outcome["classification"] = classification
        except Exception as exc:  # noqa: BLE001 - 单条失败不中断批量
            outcome = {
                "action": "failed",
                "url": url,
                "error": f"{type(exc).__name__}: {exc}",
            }
        results.append(outcome)

    payload = {
        "ok": all(item["action"] != "failed" for item in results),
        "mode": "write" if commit else "preview",
        "total": len(results),
        "created": sum(1 for item in results if item["action"] == "created"),
        "updated": sum(1 for item in results if item["action"] == "updated"),
        "skipped": sum(1 for item in results if item["action"] == "skipped"),
        "failed": sum(1 for item in results if item["action"] == "failed"),
        "items": results,
    }
    if commit:
        payload["index"] = _rebuild_overview(registry, bundle)
        payload["next"] = "台账已写入；如需被问答检索，按日常维护流程增量索引"
    else:
        payload["next"] = "预览未落盘；确认后加 --assume-yes 写入"
    logger.log("dashboard_add", {"created": payload["created"], "failed": payload["failed"]})
    _emit_output("dashboard-add", payload, pretty=args.pretty)
    return 0 if payload["ok"] else 1


#: 正文小节 → 会因此被确认的 review_needed 标记
_SECTION_REVIEW_KEYS = {
    "这个看板能回答什么": ("purpose",),
    "指标口径": ("metrics", "caliber"),
    "怎么看": (),
    "常见误读": (),
}


def _clear_review(record: DashboardRecord, keys: Any) -> None:
    """确认了某字段后，把对应的人工复核标记摘掉，避免台账永远挂着待确认。"""
    drop = set(keys)
    if drop:
        record.review_needed = [x for x in record.review_needed if x not in drop]


def _apply_fill(
    record: DashboardRecord,
    *,
    aliases: list[str],
    name: str,
    objects: list[str],
    domain: str,
    metrics: list[str],
    primary_metrics: list[str],
    status: str,
    analysis_type: str = "",
    sections: Dict[str, str],
    answers: Dict[str, Any],
) -> list[str]:
    """把显式参数与交互答案应用到记录上，返回变更字段名。"""
    changed: list[str] = []
    if name:
        record.name = name
        changed.append("name")
    if objects:
        record.business_objects = objects
        _clear_review(record, {"business_objects"})
        changed.append("business_objects")
    if aliases:
        record.aliases = aliases
        # 补了别名就不再需要人工确认该字段，否则台账会一直挂着待确认
        _clear_review(record, {"aliases"})
        changed.append("aliases")
    if metrics:
        _clear_review(record, {"metrics"})
    if primary_metrics:
        record.primary_metrics = primary_metrics
        changed.append("primary_metrics")
    for title, text in (sections or {}).items():
        if title in SECTIONS:
            record.sections[title] = text
            _clear_review(record, {*_SECTION_REVIEW_KEYS.get(title, ()), title})
        else:
            record.extra_sections[title] = text
            _clear_review(record, {title})
        changed.append(f"section:{title}")
    if domain:
        record.business_domain = domain
        changed.append("business_domain")
    if metrics:
        record.metrics = metrics
        changed.append("metrics")
    if analysis_type and record.analysis_type != analysis_type:
        record.analysis_type = analysis_type
        changed.append("analysis_type")
    if status:
        record.status = status
        changed.append("status")
    for title, value in (answers.get("sections") or {}).items():
        record.sections[title] = value
        changed.append(f"section:{title}")
    caliber = (answers.get("caliber") or "").strip()
    if caliber:
        body = (record.sections.get("指标口径") or "").strip()
        record.sections["指标口径"] = (body + "\n" + caliber).strip()
        changed.append("指标口径")
    if answers.get("drop_review"):
        record.review_needed = []
        changed.append("review_needed")
    return changed


def _collect_interactive(record: DashboardRecord) -> Dict[str, Any]:
    """在锁外收集交互输入，避免持锁等待用户。"""
    answers: Dict[str, Any] = {"sections": {}, "caliber": "", "drop_review": False}
    if not _is_tty():
        return answers
    for title in SECTIONS:
        current = (record.sections.get(title) or "").strip()
        if current and current != "TODO":
            continue
        value = _ask(f"{title}（回车跳过）: ")
        if value:
            answers["sections"][title] = value
    caliber_lines: list[str] = []
    for metric in record.metrics:
        text = _ask(f"指标「{metric}」口径（回车跳过）: ")
        if text:
            caliber_lines.append(f"- **{metric}**：{text}")
    answers["caliber"] = "\n".join(caliber_lines)
    if record.review_needed:
        keep = _ask(f"仍有待确认项 {record.review_needed}，保留？(Y/n) ", "y")
        answers["drop_review"] = keep.lower() == "n"
    return answers


def handle_dashboard_fill(args: Any, bundle: Any, logger: Any) -> int:
    """补全台账。显式参数（--aliases/--domain/--metrics/--status）优先，可完全非交互。

    预览与写入共用同一条计算路径：先深拷贝出 candidate 应用变更并校验，
    校验通过才在锁内写回，因此 `--dry-run` 的结果与实际写入必然一致。
    """
    import copy

    from iris.dashboards.models import STATUSES

    registry = Registry.from_bundle(bundle)
    target = getattr(args, "dash_id", "") or args.subject or args.url
    if not target:
        _emit_output(
            "dashboard-fill",
            {"ok": False, "error": "缺少 --dash-id（或文件名 / 中文名）"},
            pretty=args.pretty,
        )
        return 2

    aliases = _split_csv(getattr(args, "aliases", ""))
    name = str(getattr(args, "dash_name", "") or "").strip()
    objects = _split_csv(getattr(args, "business_objects", ""))
    domain = str(getattr(args, "domain", "") or "").strip()
    metrics = _split_csv(getattr(args, "metrics", ""))
    primary_metrics = _split_csv(getattr(args, "primary_metrics", ""))
    status = str(getattr(args, "status", "") or "").strip()
    sections: Dict[str, str] = {}
    for raw in getattr(args, "section", None) or []:
        title, sep, text = str(raw).partition("=")
        if not sep or not title.strip() or not text.strip():
            _emit_output(
                "dashboard-fill",
                {"ok": False, "error": f"--section 需要「标题=内容」格式: {raw!r}"},
                pretty=args.pretty,
            )
            return 2
        sections[title.strip()] = text.strip()
    if status and status not in STATUSES:
        _emit_output(
            "dashboard-fill",
            {"ok": False, "error": f"status 非法: {status}（可选 {'/'.join(STATUSES)}）"},
            pretty=args.pretty,
        )
        return 2

    analysis_type = getattr(args, "analysis_type", None) or ""
    classification_only = bool(analysis_type) and not any((
        aliases, name, objects, domain, metrics, primary_metrics, status, sections,
    ))
    explicit = bool(
        aliases or name or objects or domain or metrics or primary_metrics
        or status or sections or analysis_type
    )
    commit = _write_allowed(args)
    base = registry.resolve(target)
    answers = {} if (explicit or not commit) else _collect_interactive(base)

    candidate = copy.deepcopy(base)
    changed = _apply_fill(
        candidate, aliases=aliases, name=name, objects=objects, domain=domain,
        metrics=metrics, primary_metrics=primary_metrics, status=status,
        sections=sections, answers=answers, analysis_type=analysis_type,
    )
    auto_active = False
    # 只要用户没有显式指定 status，补齐到 active 级完整即自动转正
    if (
        not status and not classification_only
        and candidate.status == STATUS_DRAFT
        and not candidate.active_problems()
        and not candidate.review_needed
    ):
        candidate.status = STATUS_ACTIVE
        changed.append("status")
        auto_active = True
    problems = candidate.validate()

    record = candidate
    if commit and not problems:
        def _mutate(rec: DashboardRecord) -> None:
            _apply_fill(
                rec, aliases=aliases, name=name, objects=objects, domain=domain,
                metrics=metrics, primary_metrics=primary_metrics, status=status,
                sections=sections, answers=answers, analysis_type=analysis_type,
            )
            if (not status and not classification_only and rec.status == STATUS_DRAFT
                    and not rec.active_problems() and not rec.review_needed):
                rec.status = STATUS_ACTIVE

        record = registry.update(target, _mutate, touch_verified=not classification_only)
    path = registry.path_of(record.id)
    payload = {
        "ok": not problems,
        "mode": "write" if (commit and not problems) else "preview",
        "id": record.id,
        "path": str(path) if path else "",
        "status": record.status,
        "changed": changed,
        "auto_activated": auto_active,
        "analysis_type": record.analysis_type,
        "analysis_type_label": analysis_type_label(record.analysis_type),
        "gaps": _gap_list(record),
        "problems": problems,
        "completeness": record.completeness(),
    }
    if not problems and commit:
        payload["index"] = _rebuild_overview(registry, bundle)
    else:
        payload["next"] = "确认无误后加 --assume-yes 写入"
    logger.log("dashboard_fill", {"id": record.id, "changed": len(changed)})
    _emit_output("dashboard-fill", payload, pretty=args.pretty)
    return 0 if not problems else 1


def handle_dashboard_list(args: Any, bundle: Any, logger: Any) -> int:
    registry = Registry.from_bundle(bundle)
    records = registry.load()
    needs = bool(getattr(args, "needs_attention", False))
    items: list[Dict[str, Any]] = []
    analysis_type = getattr(args, "analysis_type", None)
    for record in records:
        if analysis_type and record.analysis_type != analysis_type:
            continue
        gaps = _gap_list(record)
        if needs and not (gaps or record.needs_review() or record.status != STATUS_ACTIVE):
            continue
        items.append(
            {
                "id": record.id,
                "name": record.name,
                "platform": record.platform,
                "status": record.status,
                "completeness": record.completeness(),
                "metrics": len(record.metrics),
                "analysis_type": record.analysis_type,
                "analysis_type_label": analysis_type_label(record.analysis_type),
                "data_as_of": record.data_as_of,
                "last_verified": record.last_verified,
                "gaps": gaps,
                "review_needed": record.review_needed,
            }
        )
    payload = {"ok": True, "total": len(items), "items": items}
    logger.log("dashboard_list", {"total": len(items)})
    _emit_output("dashboard-list", payload, pretty=args.pretty)
    return 0


_BROWSER_ADAPTERS = frozenset({"miaoda", "zloop", "browser"})
_MISSING_PAGE_HINTS = ("404", "not found", "页面不存在", "找不到", "无权限", "403 forbidden")
_MIN_READABLE_CHARS = 80


def _deep_verdict(captured: Any) -> tuple[str, str]:
    """判定 deep 探测结果：``ok`` / ``login`` / ``missing`` / ``error``。

    只有真正看到有内容的页面才算 ok——空白页、404、无权限页通常也有正文，
    不能据此把台账标成「可读」。
    """
    if getattr(captured, "login_wall", False):
        return "login", "需要登录（运行 iris browser-login）"
    error = getattr(captured, "error", "") or ""
    if error:
        return "error", f"抓取失败: {error}"
    text = (getattr(captured, "text", "") or "").strip()
    title = (getattr(captured, "title", "") or "").strip()
    if len(text) < _MIN_READABLE_CHARS:
        return "missing", f"页面内容为空或过短（{len(text)} 字），疑似未渲染/已删除"
    head = f"{title} {text[:200]}".lower()
    for hint in _MISSING_PAGE_HINTS:
        if hint in head:
            return "missing", f"页面疑似 404/无权限（命中「{hint}」）"
    return "ok", ""


def _check_one(
    record: DashboardRecord, *, deep: bool
) -> tuple[list[str], list[str], list[str]]:
    """返回 (问题, 可自动修复项, 提示)。

    两条保守约束：
    - 核查间隔只作提示，**绝不**自动标 stale（未知频率同样不标）；
    - 只有浏览器型适配器、且页面确有内容时，才允许回填 ``access_readable:true``；
      手动维护的台账不会被自动改写。
    """
    problems: list[str] = []
    fixes: list[str] = []
    notes: list[str] = []
    problems.extend(record.validate())

    if record.update_frequency and record.update_frequency not in FREQUENCIES:
        problems.append(f"未知更新频率: {record.update_frequency}")
    if record.last_verified:
        try:
            last = datetime.strptime(record.last_verified, "%Y-%m-%d")
            age = (datetime.now() - last).days
            if age > 180:
                notes.append(f"已 {age} 天未体检（仅提示，不影响可用性）")
        except ValueError:
            problems.append(f"last_verified 格式非法: {record.last_verified}")

    if not deep:
        return problems, fixes, notes
    if record.access_adapter not in _BROWSER_ADAPTERS:
        notes.append(f"适配器为 {record.access_adapter or 'manual'}，跳过页面探测")
        return problems, fixes, notes

    from iris.dashboards.browser import probe as browser_probe

    captured = browser_probe(record.url)
    verdict, detail = _deep_verdict(captured)
    if verdict == "login":
        problems.append(detail)
        fixes.append("access_readable:false")
    elif verdict in ("missing", "error"):
        problems.append(detail)
        # 只有历史上确实可读时才降级，避免把「从未读成功」写成 false
        if record.access_readable == "true":
            fixes.append("access_readable:false")
    else:
        fixes.append("access_readable:true")
        if not record.data_as_of:
            from iris.dashboards.adapters import _data_as_of

            captured_value = _data_as_of(getattr(captured, "text", "") or "")
            if captured_value:
                problems.append(f"可回填 data_as_of={captured_value}")
                fixes.append(f"data_as_of:{captured_value}")
    return problems, fixes, notes


def handle_dashboard_check(args: Any, bundle: Any, logger: Any) -> int:
    registry = Registry.from_bundle(bundle)
    target = getattr(args, "dash_id", "") or args.subject or args.url
    records = [registry.resolve(target)] if target else registry.load()
    deep = bool(getattr(args, "deep", False))
    want_fix = bool(getattr(args, "fix", False))
    apply_fix = want_fix and _write_allowed(args)

    registry.entries()  # 触发扫描：填充无法解析清单
    unreadable = registry.unreadable_entries()
    duplicate_ids = registry.duplicate_ids()
    symlinks = registry.symlinked_entries()
    ambiguous = bool(unreadable or duplicate_ids or symlinks)
    warnings = _audit_outbound(bundle)

    fingerprints: Dict[str, str] = {}
    items: list[Dict[str, Any]] = []
    for record in records:
        problems, fixes, notes = _check_one(record, deep=deep)
        if record.id in duplicate_ids:
            problems.append(f"id 重复：{len(duplicate_ids[record.id])} 个文件共用")
        if record.fingerprint:
            other = fingerprints.get(record.fingerprint)
            if other:
                problems.append(f"与 {other} 内容指纹重复")
            else:
                fingerprints[record.fingerprint] = record.id

        applied = False
        blocked_reason = ""
        if apply_fix and fixes:
            if ambiguous:
                blocked_reason = "存在无法解析/重复/符号链接台账，拒绝写入歧义数据"
            elif record.id in duplicate_ids:
                blocked_reason = "该 id 对应多个文件，先人工清理"
            else:
                try:
                    from functools import partial

                    registry.update(
                        record.id,
                        partial(_apply_fixes, fixes=fixes),
                        touch_verified=True,
                    )
                    applied = True
                except Exception as exc:  # noqa: BLE001 - 修复失败要报告而不是崩
                    blocked_reason = f"修复失败: {type(exc).__name__}"

        item: Dict[str, Any] = {
            "id": record.id,
            "name": record.name,
            "problems": problems,
            "fixes": fixes,
            "fixes_applied": applied,
            "notes": notes,
            "complete": not problems,
        }
        if want_fix and not applied and fixes:
            item["fixes_pending"] = True
        if blocked_reason:
            item["fix_blocked"] = blocked_reason
            item["complete"] = False
        items.append(item)

    with_issues = sum(1 for item in items if not item["complete"])
    ok = with_issues == 0 and not ambiguous and not warnings
    payload = {
        "ok": ok,
        "mode": "write" if apply_fix else "read",
        "outbound_warnings": warnings,
        "skipped_symlinks": [p.name for p in symlinks],
        "unreadable_entries": [
            {"file": p.name, "reason": reason} for p, reason in unreadable
        ],
        "duplicate_ids": sorted(duplicate_ids),
        "ambiguous": ambiguous,
        "checked": len(items),
        "with_issues": with_issues,
        "items": items,
    }
    if want_fix and not apply_fix:
        payload["next"] = "确认后加 --assume-yes 应用安全回填"
    if apply_fix and not ambiguous:
        payload["index"] = _rebuild_overview(registry, bundle)
    logger.log("dashboard_check", {"checked": len(items), "ok": ok})
    _emit_output("dashboard-check", payload, pretty=args.pretty)
    return 0 if ok else 1


def _audit_outbound(bundle: Any) -> list[str]:
    """外发面审计：确认台账目录不会被同步到飞书或随 git 远端外泄。

    直接读 ``<bundle.root>/config/source_sync.json``（而非全局项目根）；
    同时覆盖嵌套路径（``10-看板台账/子目录``）与非对象配置。
    """
    import json

    warnings: list[str] = []
    configured_root = getattr(bundle, "root", None)
    config_root = Path(configured_root) if configured_root else None
    if config_root is None:
        from iris.utils.paths import get_project_root

        config_root = get_project_root()

    candidate = config_root / "config" / "source_sync.json"
    if not candidate.is_file():
        candidate = candidate.with_suffix(".json.example")
    policy: Any = {}
    try:
        policy = json.loads(candidate.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - 配置缺失/损坏不应阻断核查
        warnings.append(f"无法读取 source_sync 配置: {type(exc).__name__}")
    if not isinstance(policy, dict):
        warnings.append("source_sync 配置不是对象，无法审计")
        policy = {}

    def _covers(items: Any) -> bool:
        """条目等于台账目录，或位于其下（子目录同样会被同步出去）。"""
        if not isinstance(items, list):
            return False
        prefix = f"{REGISTRY_DIR_NAME}/"
        for item in items:
            entry = str(item).rstrip("/")
            if entry == REGISTRY_DIR_NAME or entry.startswith(prefix):
                return True
        return False

    allowlist = policy.get("allowlist")
    denylist = policy.get("denylist")
    if _covers(allowlist):
        warnings.append(f"source_sync allowlist 覆盖了 {REGISTRY_DIR_NAME}")
    if not _covers(denylist):
        warnings.append(f"source_sync denylist 未覆盖 {REGISTRY_DIR_NAME}")

    try:
        from iris.utils.paths import resolve_source_root

        source_root = resolve_source_root(bundle)
        if source_root is not None:
            for parent in (source_root, *source_root.parents):
                if (parent / ".git").exists():
                    warnings.append(f"SOURCE 位于 git 工作树内：{parent}")
                    break
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"git 工作树检查失败: {type(exc).__name__}")
    return warnings


def _apply_fixes(record: DashboardRecord, fixes: list[str]) -> None:
    for fix in fixes:
        if fix == "access_readable:true":
            record.access_readable = "true"
        elif fix == "access_readable:false":
            record.access_readable = "false"
        elif fix.startswith("data_as_of:"):
            record.data_as_of = fix.split(":", 1)[1]
    record.last_verified = _today()


def _rebuild_overview(registry: Registry, bundle: Any) -> str:
    """写操作后重建索引；失败不阻断主操作。"""
    try:
        from iris.dashboards.overview import write_overview

        written = write_overview(registry, bundle)
        return str(written) if written else "unchanged"
    except Exception as exc:  # noqa: BLE001 - 索引失败不影响台账本身
        return f"failed: {type(exc).__name__}"


def handle_dashboard_overview(args: Any, bundle: Any, logger: Any) -> int:
    from iris.dashboards.overview import write_overview

    registry = Registry.from_bundle(bundle)
    written = write_overview(registry, bundle)
    records = [r for r in registry.load() if r.status != STATUS_DEAD]
    payload = {
        "ok": True,
        "path": str(written) if written else "unchanged",
        "count": len(records),
    }
    logger.log("dashboard_overview", {"count": len(records)})
    _emit_output("dashboard-overview", payload, pretty=args.pretty)
    return 0


def handle_dashboard_archive(args: Any, bundle: Any, logger: Any) -> int:
    registry = Registry.from_bundle(bundle)
    target = getattr(args, "dash_id", "") or args.subject or args.url
    if not target:
        _emit_output(
            "dashboard-archive",
            {"ok": False, "error": "缺少 --dash-id（或文件名 / 中文名）"},
            pretty=args.pretty,
        )
        return 2
    commit = _write_allowed(args)
    record = registry.resolve(target)
    if not commit:
        payload = {
            "ok": True,
            "mode": "preview",
            "id": record.id,
            "status": record.status,
            "would_status": STATUS_DEAD,
            "next": "确认后加 --assume-yes 执行停用",
        }
        _emit_output("dashboard-archive", payload, pretty=args.pretty)
        return 0
    def _mark_dead(rec: DashboardRecord) -> None:
        rec.status = STATUS_DEAD

    registry.update(target, _mark_dead)
    path = registry.path_of(record.id)
    payload = {
        "ok": True,
        "mode": "write",
        "id": record.id,
        "path": str(path) if path else "",
        "status": STATUS_DEAD,
    }
    payload["index"] = _rebuild_overview(registry, bundle)
    logger.log("dashboard_archive", {"id": record.id})
    _emit_output("dashboard-archive", payload, pretty=args.pretty)
    return 0


def handle_browser_login(args: Any, bundle: Any, logger: Any) -> int:
    from iris.dashboards.browser import (
        PURPOSE_DEVICE,
        BrowserUnavailable,
        OriginNotAllowed,
        device_code_from_text,
        ensure_allowed_url,
        is_allowed_url,
        redact_url,
        wait_for_login,
    )

    platform = (getattr(args, "platform", "") or "").strip().lower()
    url = args.url or _default_login_url(platform)
    if not url:
        hint = (
            "需要 --url，或先配置 IRIS_DASHBOARD_LOGIN_URLS（形如 "
            "'name=https://host/path'，分号分隔）后配合 --platform"
        )
        _emit_output(
            "browser-login", {"ok": False, "error": hint}, pretty=args.pretty
        )
        return 2
    try:
        ensure_allowed_url(url)
    except OriginNotAllowed as exc:
        _emit_output(
            "browser-login",
            {
                "ok": False,
                "error": f"origin_not_allowed: {exc}",
                "hint": "把该主机加入 IRIS_DASHBOARD_ALLOWED_HOSTS 后再试",
            },
            pretty=args.pretty,
        )
        return 2

    reported: dict[str, str] = {}

    def _on_code(code: str, link: str) -> None:
        reported["code"] = code
        # 授权链接只在该用途的主机获批时才对外展示，避免把未知域直接抛给用户
        if link and is_allowed_url(link, PURPOSE_DEVICE):
            reported["link"] = link
            print(f"[device-auth] 授权码 {code}，授权链接 {link}", flush=True)
            return
        reported["link"] = ""
        if link:
            print(f"[device-auth] 授权码 {code}（授权链接主机未获批，已隐去）", flush=True)
        else:
            print(f"[device-auth] 授权码 {code}", flush=True)

    try:
        captured = wait_for_login(url, on_code=_on_code)
    except BrowserUnavailable as exc:
        _emit_output(
            "browser-login", {"ok": False, "error": str(exc)}, pretty=args.pretty
        )
        return 1

    code = reported.get("code") or device_code_from_text(captured.text)[0]
    link = reported.get("link") or device_code_from_text(captured.text)[1]
    payload = {
        "ok": captured.ok,
        "url": redact_url(captured.url),
        "title": captured.title,
        "login_wall": captured.login_wall,
        "device_code": code,
        "device_link": link,
        "error": captured.error,
        "hint": "已等待登录完成；若仍为 False，请重跑并在窗口内完成扫码 / 设备授权",
    }
    logger.log("browser_login", {"ok": captured.ok})
    _emit_output("browser-login", payload, pretty=args.pretty)
    return 0 if captured.ok else 1


def _default_login_url(platform: str) -> str:
    """登录入口来自配置（IRIS_DASHBOARD_LOGIN_URLS），代码内不留具体主机。"""
    from iris.dashboards.browser import default_login_url

    return default_login_url(platform)


DASHBOARD_HANDLERS = {
    "dashboard-add": handle_dashboard_add,
    "dashboard-fill": handle_dashboard_fill,
    "dashboard-list": handle_dashboard_list,
    "dashboard-check": handle_dashboard_check,
    "dashboard-overview": handle_dashboard_overview,
    "dashboard-archive": handle_dashboard_archive,
    "browser-login": handle_browser_login,
}
