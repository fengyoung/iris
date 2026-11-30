"""Only the CLI responder is mocked; both sync endpoints and the codec run normally."""
import json
from xml.etree import ElementTree as ET

from iris.source_sync.config import load_sync_config
from iris.source_sync.engine import run_sync
from iris.source_sync.remote_wire import Wire
from test_source_sync_remote import MemoryWire


def test_seed_pull_then_noop_real_pipeline(tmp_path, monkeypatch):
    scope = '08-参考资料'
    source = tmp_path / 'vault' / 'SOURCE'
    folder = source / scope / '2026'
    folder.mkdir(parents=True)
    pic = source.parent / 'Pic'
    pic.mkdir()
    initial = b'\x89PNG\r\n\x1a\nseed'
    (pic / 'local.png').write_bytes(initial)
    note = folder / 'Note.md'
    note.write_text('# Plan\n\nInitial\n\n![[Pic/local.png]]\n\n| Item | Count |\n| --- | --- |\n| A | 2 |\n')
    project = tmp_path / 'iris'
    (project / 'config').mkdir(parents=True)
    (project / 'config' / 'source_sync.json').write_text(json.dumps({'enabled': True, 'space_id': '123', 'allowlist': [scope]}))
    monkeypatch.setenv('IRIS_WORK_DOCS_DIR', str(source))
    cfg = load_sync_config(project)
    wire = MemoryWire()
    monkeypatch.setattr(Wire, 'call', lambda _self, args, cwd=None: wire.call(args, cwd=cwd))

    plan = run_sync(cfg)
    assert plan['counts'].get('push') == 1 and not wire.nodes
    seed = run_sync(cfg, apply=True)
    assert seed['counts'] == {'mkdir_remote': 2, 'push': 1}, seed
    assert len(wire.nodes) == 3 and list(wire.media.values()) == [initial]
    obj = next(n['obj_token'] for n in wire.nodes.values() if n['title'] == 'Note')
    snap = wire.docs[obj]
    root = ET.fromstring('<root>' + snap['content'] + '</root>')
    assert root.find('table') is not None and root.find('h1').text == 'Plan'
    # Emulate docs +fetch --detail full: XML ref plus resource-type keyed sidecar.
    img = root.find('img')
    first = img.attrib.pop('token')
    img.set('ref', 'img1')
    new_bytes = b'\xff\xd8\xffupdated'
    wire.media['newImageToken'] = new_bytes
    ET.SubElement(root, 'img', ref='img2', caption='New image')
    ET.SubElement(root, 'p').text = 'Remote edit'
    snap.update(content=''.join(ET.tostring(el, encoding='unicode') for el in root),
                revision_id=snap['revision_id'] + 1,
                reference_map={'img': {'img1': {'token': first}, 'img2': {'token': 'newImageToken'}}})
    pull = run_sync(cfg, apply=True)
    assert pull['counts'].get('pull') == 1, pull
    assert 'Remote edit' in note.read_text() and '![[Pic/local.png]]' in note.read_text()
    [downloaded] = (pic / 'Note').glob('*.jpg')
    assert downloaded.read_bytes() == new_bytes and downloaded.name in note.read_text()
    wire.calls.clear()
    noop = run_sync(cfg, apply=True)
    assert noop['counts'] == {'unchanged': 3}, noop
    assert len(wire.nodes) == 3 and len(wire.media) == 2
    assert all(args[1] not in ('+update', '+node-create') for args in wire.calls)
