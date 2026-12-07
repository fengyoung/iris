"""Reject identifiable private dashboard artifacts in Git blobs, without echoing values.

Default checks the index (including files force-added past .gitignore); --worktree
also checks trackable working copies, including untracked documents. Not a general
DLP classifier: prose and screenshots still need human review.
"""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path, PurePosixPath

_UUID = rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_RULES = {
    'share URL': re.compile(rb'https?://[^\s/?<>]+/drive/shares/' + _UUID, re.I),
    'app deep link': re.compile(rb'https?://[^\s/?<>]+/app/app_[a-z0-9]{10,}', re.I),
    'device authorization': re.compile(rb'(?:user_code=|DEVICE_CODE=)[a-z\d]{4}-[a-z\d]{4}\b', re.I),
    'live dashboard id': re.compile(rb'(?:miaoda-app_?[a-z\d]{10,}|zloop-' + _UUID + rb')', re.I),
    'dashboard frontmatter': re.compile(rb'\A(?:\xef\xbb\xbf)?---\r?\n(?:(?!---)[^\n]*\n){0,80}?type:\s*' + '看板台账'.encode() + rb'\s*\r?\n'),
}
_PRIVATE_PARTS = {'10-看板台账', 'browser-profile'}


def risks(name: str, content: bytes) -> set[str]:
    path = PurePosixPath(name)
    found = set()
    if _PRIVATE_PARTS.intersection(path.parts) or path.name in {'_DASHBOARD_INDEX.md', 'storageState.json', 'storage-state.json'}:
        found.add('private artifact path')
    if name.startswith(('data/spike/', 'data/dashboards/')):
        found.add('private runtime path')
    if re.fullmatch(r'20\d\d年.*讨论稿\.md', path.name):
        found.add('internal working draft')
    if b'\0' not in content[:8192]:
        found.update(label for label, rule in _RULES.items() if rule.search(content))
    return found


def git(*args: str) -> bytes:
    return subprocess.check_output(['git', *args])


def check(worktree: bool) -> int:
    # Read staged objects by SHA, not filenames. Never follow a filesystem symlink.
    entries = git('ls-files', '--stage', '-z').split(b'\0')
    failures = 0
    blobs = [(parts[1], raw) for entry in filter(None, entries)
             for header, raw in [entry.split(b'\t', 1)] for parts in [header.split()]
             if parts[0] != b'160000']
    with subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        assert proc.stdin is not None and proc.stdout is not None
        for sha, raw in blobs:
            proc.stdin.write(sha + b'\n')
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[:2] != [sha, b'blob']:
                raise ValueError('Git index blob unavailable; refusing to pass.')
            content = proc.stdout.read(int(header[2]))
            if proc.stdout.read(1) != b'\n':
                raise ValueError('Incomplete Git object; refusing to pass.')
            found = risks(raw.decode(errors='replace'), content)
            if found:
                print(f'index: {raw.decode(errors="replace")}: {", ".join(sorted(found))}')
                failures += 1
        proc.stdin.close()
        if proc.wait() != 0:
            raise ValueError('Unable to scan Git index.')
    if worktree:
        raw_paths = git('ls-files', '-m', '-o', '--exclude-standard', '-z').split(b'\0')
        for raw in filter(None, raw_paths):
            name = raw.decode()
            path = Path(name)
            if path.is_symlink() or not path.is_file():
                continue
            found = risks(name, path.read_bytes())
            if found:
                print(f'worktree: {name}: {", ".join(sorted(found))}')
                failures += 1
    print(f'Dashboard privacy check: {failures} flagged file(s).')
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worktree', action='store_true')
    raise SystemExit(check(parser.parse_args().worktree))
