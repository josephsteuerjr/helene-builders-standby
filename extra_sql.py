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
import subprocess
import sys
import time
import traceback
import uuid

WORK = Path('D:/h404')
CI = dict(GITHUB_ACTIONS='true', RUNNER_OS='Windows', RUNNER_ENVIRONMENT='github-hosted',
          HELENE_NATIVE_QA='disposable')
TEXT = ('before SQL', 'second: свет', 'third: lumière')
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
        legacy = WORK/'legacy-dm.json'
        if legacy.exists():
            dm = load(legacy)
            saved_dm, = db.execute("SELECT id,body,peer FROM ev WHERE place='11' AND mid=1")
            assert (saved_dm[0],json.loads(saved_dm[1]),saved_dm[2]) == (dm['id'],dm,'botapi:legacy:11')
            assert not (state/'life-upgrade.json').exists()
    if life is not None:
        import forks_runtime
        assert forks_runtime.active().path.resolve() == db_path
        hot = life.hot_records('window')
        assert [(r['id'], r['line'], r['source_id']) for r in hot if fixture(r)] == [
            (r['id'], r['text'], r['source_id']) for r in expected]
        journal = [json.loads(line) for p in sorted(life.EVENTS_DIR.glob('*.jsonl'))
                   for line in p.read_bytes().splitlines() if line.strip()]
        assert [r for r in journal if fixture(r)] == expected
        if legacy.exists():
            assert [r for r in journal if r['id']==dm['id']] == [dm]
            assert [r['id'] for r in life.hot_records('11') if r['id']==dm['id']] == [dm['id']]
    return dict(epoch=epoch, db_file=identity(db_path), tree=identity(tree),
                profile=load(tree/'memory/.control/profile-identity.json')['id'])


def shortcut(program, *, create=False):
    """Use the user's own shell namespace, not the updater's enumeration or writer."""
    import ctypes as c
    from ctypes import wintypes as w
    from contextlib import ExitStack
    def guid(text): return (c.c_byte*16).from_buffer_copy(uuid.UUID(text).bytes_le)
    def call(ptr, slot, types=(), *args):
        table = c.cast(ptr,c.POINTER(c.POINTER(c.c_void_p))).contents
        method = c.WINFUNCTYPE(c.c_long,c.c_void_p,*types)(table[slot])
        result = method(ptr,*args)
        if result < 0: raise OSError('Shell Link COM operation failed')
    def query(ptr, slot):
        text = c.create_unicode_buffer(32768)
        call(ptr,slot,(w.LPWSTR,c.c_int),text,len(text))
        return text.value
    shell = c.WinDLL('shell32')
    desktop = c.create_unicode_buffer(260)
    assert shell.SHGetFolderPathW(None,0x10,None,0,desktop) == 0 and desktop.value
    entry = Path(desktop.value)/'Мой рабочий агент.lnk'
    ole = c.WinDLL('ole32')
    assert ole.CoInitializeEx(None,2) in (0,1)
    try:
        def link(stack):
            obj, file = c.c_void_p(), c.c_void_p()
            cls = guid('00021401-0000-0000-c000-000000000046')
            iid = guid('000214f9-0000-0000-c000-000000000046')
            assert ole.CoCreateInstance(c.byref(cls),None,1,c.byref(iid),c.byref(obj)) == 0
            stack.callback(call,obj,2)
            persist = guid('0000010b-0000-0000-c000-000000000046')
            call(obj,0,(c.c_void_p,c.c_void_p),c.byref(persist),c.byref(file))
            stack.callback(call,file,2)
            return obj,file
        if create:
            assert not os.path.lexists(entry)
            with ExitStack() as stack:
                obj, file = link(stack)
                call(obj,20,(w.LPCWSTR,),str(program/'helene.exe'))
                call(obj,9,(w.LPCWSTR,),str(program))
                call(obj,7,(w.LPCWSTR,),'Custom QA desktop entry')
                call(file,6,(w.LPCWSTR,w.BOOL),str(entry),True)
        with ExitStack() as stack:
            obj, file = link(stack)
            call(file,5,(w.LPCWSTR,w.DWORD),str(entry),0)
            target = c.create_unicode_buffer(32768)
            call(obj,3,(w.LPWSTR,c.c_int,c.c_void_p,w.DWORD),target,len(target),None,0)
            data = dict(path=str(entry),target=target.value,cwd=query(obj,8),
                        arguments=query(obj,10),description=query(obj,6))
    finally:
        ole.CoUninitialize()
    path = Path(data['path'])
    assert path.is_file() and path.name == 'Мой рабочий агент.lnk'
    assert Path(data['target']) == program/'helene.exe' and (program/'helene.exe').is_file()
    assert Path(data['cwd']) == program and not data['arguments']
    assert data['description'] == 'Custom QA desktop entry'
    observed = dict(path=str(path), file=identity(path), sha256=digest(path))
    if create:
        save('shortcut.json', observed)
    else:
        original = load(WORK/'shortcut.json')
        if program == WORK/'Helene':
            assert observed == original
        else:
            assert observed['path'] == original['path'] and observed['sha256'] != original['sha256']


def profile(program, tree, config, desktop):
    from localharness import first_start, package_notice, portable_profile, portable_seed
    if desktop:
        from localharness import desktop_layout
        assert desktop_layout.portable(program) and desktop_layout.state(program) == config.parent
        assert config.parent.is_dir() and not config.exists()
    else:
        assert portable_seed.current() == program and portable_seed.managed(program)
    assert not tree.exists() and not (program/'helene.json').exists()
    (tree/'memory').mkdir(parents=True)
    (tree/'soul').mkdir()
    (tree/'soul/SOUL.md').write_bytes(SOUL)
    (tree/'memory/owner.bin').write_bytes(SENTINEL)
    write = package_notice.write
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    write(first_start.receipt(program), dict(format=first_start.FORMAT, state='completed',
                                           data=str(tree), completed_at=now))
    write(tree/'memory/.control/profile-identity.json', dict(format='helene-profile-identity.v1',
          id=uuid.uuid4().hex, agent_name='QA', owner_name='Offline'))
    write(tree/'memory/.state/born.json', dict(state='done', tries=1, at=now, agent='QA', owner='Offline'))
    cfg = dict(mode='local', code='tree', tree=str(tree), python='runtime/python.exe',
          app='app/deskapp.py', runner='app/localharness/runner.py', port=29781, setup_complete=True,
          read_dotenv=False, lang='en', agent={'name':'QA'}, owner={'name':'Offline','room':'Memory'}, telegram={},
          model=dict(framework='openai', provider_id='compatible', api_mode='chat_completions',
                     model='qa-disabled', key='', base_url='http://127.0.0.1:9/v1'),
          update=dict(auto_prepare=False, url='http://127.0.0.1:9/latest'), relay={'enabled':False},
          voice={'enabled':False}, phone={'enabled':False})
    write(config, portable_profile.rebase_program(cfg,program) if desktop else cfg)
    assert first_start.ready(program) and first_start.agent_exists(tree)
    portable_profile.bind_program(program)
    package_notice.observe(tree, program, load(config))
    assert (program/FILE).is_file()
    if desktop:
        shortcut(program, create=True)
    else:
        # Preserve the edited-source import check for both 3.10 cases only.
        with (program/FILE).open('ab') as stream:
            stream.write(EDIT)
        save('edit.json', digest(program/FILE))
    import memory_life as life
    assert life.MEM_DIR.resolve() == tree/'memory'
    save('first.json', record(life, 0))
    if desktop:
        # A file-era message, deliberately without a Telegram account stamp. No credentials or transport.
        dm = life.record_message('11','topic legacy',actor='A',direction='in',source='botapi',source_id='1',
                                 is_dm=True,dedupe_key='botapi:11:1:in',ts=101)
        assert dm['text']=='topic legacy' and dm['source_id']=='1' and 'telegram_account' not in dm['meta']
        save('legacy-dm.json',dm)
        save('before.json',[load(WORK/'first.json')])
        save('profile.json',dict(tree=identity(tree),profile=load(tree/'memory/.control/profile-identity.json')['id']))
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
        assert len(rows) == (2 if (WORK/'legacy-dm.json').exists() else 3)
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


def install(program, tree, archive, sha, desktop):
    client, _, proof = live(program, tree)
    try:
        if desktop:
            # The donor's own desktop must have enrolled the file-era profile
            # before installation, without using the maintenance CLI or this fixture.
            before = snapshot(tree, load(WORK/'before.json'))
            assert all(before[k] == v for k,v in load(WORK/'profile.json').items())
            save('baseline.json', before)
            shortcut(program)  # same file, bytes and old binding immediately before admission
        result = client.invoke('update_install', dict(path=str(archive), sourceMode='clean'))
        job = result['job']
        assert result['state'] == 'admitted' and not result.get('reused')
        assert job['source_mode'] == 'clean' and job['archive_sha256'] == sha
        assert job['from_version'] == ('4.0.3' if desktop else '3.10.0')
        assert job['admission']['generation'] == client.descriptor['generation']
        save('admitted.json', dict(generation=client.descriptor['generation'], id=job['id'], sha256=sha,
                                   runner=proof['runner_pid']))
    finally:
        client.close()  # detach fixture, leave the real window and updater in charge


def storage_status(client):
    """Only query an already observed 4.0.4. Never change its storage mode."""
    assert client.selected == 'main'
    def available():
        value = client.invoke('memory_storage_status', {'agent_id': 'main'})
        assert value['ok'] is True and value['mode'] == 'sqlite' and value['state'] == 'idle'
        assert type(value['available']) is bool
        if value['available']:
            # Only these public facts belong in the acceptance report.
            return {key:value[key] for key in ('ok','mode','state','available')}
    return wait(available, timeout=45)


def observe(phase, case, program, tree, config):
    import psutil
    from localharness import migration_windows, program_state, session_host
    assert not os.path.lexists(tree.parents[1]/'.praxis-desktop')
    assert config == tree.parent/'desktop/helene.json' and not (program/'helene.json').exists()
    cfg = load(config)
    assert Path(cfg['tree']) == tree and Path(cfg['code']) == program/'tree'
    assert cfg['owner']['name'] == 'Offline' and cfg['agent']['name'] == 'QA'
    marker = load(config.parent/'portable-program.json')
    desktop = case == 'desktop'
    initial = load(WORK/'baseline.json')
    assert Path(marker['program']) == program and marker['profiles']['helene.json']['id'] == initial['profile']
    assert identity(tree) == initial['tree']
    legacy = config.parent/'.helene/legacy-3.10'
    done = legacy/'receipt.json'
    assert EDIT not in (program/FILE).read_bytes()
    if desktop:
        old = WORK/'Helene'
        assert not done.exists() and not os.path.lexists(old)
        shortcut(program)
        assert program_state.release_operation(old,program.parent) == load(WORK/'admitted.json')['id']
    else:
        assert str(tree) in load(done)['trees']
        assert digest(legacy/'files'/FILE) == load(WORK/'edit.json')
        receipt = load(tree.parent/'.desktop-download.json')
        assert receipt['program_id'] == identity(program) and receipt['wrapper_id'] == identity(program.parent)
    client, window, proof = live(program, tree)
    try:
        gen = client.descriptor['generation']
        if not desktop:
            assert client.descriptor['birth'] >= done.stat().st_mtime
            for key in ('runner_pid','channel_pid'):
                assert psutil.Process(proof[key]).create_time() >= done.stat().st_mtime
        assert (tree/'memory/.state/forks.mode').read_bytes() == b'active\n'
        assert (tree/'memory/.state/forks.epoch').read_text('ascii').strip() == initial['epoch']
        assert identity(tree/'memory/.state/forks2.sqlite3') == initial['db_file']
        if desktop:
            assert snapshot(tree, load(WORK/('before.json' if phase=='first-window' else 'after.json'))) == initial
        if phase == 'first-window':
            save('first-generation.json', gen)
            if case != 'ordinary':
                result = load(tree/'memory/.control/desktop-update-request.json')['result']
                note = load(program_state.operation_root(program)/'python-migration.json')
                assert note['state'] == 'completed' and note['id'] == result['startup_receipt']
                assert note['source_policy'] == 'clean' and Path(note['new_root']) == program
                if desktop:
                    assert Path(note['old_root']) == old and result['old_folder_removed'] is True
                # An already-active SQL reader is not a new enrollment.
                for key in ('runner_pid','channel_pid','tree','code'):
                    assert note['startup_proof'][key] == proof[key]
                if desktop:
                    # Observe the actual live reader after commit; the startup
                    # receipt alone cannot establish that it is still running.
                    reader = tree/'memory/.control/desk_inbox/.reader.json'
                    first = load(reader)
                    assert first['pid'] == proof['runner_pid']
                    wait(lambda: load(reader)['at'] > first['at'],timeout=45)
                    again = client.readiness(timeout=45, require_runner=True)
                    assert all(proof[k]==again[k] for k in ('runner_pid','channel_pid','tree','code'))
                    assert load(reader)['pid']==again['runner_pid']
        else:
            assert gen != load(WORK/'first-generation.json')
            notice = tree/'memory/.state/package-update.json'
            wait(lambda: notice.is_file() and load(notice).get('to_version') == '4.0.4', timeout=60)
            assert load(notice)['from_version'] == ('4.0.3' if desktop else '3.10.0')
        save(phase+'-storage.json', storage_status(client))
        migration_windows.request_python_exit(program, window['pid'], observer_only=True)
        wait(lambda: session_host.process_state(window) in ('absent','changed'), timeout=45)
    finally:
        client.shutdown(owner_exit=True)
    assert session_host.process_state(client.descriptor) in ('absent','changed')


def phase(name, case, archive, sha):
    assert sys.dont_write_bytecode
    program = Path(sys.executable).resolve().parents[1]
    if name == 'install' and case == 'desktop':
        # This observer must not map the very runtime the updater is retiring.
        assert program == WORK/'probe'
        program = WORK/'Helene'
    app, core = program/'app', program/'tree'
    sys.path[:0] = [str(app), str(app/'localharness'), str(core), str(core/'pyhands')]
    from localharness import first_start
    assert Path(first_start.__file__).resolve() == app/'localharness/first_start.py'
    places = first_start.Places.current()
    home = places.profile.resolve()
    assert home == Path.home().resolve() and places.downloads.resolve() == home/'Downloads'
    hidden, tree = home/'.praxis-desktop', home/'Helene/data'
    assert places.data == tree
    desktop = case == 'desktop'
    old = WORK/'Helene' if desktop else hidden/'windows-x86_64/program'
    incoming = old.parent/'Helene 4.0.4/Helene'
    visible = incoming if desktop else places.downloads/'Helene 4.0.4/Helene'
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
    assert load(program/'python-app.json')['version'] == (('4.0.3' if desktop else '3.10.0') if donor else '4.0.4')
    config = (old if donor and not desktop else tree.parent/'desktop')/'helene.json'
    if name in ('first-window','second-window'):
        return observe(name, case, program, tree, config)
    if name == 'install':
        return install(program, tree, archive, sha, desktop)
    if name == 'stage':
        from localharness import python_updates, program_state
        assert case == 'ordinary' and digest(archive) == sha
        operation = uuid.uuid4().hex
        stage = program_state.staging(old, operation, folder_switch=True)
        stage.mkdir()
        python_updates._extract(archive, stage, verify=False)
        assert program_state.release_stage(old, stage, operation)/'Helene' == incoming
        assert load(incoming/'python-app.json')['version'] == '4.0.4'
        return
    os.environ.update(PRAXIS_BASE=str(tree), HELENE_CONFIG=str(config), PRAXIS_LLM_READ_ONLY_CONFIG='1',
                      TELEGRAM_SESSION=str(WORK/'offline'))
    if name == 'profile':
        return profile(program, tree, config, desktop)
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
