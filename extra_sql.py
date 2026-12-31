"""One observation/operation per packaged interpreter on a disposable CI VM.

Only the fixtures before the first launch are synthetic. SessionClient is
constructed for an observed live generation, never attach() (which could
start a replacement). No fake startup proofs, job edits, or direct retirement.
"""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import traceback
import uuid

WORK = Path('D:/h400')
CI = dict(GITHUB_ACTIONS='true', RUNNER_OS='Windows', RUNNER_ENVIRONMENT='github-hosted',
          HELENE_NATIVE_QA='disposable')
TEXT = ('before SQL', '3.10 SQL: свет', '4.0 SQL: lumière')
FILE = 'tree/keat_control.py'
EDIT = b'\n# Disposable authored setting\nLOCAL_QA_LABEL = "violet"\n'
SENTINEL = b'KEEP\0MEMORY\xff'
SOUL = b'# QA\n\nDisposable fixture for an existing profile.\n'


def load(path):
    return json.loads(path.read_bytes())


def save(name, value):
    with (WORK/name).open('x', encoding='utf8') as stream:
        json.dump(value, stream)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(path):
    item = path.stat()
    assert item.st_ino
    return [item.st_dev, item.st_ino]


def wait(fn, timeout=100):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = fn()
        if result:
            return result
        time.sleep(.25)
    raise TimeoutError('No confirmed result')


def record(life, i):
    key = 'note:sql-' + str(i)
    row = life.record_message('window', TEXT[i], actor='Local', direction='in', source='window',
                              source_id=key, is_dm=True, dedupe_key='window:' + key + ':in')
    assert row['text'] == TEXT[i] and row['id'] and row['source_id'] == key
    return row


def snapshot(tree, expected, *, life=None):
    state = tree/'memory/.state'
    db_path = state/'forks2.sqlite3'
    assert (tree/'memory/owner.bin').read_bytes() == SENTINEL
    assert (tree/'soul/SOUL.md').read_bytes() == SOUL
    assert (state/'forks.mode').read_bytes() == b'active\n'
    epoch = (state/'forks.epoch').read_text('ascii').strip()
    assert epoch and (state/'epoch'/('sql-' + epoch)).is_dir()
    def fixture(row):
        return str(row.get('source_id')).startswith('note:sql-')
    with contextlib.closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True)) as db:
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert db.execute('PRAGMA user_version').fetchone() == (11,)
        assert db.execute('SELECT incarnation,status FROM control WHERE id=1').fetchone() == (epoch, 'ready')
        saved = [(key,json.loads(body)) for key,body in db.execute("SELECT id,body FROM ev WHERE chat='window' ORDER BY ts,id")]
        assert [(key,row) for key,row in saved if fixture(row)] == [(row['id'],row) for row in expected]
    if life is not None:
        import forks_runtime
        assert forks_runtime.active().path.resolve() == db_path
        hot = life.hot_records('window')
        assert [(r['id'], r['line'], r['source_id']) for r in hot if fixture(r)] == [
            (r['id'], r['text'], r['source_id']) for r in expected]
        journal = [json.loads(line) for p in sorted(life.EVENTS_DIR.glob('*.jsonl'))
                   for line in p.read_bytes().splitlines() if line.strip()]
        assert [r for r in journal if fixture(r)] == expected
    return dict(epoch=epoch, db_file=identity(db_path), tree=identity(tree),
                profile=load(tree/'memory/.control/profile-identity.json')['id'])


def profile(program, tree):
    from localharness import first_start, package_notice, portable_profile, portable_seed
    assert portable_seed.current() == program and portable_seed.managed(program)
    assert not tree.exists() and not (program/'helene.json').exists()
    (tree/'memory').mkdir(parents=True)
    (tree/'soul').mkdir()
    (tree/'soul/SOUL.md').write_bytes(SOUL)
    (tree/'memory/owner.bin').write_bytes(SENTINEL)
    config = program/'helene.json'
    write = package_notice.write
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    write(first_start.receipt(program), dict(format=first_start.FORMAT, state='completed',
                                           data=str(tree), completed_at=now))
    write(tree/'memory/.control/profile-identity.json', dict(format='helene-profile-identity.v1',
          id=uuid.uuid4().hex, agent_name='QA', owner_name='Offline'))
    write(tree/'memory/.state/born.json', dict(state='done', tries=1, at=now, agent='QA', owner='Offline'))
    write(config, dict(mode='local', code='tree', tree=str(tree), python='runtime/python.exe',
          app='app/deskapp.py', runner='app/localharness/runner.py', port=29781, setup_complete=True,
          read_dotenv=False, agent={'name':'QA'}, owner={'name':'Offline','room':'Memory'}, telegram={},
          model=dict(framework='openai', provider_id='compatible', api_mode='chat_completions',
                     model='qa-disabled', key='', base_url='http://127.0.0.1:9/v1'),
          update=dict(auto_prepare=False, url='http://127.0.0.1:9/latest'), relay={'enabled':False},
          voice={'enabled':False}, phone={'enabled':False}))
    assert first_start.ready(program) and first_start.agent_exists(tree)
    portable_profile.bind_program(program)
    package_notice.observe(tree, program, load(config))
    assert (program/FILE).is_file()
    with (program/FILE).open('ab') as stream:
        stream.write(EDIT)
    save('edit.json', digest(program/FILE))
    import memory_life as life
    assert life.MEM_DIR.resolve() == tree/'memory'
    save('first.json', record(life, 0))
    shutil.copytree(tree, WORK/'backup')


def memory(phase, program, tree, config):
    from localharness import boot, life_storage
    core = program/'tree'
    if phase in ('enable','verify'):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            life_storage.main([phase,'--offline','--backup-confirmed','--config',str(config)])
        receipt = json.loads(out.getvalue())
        assert receipt['mode'] == 'active' and receipt['verified'] is True
        if phase == 'enable':
            assert receipt['check']['mode'] == 'active' and receipt['check']['verified'] is True
            save('baseline.json', snapshot(tree, [load(WORK/'first.json')]))
        else:
            assert snapshot(tree, load(WORK/'after.json')) == load(WORK/'baseline.json')
        return
    rows = ([load(WORK/'first.json')] if phase == 'append-old' else
            load(WORK/('before.json' if phase == 'append-new' else 'after.json')))
    baseline = load(WORK/'baseline.json')
    assert not boot.claim_tree(tree)
    store = life_storage.start(core, tree, load(config))
    import forks_runtime, memory_life as life
    assert store is not None and store is forks_runtime.active()
    assert Path(forks_runtime.__file__).resolve() == core/'forks_runtime.py'
    assert snapshot(tree, rows, life=life) == baseline
    if phase.startswith('append-'):
        rows.append(record(life, len(rows)))
        assert snapshot(tree, rows, life=life) == baseline
        save('before.json' if phase == 'append-old' else 'after.json', rows)
    else:
        assert len(rows) == 3
    assert life_storage.check_portable(tree, core) == 'active'


def live(program, tree):
    """Rejoin a real, already running UI; never make a missing generation."""
    from localharness import program_state, session_host
    import psutil
    path = session_host.control_path(program)
    assert path == tree/'memory/.control/desktop-session.json'
    def ready():
        desc = session_host.read(path)
        if desc.get('state') != 'running' or session_host.process_state(desc) != 'alive':
            return None
        assert Path(desc['program']) == program and Path(desc['tree']) == tree
        for row in desc['observers']:
            if not row['origin'] or session_host.process_state(row) != 'alive':
                continue
            control = session_host.read(program_state.window_control(program, row['pid']))
            if control.get('ui_ready') is True:
                assert control['pid'] == row['pid'] and control['origin'] == row['origin']
                assert Path(control['root']) == program and not row['browser_mode']
                return desc, row
    desc, window = wait(ready)
    client = session_host.SessionClient(program, desc, lambda *_:None)
    proof = client.readiness(timeout=100, require_runner=True)
    assert proof['id'] == 'main' and Path(proof['tree']) == tree and Path(proof['code']) == program/'tree'
    pids = client.status()['agents']['main']['pids']
    for key, entry in [('runner','app/localharness/runner.py'), ('channel','app/deskapp.py')]:
        assert pids[key] == proof[key+'_pid']
        proc = psutil.Process(pids[key])
        assert Path(proc.exe()).resolve().parent == program/'runtime'
        assert any(Path(a) == program/entry for a in proc.cmdline())
    for observer in (desc, window):
        assert Path(psutil.Process(observer['pid']).exe()).resolve().parent == program/'runtime'
    return client, window, proof


def install(program, tree, archive, sha):
    client, _, proof = live(program, tree)
    try:
        result = client.invoke('update_install', dict(path=str(archive), sourceMode='clean'))
        job = result['job']
        assert result['state'] == 'admitted' and not result.get('reused')
        assert job['source_mode'] == 'clean' and job['archive_sha256'] == sha and job['from_version'] == '3.10.0'
        assert job['admission']['generation'] == client.descriptor['generation']
        save('admitted.json', dict(generation=client.descriptor['generation'], id=job['id'], sha256=sha,
                                   runner=proof['runner_pid']))
    finally:
        client.close()  # detach fixture, leave the real window and updater in charge


def observe(phase, case, program, tree, config):
    import psutil
    from localharness import migration_windows, program_state, session_host
    assert not os.path.lexists(tree.parents[1]/'.praxis-desktop')
    assert config == tree.parent/'desktop/helene.json' and not (program/'helene.json').exists()
    cfg = load(config)
    assert Path(cfg['tree']) == tree and Path(cfg['code']) == program/'tree'
    assert cfg['owner']['name'] == 'Offline' and cfg['agent']['name'] == 'QA'
    marker = load(config.parent/'portable-program.json')
    assert Path(marker['program']) == program and marker['profiles']['helene.json']['id'] == load(WORK/'baseline.json')['profile']
    legacy = config.parent/'.helene/legacy-3.10'
    done = legacy/'receipt.json'
    assert str(tree) in load(done)['trees']
    assert digest(legacy/'files'/FILE) == load(WORK/'edit.json') and EDIT not in (program/FILE).read_bytes()
    receipt = load(tree.parent/'.desktop-download.json')
    assert receipt['program_id'] == identity(program) and receipt['wrapper_id'] == identity(program.parent)
    client, window, proof = live(program, tree)
    try:
        gen = client.descriptor['generation']
        assert client.descriptor['birth'] >= done.stat().st_mtime
        for key in ('runner_pid','channel_pid'):
            assert psutil.Process(proof[key]).create_time() >= done.stat().st_mtime
        assert (tree/'memory/.state/forks.mode').read_bytes() == b'active\n'
        assert identity(tree/'memory/.state/forks2.sqlite3') == load(WORK/'baseline.json')['db_file']
        if phase == 'first-window':
            save('first-generation.json', gen)
            if case == 'clean':
                result = load(tree/'memory/.control/desktop-update-request.json')['result']
                note = load(program_state.operation_root(program)/'python-migration.json')
                assert note['state'] == 'completed' and note['id'] == result['startup_receipt']
                assert note['source_policy'] == 'clean' and Path(note['new_root']) == program
                for key in ('runner_pid','channel_pid','tree','code'):
                    assert note['startup_proof'][key] == proof[key]
        else:
            assert gen != load(WORK/'first-generation.json')
            notice = tree/'memory/.state/package-update.json'
            wait(lambda: notice.is_file() and load(notice).get('to_version') == '4.0.0', timeout=60)
            assert load(notice)['from_version'] == '3.10.0'
        migration_windows.request_python_exit(program, window['pid'], observer_only=True)
        wait(lambda: session_host.process_state(window) in ('absent','changed'), timeout=45)
    finally:
        client.shutdown(owner_exit=True)
    assert session_host.process_state(client.descriptor) in ('absent','changed')


def phase(name, case, archive, sha):
    program = Path(sys.executable).resolve().parents[1]
    app, core = program/'app', program/'tree'
    sys.path[:0] = [str(app), str(app/'localharness'), str(core), str(core/'pyhands')]
    from localharness import first_start
    assert Path(first_start.__file__).resolve() == app/'localharness/first_start.py'
    places = first_start.Places.current()
    home = places.profile.resolve()
    assert home == Path.home().resolve() and places.downloads.resolve() == home/'Downloads'
    hidden, tree = home/'.praxis-desktop', home/'Helene/data'
    assert places.data == tree
    old = hidden/'windows-x86_64/program'
    incoming = old.parent/'Helene 4.0.0/Helene'
    visible = places.downloads/'Helene 4.0.0/Helene'
    layout = dict(hidden=str(hidden), tree=str(tree), old=str(old), incoming=str(incoming), visible=str(visible))
    if name == 'preflight':
        assert program == WORK/'Helene'
        for path in (hidden, tree.parent, visible.parent):
            assert not os.path.lexists(path)
        save('layout.json', layout)
        return
    assert load(WORK/'layout.json') == layout
    donor = name in ('profile','enable','append-old','stage','install')
    assert program == (old if donor else visible)
    assert load(program/'python-app.json')['version'] == ('3.10.0' if donor else '4.0.0')
    config = (old if donor else tree.parent/'desktop')/'helene.json'
    if name in ('first-window','second-window'):
        return observe(name, case, program, tree, config)
    if name == 'install':
        return install(program, tree, archive, sha)
    if name == 'stage':
        from localharness import python_updates, program_state
        assert case == 'ordinary' and digest(archive) == sha
        operation = uuid.uuid4().hex
        stage = program_state.staging(old, operation, folder_switch=True)
        stage.mkdir()
        python_updates._extract(archive, stage, verify=False)
        assert program_state.release_stage(old, stage, operation)/'Helene' == incoming
        assert load(incoming/'python-app.json')['version'] == '4.0.0'
        return
    os.environ.update(PRAXIS_BASE=str(tree), HELENE_CONFIG=str(config), PRAXIS_LLM_READ_ONLY_CONFIG='1',
                      TELEGRAM_SESSION=str(WORK/'offline'))
    if name == 'profile':
        return profile(program, tree)
    assert name in ('enable','append-old','append-new','read-new','verify')
    memory(name, program, tree, config)


if __name__ == '__main__':
    if not (__debug__ and os.name == 'nt' and all(os.getenv(k) == v for k,v in CI.items())
            and Path.cwd() == WORK and os.environ.get('QA_DISPOSABLE_ID') == (WORK/'ticket').read_text('ascii')):
        raise SystemExit('Only for a fresh GitHub-hosted Windows runner')
    try:
        phase(sys.argv[1], sys.argv[2], Path(sys.argv[3]), sys.argv[4])
    except BaseException as exc:
        # Never publish process output, paths, prompts, or config contents.
        save('failure.json', dict(error=type(exc).__name__, lines=[frame.lineno for frame in
             traceback.extract_tb(exc.__traceback__) if Path(frame.filename).name == 'extra_sql.py']))
        raise
