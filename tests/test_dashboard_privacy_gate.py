"""Exercise the privacy gate with synthetic (not tenant) data and a disposable repo."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

CHECK = Path(__file__).resolve().parents[1] / 'scripts' / 'check_dashboard_privacy.py'


def test_staged_blob_is_checked_not_just_worktree(tmp_path):
    def run(*args):
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True)

    assert run('git', 'init', '-q').returncode == 0
    doc = tmp_path / 'guide.md'
    token = 'app_' + 'a' * 14
    doc.write_text('https://space.example.test/app/' + token)
    assert run('git', 'add', 'guide.md').returncode == 0
    doc.write_text('safe guide')
    checked = run(sys.executable, str(CHECK))
    assert checked.returncode == 1 and 'index: guide.md' in checked.stdout and token not in checked.stdout
    assert run('git', 'add', 'guide.md').returncode == 0
    assert run(sys.executable, str(CHECK), '--worktree').returncode == 0
    leak = tmp_path / 'SOURCE' / '10-看板台账' / 'example.md'
    leak.parent.mkdir(parents=True)
    leak.write_text('test')
    assert run(sys.executable, str(CHECK), '--worktree').returncode == 1
