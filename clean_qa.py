import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

OLD_SHA = '810c2e89ca495929744986b56f4a0ae34996e34cb7abe6998b67ff47c1e337ff'
FILE = 'keat_control.py'
EDIT = b'\n# Disposable update fixture: authored local setting\nLOCAL_LABEL = "violet"\n'
DATA = {'settings.json': b'{"label":"violet"}\n', 'memory/owner.bin': b'KEEP\x00MEMORY'}


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def report(event, **values):
    print(json.dumps({'event': event, **values}, sort_keys=True), flush=True)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def inspect_install(old, tree, expected, version):
    from localharness import app_migration, source_merge, update_composition
    check(load(old/'python-app.json')['version'] == version, 'wrong installed version')
    profiles = {a['relative']: a for a in app_migration.discover(old)['agents']}
    assert set(profiles)=={'helene.json','agents/peer/helene.json'}
    agent = profiles['helene.json']
    peer=old/'agents/peer'
    assert Path(profiles['agents/peer/helene.json']['tree'])==peer/'data' and (peer/'data').is_dir()
    assert load(peer/'kit-birth.json')['tree']==str(peer/'data') and (peer/'soul-seed.md').read_bytes()==b'QA seed'
    code = Path(agent['code']).resolve()
    check(code.is_relative_to(old) and Path(agent['tree']).resolve() == tree, 'profile or source moved outside target')
    check(source_merge.signature(source_merge.inventory(code)) == expected['core'], 'selected source inventory changed')
    check(source_merge.signature(update_composition.app_inventory(old/'app')) == expected['app'], 'application inventory changed')
    for name, content in DATA.items():
        check((tree/name).read_bytes() == content, 'changed owner data: ' + name)
    if 'config' in expected:
        check(digest(old/'helene.json') == expected['config'], 'old configuration not restored')


def start(old, tree, root, archive, version):
    from localharness import code_transition, source_merge, program_state, python_updates, source_admission
    from localharness import update_source, update_composition, python_platform, update_extensions
    from localharness.package_notice import write
    for name, data in DATA.items():
        (tree/name).parent.mkdir(parents=True, exist_ok=True)
        (tree/name).write_bytes(data)
    write(old/'helene.json', {'mode': 'local', 'code': str(old/'tree'), 'tree': str(tree), 'setup_complete': False})
    from localharness import agents
    peer=agents.create(old,'Peer')
    peer.tree.mkdir(exist_ok=True)  # 3.9 requires the directory even for a not-yet-consumed birth.
    (peer.config.parent/'soul-seed.md').write_bytes(b'QA seed')
    with (old/'tree'/FILE).open('ab') as stream:
        stream.write(EDIT)
    before = {'core': source_merge.signature(source_merge.inventory(old/'tree')),
              'app': source_merge.signature(update_composition.app_inventory(old/'app')),
              'config': digest(old/'helene.json')}
    inspect_install(old, tree, before, installed_version)
    write(root/'before.json', before)
    dest=root/'incoming';dest.mkdir()
    python_updates._extract(archive,dest,verify=False)
    new=dest/'Helene'
    assert load(new/'python-app.json')['version']==version
    python_platform.require_runtime(new,old)
    from localharness import clean_update,python_source_updater as updater
    clean_update.choose(old,new)
    prepared=updater.prepare_install(old,new,folder_switch=True)
    assert prepared['format']==clean_update.FORMAT and prepared['moves']
    write(root/'paths.json',{'new':str(new)})
    report('prepared',selected='clean',moves=len(prepared['moves']))

def stage(phase,archive,version,lanes):
    root=Path.cwd().resolve();old=root/'Helene';tree=old/'data'
    assert Path.home().resolve()==root/'u'
    if phase=='start':return start(old,tree,root,archive,version)
    new=Path(load(root/'paths.json')['new'])
    from localharness import clean_update,python_source_updater as updater,app_migration,source_merge,update_composition
    if phase=='apply':
        assert Path(updater.__file__).resolve().is_relative_to(new)
        value=load(updater.prepared_install_path(new))
        clean_update.relocate(old,new,value)
        assert not tree.exists() and clean_update.ready(new)
        profiles={a['relative']:a for a in app_migration.discover(new)['agents']}
        profile=profiles['helene.json'];changed=Path(profile['tree'])
        peer=Path(profiles['agents/peer/helene.json']['tree'])
        assert peer.is_dir() and peer.is_relative_to(root) and not peer.is_relative_to(new) and not peer.is_relative_to(old)
        assert not (old/'agents/peer/kit-birth.json').exists()
        assert load(new/'agents/peer/kit-birth.json')['tree']==str(peer) and (new/'agents/peer/soul-seed.md').read_bytes()==b'QA seed'
        from localharness import portable_seed
        assert portable_seed.prepare(new)==new  # Already configured, not a virgin archive.
        assert changed.exists() and changed.is_relative_to(root) and changed!=tree
        for name,data in DATA.items():assert (changed/name).read_bytes()==data
        assert EDIT not in (Path(profile['code'])/FILE).read_bytes() and (old/'tree'/FILE).read_bytes().endswith(EDIT)
        report('applied',version=version,clean=True,moved=True,peer_birth=True)
        clean_update.restore(value)
        assert not (new/'agents/peer/kit-birth.json').exists()
        assert not changed.exists() and tree.exists()
        report('interrupted_startup_recovered',boundary='before launch')
    if phase=='restored':
        inspect_install(old,tree,load(root/'before.json'),installed_version)
        assert (old/'tree'/FILE).read_bytes().endswith(EDIT)
        report('restored',version=installed_version,owner_edit=True,data_unchanged=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', type=Path, required=True)
    parser.add_argument('--new', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--old-sha256', default=OLD_SHA)
    parser.add_argument('--from-version', default='3.9.0')
    parser.add_argument('--to-version', default='3.10.0')
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--lanes', type=int, default=2, choices=range(1, 13))
    args = parser.parse_args()
    check(os.name == 'nt', 'Windows only')
    root, old, new = args.work.resolve(), args.old.resolve(strict=True), args.new.resolve(strict=True)
    check(digest(old) == args.old_sha256.lower() and digest(new) == args.sha256.lower(), 'unexpected package digest')
    version = args.to_version
    for package, expected in ((old, args.from_version), (new, version)):
        with zipfile.ZipFile(package) as archive:
            check(json.loads(archive.read('Helene/python-app.json'))['version'] == expected, 'unexpected package version')
    report('archives', old=args.old_sha256, new=args.sha256, from_version=args.from_version, version=version)
    root.mkdir()
    with zipfile.ZipFile(old) as archive:
        archive.extractall('\\\\?\\' + str(root))
    env = {key: value for key, value in os.environ.items() if key.upper() in {
        'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'SYSTEMDRIVE', 'NUMBER_OF_PROCESSORS',
        'PROCESSOR_ARCHITECTURE', 'OS', 'PROCESSOR_IDENTIFIER'}}
    for key, relative in dict(USERPROFILE='u', HOME='u', APPDATA='u/AppData/Roaming',
                              LOCALAPPDATA='u/AppData/Local', TEMP='t', TMP='t', PRAXIS_BASE='d').items():
        (root/relative).mkdir(parents=True, exist_ok=True)
        env[key] = str(root/relative)
    windows = Path(env['SYSTEMROOT'])
    env.update(QA_FROM_VERSION=args.from_version, PATH=os.pathsep.join(map(str, (windows/'System32', windows, windows/'System32/WindowsPowerShell/v1.0'))),
               HELENE_CONFIG=str(root/'Helene/helene.json'), PRAXIS_LLM_READ_ONLY_CONFIG='1',
               PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PIP_NO_INDEX='1', npm_config_offline='true')
    for phase in ('start','apply','restored'):
        program = Path(load(root/'paths.json')['new']) if phase in ('verify', 'apply') else root/'Helene'
        subprocess.run([program/'runtime/python.exe', '-B', '-s', Path(__file__).resolve(),
                        '_phase', phase, new, version, str(args.lanes)], cwd=root, env=env, check=True)


if __name__ == '__main__':
    if sys.argv[1:2] == ['_phase']:
        installed_version = os.environ.get('QA_FROM_VERSION', '3.9.0')
        stage(sys.argv[2], Path(sys.argv[3]), sys.argv[4], int(sys.argv[5]))
    else:
        main()
