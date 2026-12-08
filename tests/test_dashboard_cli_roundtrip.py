"""Exercise the actual CLI parser/dispatch on an isolated SOURCE. No network or user config."""
import json
import os
import subprocess
import sys
from pathlib import Path

ENTRY = Path(__file__).resolve().parents[1] / 'scripts' / 'run_cli.py'


def test_manual_ledger_lifecycle_via_cli(tmp_path, minimal_app_config, minimal_llm_config, minimal_data_source_config):
    cfg = tmp_path / 'config'
    cfg.mkdir()
    source = tmp_path / 'source'
    source.mkdir()
    minimal_data_source_config['sources']['test_source']['path'] = str(source)
    for name, data in [('app', minimal_app_config), ('llm', minimal_llm_config), ('data_source', minimal_data_source_config)]:
        (cfg / f'{name}.json').write_text(json.dumps(data, ensure_ascii=False))
    (tmp_path / 'pyproject.toml').touch()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('IRIS_', 'DEEPSEEK_', 'BAILIAN_', 'LARK_'))}
    env.update(IRIS_PROJECT_ROOT=str(tmp_path), TEST_API_KEY='synthetic', IRIS_DATA_DIR=str(tmp_path / 'data'),
               IRIS_OUTPUT_DIR=str(tmp_path / 'output'), IRIS_MEMORY_DIR=str(tmp_path / 'memory'))

    def cli(command, *args):
        result = subprocess.run([sys.executable, str(ENTRY), command, '--project-root', str(tmp_path), *args],
                                cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20, check=True)
        return json.loads(result.stdout)

    url = 'https://demo.example.test/reports/sample'
    assert cli('dashboard-add', '--url', url)['mode'] == 'preview'
    assert not list(source.rglob('*.md'))
    added = cli('dashboard-add', '--url', url, '--assume-yes', '--analysis-type', '专题分析')
    assert added['items'][0]['classification']['source'] == 'manual'
    assert added['items'][0]['analysis_type'] == 'thematic'
    board_id = added['items'][0]['id']
    assert added['created'] == 1
    assert cli('dashboard-add', '--url', url, '--assume-yes')['updated'] == 1
    assert cli('dashboard-list')['total'] == 1
    assert cli('dashboard-fill', '--dash-id', board_id, '--aliases', '样本看板', '--domain', '演示', '--assume-yes')['ok']
    index = source / '10-看板台账' / '_DASHBOARD_INDEX.md'
    assert cli('dashboard-list', '--analysis-type', '常规看板')['total'] == 0
    assert cli('dashboard-list', '--analysis-type', '专题分析')['items'][0]['analysis_type_label'] == '专题分析'
    assert cli('dashboard-fill', '--dash-id', board_id, '--analysis-type', 'routine')['mode'] == 'preview'
    assert cli('dashboard-fill', '--dash-id', board_id, '--analysis-type', 'routine', '--assume-yes')['status'] == 'draft'
    assert cli('dashboard-list', '--analysis-type', '专题分析')['total'] == 0
    assert '看板类型' in index.read_text() and '常规看板' in index.read_text()
    before = index.stat().st_mtime_ns
    assert cli('dashboard-overview')['ok'] and index.stat().st_mtime_ns == before
    assert '演示' in index.read_text()
    assert cli('dashboard-archive', '--dash-id', board_id)['mode'] == 'preview'
    assert cli('dashboard-archive', '--dash-id', board_id, '--assume-yes')['status'] == 'dead'
    assert '已停用' in index.read_text()
