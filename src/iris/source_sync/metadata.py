"""Local archive naming and non-destructive import frontmatter."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from iris.core.frontmatter import build_frontmatter
from iris.feishu._shared import extract_date, sanitize_title
from iris.source_sync.codec_local import split_front

_TZ = ZoneInfo('Asia/Shanghai')
_KEY = re.compile(r'^(?:([\w-]+)|[\'\"]([\w-]+)[\'\"]):')


@dataclass(frozen=True)
class FeishuMetadata:
    title: str
    source_url: str = ''
    created_at: str = ''
    author: str = ''


def _date(value: str) -> str:
    if not value:
        return ''
    try:
        if re.fullmatch(r'[0-9]{9,11}', value):
            return datetime.fromtimestamp(int(value), _TZ).strftime('%Y%m%d')
        moment = datetime.fromisoformat(value)
        return (moment.astimezone(_TZ) if moment.tzinfo else moment).strftime('%Y%m%d')
    except (ValueError, OverflowError, OSError):
        if re.fullmatch(r'[0-9]{8}', value):
            return extract_date(value)
        return ''


def source_filename(meta: FeishuMetadata, *, fallback_date: date | None = None) -> str:
    """Use the established date-title[-fromauthor] format within FS byte limits."""
    created = _date(meta.created_at) or (fallback_date or datetime.now(_TZ).date()).strftime('%Y%m%d')
    title = _file_part(meta.title, 60)
    author = _file_part(meta.author, 60) if meta.author.strip() else ''
    suffix = '-from' + author if author else ''
    # Leave room for the prefix, extension and decomposed Unicode on macOS.
    while len((f'{created}-{title}{suffix}.md').encode()) > 240:
        if len(author) > len(title):
            author = author[:-1].rstrip('-')
            suffix = '-from' + author if author else ''
        else:
            title = title[:-1].rstrip('-')
    return f'{created}-{title}{suffix}.md'


def _file_part(value: str, max_len: int) -> str:
    return sanitize_title(re.sub(r'[\x00-\x1f\x7f]', ' ', value), max_len=max_len)


def _field_key(line: str) -> str:
    match = _KEY.match(line)
    return (match[1] or match[2]) if match else ''


def _expected_lines(values: Mapping[str, str]) -> dict[str, str]:
    return {key: build_frontmatter({key: value}).splitlines()[1] for key, value in values.items()
            if value and '\n' not in value and '\r' not in value and _KEY.fullmatch(key + ':')}


def add_import_metadata(markdown: str, meta: FeishuMetadata) -> tuple[str, dict[str, str]]:
    """Preserve original YAML and body byte-for-byte; track only our additions."""
    front, body = split_front(markdown)
    parts = front.split('\n')
    keys = {_field_key(line) for line in parts[1:-1]}
    proposed = {
        'title': meta.title,
        'date': _date(meta.created_at),
        'type': '飞书文档',
        'author': meta.author,
        'source_url': meta.source_url,
    }
    if proposed['date']:
        d = proposed['date']
        proposed['date'] = f'{d[:4]}-{d[4:6]}-{d[6:8]}'
    # A remote title is metadata, not trusted YAML or a new field delimiter.
    injected = {k: v.strip() for k, v in proposed.items() if k not in keys and v.strip()
                and not re.search(r'[\x00-\x1f\x7f]', v)}
    if not injected:
        return markdown, {}
    lines = list(_expected_lines(injected).values())
    if front:
        return '\n'.join([parts[0], *lines, *parts[1:]]) + '\n' + body, injected
    return '\n'.join(['---', *lines, '---']) + '\n' + markdown, injected


def strip_import_metadata(markdown: str, injected: Mapping[str, str]) -> str:
    """Remove exactly the generated key/value lines; retain edits and YAML structure."""
    front, body = split_front(markdown)
    if not front or not injected:
        return markdown
    parts = front.split('\n')
    lines = parts[1:-1]
    counts = Counter(_field_key(line) for line in lines)
    expected = _expected_lines(injected)
    kept = []
    for index, line in enumerate(lines):
        key = _field_key(line)
        nested = index + 1 < len(lines) and lines[index + 1].startswith((' ', '\t', '- '))
        if counts[key] != 1 or expected.get(key) != line or nested:
            kept.append(line)
    if not kept:
        return body
    return '\n'.join([parts[0], *kept, parts[-1]]) + '\n' + body
