"""Offline Windows package test, on a fresh GitHub-hosted runner only.

The fixture is the channel (not a desktop/IPC readiness test). Real packaged
Life admission, clean handoff, acknowledgment API, retirement and reopen.
No host integration, launchers, accounts, remote calls or user profile.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import uuid
import zipfile

OLD_SHA = '810c2e89ca495929744986b56f4a0ae34996e34cb7abe6998b67ff47c1e337ff'
FROM, TO = '3.9.0', '3.10.0'
CI = {'GITHUB_ACTIONS': 'true', 'RUNNER_OS': 'Windows', 'RUNNER_ENVIRONMENT': 'github-hosted'}
PHASES = ('legacy', 'enable', 'prepare', 'apply', 'reopen', 'verify')
TEXT = ('before SQL', '3.9 SQL: свет', '3.10 SQL: lumière')


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def report(event, **details):
    print(json.dumps(dict(event=event, **details), sort_keys=True), flush=True)


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def offline(event, args):
    if event in ('socket.connect', 'socket.sendto', 'socket.getaddrinfo'):
        raise RuntimeError('Network unavailable in SQL package fixture: ' + event)


def record(life, i):
    key = 'note:sql-' + str(i)
    row = life.record_message('window', TEXT[i], actor='Local', direction='in', source='window',
                              source_id=key, is_dm=True, dedupe_key='window:' + key + ':in',
                              ts=1740823200.0 + i)
    check(row['text'] == TEXT[i] and row['id'] and row['source_id'] == key, 'bad append')
    return row


def snapshot(tree, expected, *, life=None):
    state = tree/'memory/.state'
    db_path = state/'forks2.sqlite3'
    check((state/'forks.mode').read_bytes() == b'active\n', 'SQL not active')
    epoch = (state/'forks.epoch').read_text('ascii').strip()
    check(epoch and (state/'epoch'/('sql-' + epoch)).is_dir(), 'missing epoch')
    with contextlib.closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True)) as db:
        check(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity check failed')
        check(db.execute('PRAGMA user_version').fetchone() == (11,), 'wrong SQL schema')
        check(db.execute('SELECT incarnation,status FROM control WHERE id=1').fetchone() == (epoch, 'ready'),
              'unexpected SQL identity/state')
        saved = db.execute("SELECT id,body FROM ev WHERE chat='window' ORDER BY ts,id").fetchall()
        check([(i, json.loads(body)) for i, body in saved] == [(r['id'], r) for r in expected],
              'SQL originals differ, duplicated or missing')
    if life is not None:
        import forks_runtime
        store = forks_runtime.active()
        check(store is not None and store.path.resolve() == db_path, 'hot reader not on selected database')
        hot = life.hot_records('window')
        check([(r['id'], r['line'], r['source_id']) for r in hot] ==
              [(r['id'], r['text'], r['source_id']) for r in expected], 'hot history differs')
        journal = [json.loads(line) for p in sorted(life.EVENTS_DIR.glob('*.jsonl'))
                   for line in p.read_bytes().splitlines() if line.strip()]
        check([r for r in journal if r.get('chat_id') == 'window'] == expected, 'journal differs')
    return {'epoch': epoch, 'db_file': db_path.stat().st_ino,
            'profile': load(tree/'memory/.control/profile-identity.json')['id']}


def maintain(storage, config, action):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        storage.main([action, '--offline', '--backup-confirmed', '--config', str(config)])
    receipt = json.loads(out.getvalue())
    check(receipt['mode'] == 'active' and receipt['verified'] is True, 'maintenance failed')
    if action == 'enable':
        check(receipt['check']['mode'] == 'active' and receipt['check']['verified'] is True,
              'donor did not verify its own enrollment')


def phase(name, archive):
    root = Path.cwd().resolve()
    check(name in PHASES and os.environ.get('SQL_FIXTURE_ID') == (root/'fixture-id').read_text('ascii'),
          'missing disposable fixture binding')
    old, new, tree = root/'Helene', root/'incoming/Helene', root/'external data'
    program = old if name in PHASES[:3] else new
    version = FROM if program == old else TO
    core, app, config = program/'tree', program/'app', program/'helene.json'
    check(Path.home().resolve() == root/'u' and Path(os.environ['PRAXIS_BASE']) == tree and
          Path(os.environ['HELENE_CONFIG']) == config, 'not isolated')
    check(Path(sys.executable).resolve() == program/'runtime/python.exe' and
          load(program/'python-app.json')['version'] == version, 'wrong packaged runtime')
    sys.path[:0] = [str(app), str(app/'localharness'), str(core), str(core/'pyhands')]
    from localharness import boot, life_storage, package_notice, portable_profile
    check(Path(life_storage.__file__).resolve() == app/'localharness/life_storage.py', 'wrong harness')
    write = package_notice.write
    report('sql_phase', phase=name, version=version, python=sys.version.split()[0])
    if name == 'enable':
        maintain(life_storage, config, 'enable')
        baseline = snapshot(tree, [load(root/'first.json')])
        write(root/'baseline.json', baseline)
        report('sql_enabled', version=FROM, verified=True, rows=1)
        return
    if name == 'verify':
        maintain(life_storage, config, 'verify')
        rows = load(root/'before.json')['rows'] + [load(root/'added.json')]
        check(snapshot(tree, rows) == load(root/'baseline.json'), 'identity changed at final verification')
        check(not old.exists(), 'old installation reappeared')
        return
    if name == 'legacy':
        (tree/'memory').mkdir(parents=True)
        write(config, dict(mode='local', code=str(core), tree=str(tree), setup_complete=True,
                           runner='app/localharness/runner.py', read_dotenv=False, owner={'name': 'Offline'}))
        portable_profile.bind_program(program)
        package_notice.observe(tree, program, load(config))
        import memory_life as life
        check(life.MEM_DIR.resolve() == tree/'memory', 'legacy data outside fixture')
        first = record(life, 0)
        write(root/'first.json', first)
        shutil.copytree(tree, root/'before-enable')
        return

    from localharness import app_migration, clean_update, python_source_updater as updater
    baseline = load(root/'baseline.json')
    if program == new:
        from localharness import clean_startup, owner_stop, runner_startup
        # Map both Stop locations to this disposable machine/profile only.
        owner_stop.seed_file = lambda: root/'machine/stop.json'
        owner_stop.client_file = lambda: root/'u/owner-stop.json'
        before = load(root/'before.json')
        operation = before['id']
        if name == 'apply':
            with clean_startup.handoff(new, operation) as admitted:
                check(admitted and clean_update.ready(new), 'handoff not admitted')
                portable_profile.bind_program(new)
            check(package_notice.clean_handoff(new, load(new/'python-migration.json'), TO),
                  'missing durable completed relocation')
        else:
            check(not old.exists() and clean_startup.pending(new) is None, 'incomplete cutover on reopen')
            portable_profile.bind_program(new)
        os.environ.update(HELENE_MEMORY_UPGRADE='1', HELENE_WINDOW_ROOT=str(new),
                          HELENE_TREE=str(tree), HELENE_SUPERVISOR='python-owner')
        upgrade = runner_startup.take_memory_upgrade()
        check(upgrade == (name == 'reopen'), 'first enrollment gate out of step with cutover')
    selected, = app_migration.discover(program)['agents']
    check(Path(selected['tree']) == tree and Path(selected['code']) == core and
          selected['value']['owner']['name'] == 'Offline' and not selected['inside_old_install'],
          'data, settings or core binding changed')
    check(load(program/'portable-program.json')['profiles']['helene.json']['id'] == baseline['profile'],
          'programme bound another profile')
    check(not boot.claim_tree(tree), 'profile not available')
    store = life_storage.start(core, tree, selected['value'], **({'upgrade': upgrade} if program == new else {}))
    import forks_runtime, memory_life as life
    check(store is not None and forks_runtime.active() is store and
          Path(forks_runtime.__file__).resolve() == core/'forks_runtime.py', 'selected SQL core inactive')
    if name == 'prepare':
        rows = [load(root/'first.json')]
        check(snapshot(tree, rows, life=life) == baseline, 'old SQL admission changed identity')
        rows.append(record(life, 1))
        check(snapshot(tree, rows, life=life) == baseline, 'old SQL append changed identity')
        from localharness import python_updates, python_platform
        new.parent.mkdir()
        python_updates._extract(archive, new.parent, verify=False)
        check(load(new/'python-app.json')['version'] == TO, 'wrong incoming package')
        python_platform.require_runtime(new, old)
        clean_update.choose(old, new)
        value = updater.prepare_install(old, new, folder_switch=True)
        note = value['note']
        check(value['format'] == clean_update.FORMAT and note['state'] == 'prepared' and
              note['data_paths'] == note['old_data_paths'] == [str(tree)] and not value['moves'],
              'external profile not kept by 3.9 clean switch')
        write(root/'before.json', dict(id=note['id'], rows=rows))
        report('sql_prepared', rows=2, external=True, version=FROM)
        return

    rows = before['rows']
    if name == 'apply':
        check(snapshot(tree, rows, life=life) == baseline, 'history changed before acknowledgment')
        check(not runner_startup.committed_program(new), 'committed before acknowledgment')
        # No GUI or channel is started. Supply a clearly labeled in-process
        # channel fixture only after the actual packaged SQL reader passed.
        proof = dict(id='main', tree=str(tree), code=str(core), runner_pid=os.getpid(),
                     channel_pid=os.getpid(), fixture='offline-sql-no-ui')
        note = app_migration.confirm_started(new, operation, proof=proof)
        check(note['state'] == 'new_app_started' and old.is_dir(), 'unexpected acknowledgment boundary')
        from localharness import login_migration, migration_lifecycle
        from unittest.mock import patch
        with (patch.object(migration_lifecycle, 'cleanup_installation', return_value={'fixture': True}),
              patch.object(migration_lifecycle, 'install_shortcuts', return_value={'fixture': True}),
              patch.object(login_migration, 'commit', return_value={'state': 'fixture'})):
            clean_update.finish(old, new, note)
        check(not old.exists() and runner_startup.committed_program(new), 'retirement did not commit')
        package_notice.observe(tree, new, selected['value'])
        added = record(life, 2)
        write(root/'added.json', added)
        report('sql_committed', version=TO, ui='simulated', os_integration='disabled', old_removed=True)
    rows.append(load(root/'added.json'))
    check(snapshot(tree, rows, life=life) == baseline, 'SQL identity differs after update')
    check(life_storage.check_portable(tree, core) == 'active', 'portable SQL admission failed')
    note = load(new/'python-migration.json')
    check(note['state'] == 'completed' and note['id'] == operation and note['retirement']['old_folder_removed']
          and package_notice.clean_handoff(new, note, TO), 'incomplete migration receipt')
    notice = package_notice.pending(tree)
    check(notice and (notice['from_version'], notice['to_version']) == (FROM, TO), 'lost package transition')
    report('sql_history', phase=name, rows=len(rows), hot=True, journal=True, projection=True, same_epoch=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('old', 'new', 'work'):
        parser.add_argument('--' + key, type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    args = parser.parse_args()
    old, new = args.old.resolve(strict=True), args.new.resolve(strict=True)
    root = args.work.absolute()
    check(all(len(p.drive) == 2 for p in (old, new, root)) and root.parent.is_dir()
          and root.resolve() == root and not os.path.lexists(root), 'use a fresh local work directory')
    check(digest(old) == OLD_SHA and digest(new) == args.sha256.lower(), 'unexpected package digest')
    for archive, version in ((old, FROM), (new, TO)):
        with zipfile.ZipFile(archive) as z:
            check(json.loads(z.read('Helene/python-app.json'))['version'] == version, 'wrong archive version')
    report('archives', old=OLD_SHA, new=args.sha256.lower(), from_version=FROM, version=TO)
    root.mkdir()
    with zipfile.ZipFile(old) as z:
        z.extractall('\\\\?\\' + str(root))
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'SYSTEMDRIVE', 'PATHEXT', 'NUMBER_OF_PROCESSORS',
        'PROCESSOR_ARCHITECTURE', 'PROCESSOR_IDENTIFIER', 'OS'}}
    for key, sub in dict(USERPROFILE='u', HOME='u', APPDATA='u/AppData/Roaming',
                         LOCALAPPDATA='u/AppData/Local', TEMP='t', TMP='t').items():
        (root/sub).mkdir(parents=True, exist_ok=True)
        env[key] = str(root/sub)
    windows = Path(env['SYSTEMROOT'])
    env.update(CI, SQL_FIXTURE_ID=uuid.uuid4().hex, PRAXIS_BASE=str(root/'external data'),
               PATH=os.pathsep.join(map(str, (windows/'System32', windows, windows/'System32/WindowsPowerShell/v1.0'))),
               PRAXIS_LLM_READ_ONLY_CONFIG='1', TELEGRAM_SESSION=str(root/'u/offline'), PRAXIS_ACTIVITY_RAM='0',
               PYTHONNOUSERSITE='1', PYTHON_DOTENV_DISABLED='1', PIP_NO_INDEX='1', npm_config_offline='true')
    (root/'fixture-id').write_text(env['SQL_FIXTURE_ID'], encoding='ascii')
    for name in PHASES:
        program = root/('Helene' if name in PHASES[:3] else 'incoming/Helene')
        env['HELENE_CONFIG'] = str(program/'helene.json')
        subprocess.run([program/'runtime/python.exe', '-I', '-B', '-X', 'utf8', Path(__file__).resolve(),
                        '_phase', name, new], cwd=root, env=env, timeout=600, check=True)
    report('sql_reopened', version=TO, verified=True, rows=3, same_profile=True, same_db_file=True,
           same_epoch=True, old_removed=True, ui='simulated', os_integration='disabled')


if __name__ == '__main__':
    check(os.name == 'nt' and all(os.environ.get(k) == v for k, v in CI.items()),
          'only run on a fresh GitHub-hosted Windows runner')
    sys.addaudithook(offline)
    if sys.argv[1:2] == ['_phase']:
        phase(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
