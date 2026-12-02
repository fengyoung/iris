"""Post-sync homepage refresh. Call under the sync manifest's FileLock."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from iris.core.exceptions import IrisValueError

from .config import SyncConfig


def now() -> datetime:
    return datetime.now(ZoneInfo('Asia/Shanghai')).replace(microsecond=0)


def sync_summary(report: dict, state: dict, completed: datetime, direction: str) -> dict:
    counts = report['counts']
    pending = set(state.get('pending', {}))
    unresolved = pending | {i['path'] for i in report['items']
                            if i['action'] in ('error', 'conflict', 'missing')}
    # A blocked directory is reported separately; the label counts documents.
    unresolved = {p for p in unresolved if p.lower().endswith('.md')}
    skipped = counts.get('skipped', 0)
    if unresolved or skipped or counts.get('deferred'):
        outcome = '完成，有跳过或待核对项'
    elif counts and set(counts) <= {'unchanged'}:
        outcome = '完成，无变更'
    else:
        outcome = '完成'
    return dict(completed_at=completed.isoformat(), direction=direction, outcome=outcome,
                uploaded=counts.get('push', 0), pulled=counts.get('pull', 0), skipped=skipped,
                pending=len(unresolved))


def refresh(config: SyncConfig, state: dict[str, Any], *, initialize: bool = False,
            preview: bool = False) -> dict[str, Any]:
    from .home_inventory import collect_inventory
    from .home_publish import HomeRow, HomeSnapshot, publish_home

    if not config.homepage_url:
        raise IrisValueError('未配置 homepage_url')
    token = config.homepage_url.rsplit('/', 1)[1]
    saved = state.get('homepage', {})
    if saved and saved.get('url') != config.homepage_url:
        raise IrisValueError('首页身份与已登记的首页不一致，未写入')
    known = [p for p, e in state['entries'].items() if e['kind'] == 'dir']
    error = ''
    rows = None
    counted = None
    try:
        inventory = collect_inventory(config.space_id, config.allowlist, known_dirs=known,
                                      homepage_node_token=token, wiki_base_url=config.homepage_url)
        rows = [HomeRow(path=r.path + ('' if r.is_leaf else ' / 本层直属'), docs=r.documents,
                        shortcuts=r.shortcuts, url=r.url) for r in inventory]
        counted = now()
    except (RuntimeError, ValueError, OSError) as exc:
        if initialize or preview or not saved:
            raise
        error = '本轮未取得完整目录，保留上次完整统计'
        diagnostic = str(exc)
    else:
        diagnostic = ''
    summary = state.get('last_sync', {})
    completed = datetime.fromisoformat(summary['completed_at']) if summary else None
    # Unresolved documents are current state, not a historical figure: a later
    # reconciliation may have cleared an item recorded by the previous pass.
    current_pending = sum(1 for p in state.get('pending', {}) if p.lower().endswith('.md'))
    snapshot = HomeSnapshot(completed_at=completed, direction=summary.get('direction', '未知'),
                            outcome=summary.get('outcome', '暂无可验证记录'),
                            uploaded=summary.get('uploaded', 0), pulled=summary.get('pulled', 0),
                            skipped=summary.get('skipped', 0), pending=current_pending, counted_at=counted,
                            rows=rows, inventory_error=error)
    result: dict[str, Any] = {'status': 'preview'}
    if not preview:
        result = publish_home(space_id=config.space_id, home_node_token=token, allowlist=config.allowlist,
                              snapshot=snapshot, initialize=initialize, expected=saved.get('managed'))
        state['homepage'] = {'url': config.homepage_url, 'managed': result['managed']}
    return {**{k:v for k,v in result.items() if k != 'managed'},
            'completed_at': summary.get('completed_at'), 'pending': snapshot.pending,
            'counted_at': counted.isoformat() if counted else None,
            'directories': len(rows) if rows is not None else None,
            'documents': sum(r.docs for r in rows) if rows is not None else None,
            'shortcuts': sum(r.shortcuts for r in rows) if rows is not None else None,
            **({'inventory_error': diagnostic} if error else {})}
