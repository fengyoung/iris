"""Mac CLI boundary for the optional SOURCE sync; no implicit authorization."""
from __future__ import annotations

import sys
import time
from argparse import ArgumentParser, Namespace
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from iris.app.cli.helpers import _emit_output
from iris.config.loader import ConfigError
from iris.source_sync.config import SyncConfig, load_sync_config, validate_relative
from iris.taskpanel.reporter import TaskReporter
from iris.utils.paths import get_project_root


def add_sync_options(parser: ArgumentParser) -> None:
    parser.add_argument("--apply", action="store_true", help="source-sync 应用更改（默认只预览）")
    parser.add_argument("--watch", action="store_true", help="source-sync 持续追平（需手动铺设并加 --apply）")
    parser.add_argument("--no-bootstrap", action="store_true", help="source-sync 禁止首次铺设，用于自动追平")
    resolution = parser.add_mutually_exclusive_group()
    resolution.add_argument('--homepage-only', action='store_true', help='只盘点/刷新已配置的首页，不同步文档')
    resolution.add_argument("--migrate-import", metavar="PATH", help="规范化一篇已拉回的本地文档（默认预览）")
    resolution.add_argument("--resolve-local", metavar="PATH", help="source-sync 使用该冲突文档的本地版本，需 --apply")
    resolution.add_argument("--resolve-remote", metavar="PATH", help="source-sync 使用该冲突文档的飞书版本，需 --apply")


def build_sync_parser() -> ArgumentParser:
    parser = ArgumentParser(description="Iris SOURCE ↔ 飞书（默认不写入）", allow_abbrev=False)
    parser.add_argument("command", choices=["source-sync"])
    parser.add_argument("--project-root", default=str(get_project_root()))
    parser.add_argument("--call-source", choices=["cli", "skill"], default="cli")
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="显式请求只读预览")
    parser.add_argument("--poll-interval", type=int, default=300, help="轮次之间的秒数（默认 300，最少 30）")
    add_sync_options(parser)
    return parser


def _validate(args: Namespace, cfg: SyncConfig) -> None:
    if args.watch and args.homepage_only:
        raise ConfigError('首页单次维护不可与 --watch 合用')
    if args.apply and args.dry_run:
        raise ConfigError("--apply 与 --dry-run 互斥")
    if args.watch and (not args.apply or args.poll_interval < 30):
        raise ConfigError("--watch 需要 --apply 且 --poll-interval 不得低于 30 秒")
    if args.migrate_import is not None:
        rel = validate_relative(args.migrate_import)
        if args.watch or not rel.lower().endswith(".md") or not any(rel.startswith(p + "/") for p in cfg.allowlist):
            raise ConfigError("迁移仅限白名单内的单篇 Markdown，不允许 --watch")
    if args.resolve_local is not None or args.resolve_remote is not None:
        if not args.apply or args.watch:
            raise ConfigError("冲突处理需要单次 --apply，不允许 --watch")
        rel = validate_relative(args.resolve_local if args.resolve_local is not None else args.resolve_remote)
        if not rel.lower().endswith(".md") or not any(rel.startswith(p + "/") for p in cfg.allowlist):
            raise ConfigError("冲突处理仅限白名单内一篇 .md 的 SOURCE 相对路径")


def _run_pass(cfg: SyncConfig, args: Namespace) -> dict[str, Any]:
    from iris.source_sync.engine import run_sync

    if args.homepage_only:
        return run_sync(cfg, apply=args.apply, homepage_only=True)
    if args.migrate_import:
        return run_sync(cfg, apply=args.apply, migrate_import=args.migrate_import)
    return run_sync(cfg, apply=args.apply, resolve_local=args.resolve_local,
                    resolve_remote=args.resolve_remote, allow_bootstrap=not (args.watch or args.no_bootstrap))


def handle_source_sync(args: Namespace, bundle: Any, logger: Any) -> int:
    root = Path(args.project_root).resolve()
    initial = load_sync_config(root)
    _validate(args, initial)
    if not initial.enabled:
        _emit_output(args.command, {"mode": "disabled", "apply": False,
                                    "allowlist": initial.allowlist, "items": [], "counts": {}}, pretty=args.pretty)
        return 1 if args.apply else 0
    try:
        while True:
            if load_sync_config(root) != initial:
                raise ConfigError("同步配置已改变；停止运行，请重新预览")
            # Preview does not even register a taskpanel history entry. For a watch,
            # report each actual pass rather than leaving a sleeping task running.
            manager = TaskReporter(args.command, data_root=root / "data") if args.apply else nullcontext()
            with manager as task:
                report = _run_pass(initial, args)
                home = report.get('homepage', {})
                failed = bool(report['counts'].get('error') or home.get('status') == 'error' or home.get('inventory_error'))
                if failed and task:
                    task.mark_failed("部分同步项失败，见本轮 CLI 输出")
            _emit_output(args.command, report, pretty=args.pretty)
            sys.stdout.flush()
            if not args.watch:
                return int(failed)
            time.sleep(args.poll_interval)
    except KeyboardInterrupt:
        return 130
