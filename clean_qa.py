"""Disposable Windows CI only. No local profile overrides: shell known folders win.

desktop: reproduce a failed 4.0.0 import and require automatic SQL recovery
from the real updater before manually opening or restarting anything.
clean: use 3.10's live desktop install RPC, its own watcher, the incoming
helper and the actual GUI acknowledgment. ordinary: launch the staged 4.0
binary normally, without an updater. Neither path manually starts 4.0 in
Downloads until the automatic relaunch, real reader and Exit have been proved.
"""
from pathlib import Path
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import subprocess as sp
import sys
import time
import zipfile

DONORS = {
    '3.10.0': (616647489, 'a1745a3fa08d7369aeecb27f2acdefe8234375e00fd385bc924aae72a8949d9b',
               '5964493619e10b2328a64227acff48a35f5f744a'),
    '4.0.0': (616978713, '835e56116a4699844d7d350b4700e2fbbad634b3a9db877dbdd7537d1d7c3dbf',
              '5892408acb586f69b7d7ab938a579c570bece7b6'),
}
CI = dict(GITHUB_ACTIONS='true', RUNNER_OS='Windows', RUNNER_ENVIRONMENT='github-hosted',
          HELENE_NATIVE_QA='disposable')
WORK = Path('D:/h401')
REPORT = {'code':1, 'events':[]}


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def step(name):
    REPORT['step'] = name
    print(name, flush=True)


def event(name, **details):
    REPORT['events'].append(dict(event=name, **details))


def visible_updates(*, captions=None, runtime=None):
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    count = ctypes.POINTER(wintypes.DWORD)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, count]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, count]
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowExW.restype = wintypes.HWND
    user.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p,
                                         wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    def caption_match(hwnd):
        # Standard STATIC labels from the fixture's own packaged interpreter.
        label = None
        for _ in range(3):
            label = user.FindWindowExW(hwnd, label, 'STATIC', None)
            if not label: break
            if not user.IsWindowVisible(label): continue
            buf = ctypes.create_unicode_buffer(1024)
            count = ctypes.c_size_t()
            if user.SendMessageTimeoutW(label, 0xD, len(buf), ctypes.addressof(buf), 2, 200, ctypes.byref(count)):
                if captions <= set(buf.value.splitlines()): return True
        return False
    shown = []
    @callback
    def inspect(hwnd, unused):
        if user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value in ('Hélène — Update','Hélène') and user.FindWindowExW(hwnd,None,'msctls_progress32',None):
                pid = wintypes.DWORD()
                if user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
                    shown.append((pid.value, hwnd))
        return True
    if not user.EnumWindows(inspect, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    runtimes = set()
    for pid, hwnd in shown:
        handle = kernel.OpenProcess(0x1000, False, pid)  # query image only
        if handle:
            try:
                size = wintypes.DWORD(32768)
                path = ctypes.create_unicode_buffer(size.value)
                if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    exe = Path(path.value)
                    if captions is None or (exe.parent==runtime and exe.name.lower() in ('python.exe','pythonw.exe') and caption_match(hwnd)):
                        runtimes.add(exe)
            finally:
                kernel.CloseHandle(handle)
    return runtimes


def transferred(case, layout, launcher):
    hidden, program, tree = (Path(layout[key]) for key in ('hidden','visible','tree'))
    control = tree/'memory/.control'
    session, job = control/'desktop-session.json', control/'desktop-update-request.json'
    desktop = case == 'desktop'
    admitted = load(WORK/'admitted.json') if case != 'ordinary' else None
    old_generation = admitted['generation'] if admitted else None
    old_runner = admitted['runner'] if admitted else None
    startup = tree/'memory/.state/runner-startup.json'
    reader = control/'desk_inbox/.reader.json'
    pending = {} if desktop else {Path(layout['incoming'])/'runtime':'downloads', program/'runtime':'profile'}
    deadline = time.monotonic() + 1200
    while time.monotonic() < deadline:
        if desktop: assert not os.path.lexists(hidden)
        if launcher is not None and launcher.poll() not in (0, None):
            raise AssertionError('Hidden launcher failed')
        if pending:
            for exe in visible_updates():
                if exe.parent in pending and exe.name.lower() in ('python.exe','pythonw.exe'):
                    step('native-status-' + pending.pop(exe.parent))
        current = load(session) if session.is_file() else {}
        if current and current['generation'] != old_generation:
            assert Path(current['program']) == program and not os.path.lexists(hidden)
        for marker in (startup, reader):
            if marker.is_file() and load(marker)['pid'] != old_runner:
                assert not os.path.lexists(hidden), 'Runner started before profile transfer ended'
        if admitted:
            value = load(job)
            assert value['id'] == admitted['id'] and value['source_mode'] == 'clean'
            assert value['archive_sha256'] == admitted['sha256']
            phase = value['phase']
            if phase in ('downloaded','unpacking','staged','preparing','handoff','completed','attention','cancelled'):
                REPORT['update_phase'] = phase
            assert value['state'] not in ('attention','cancelled','superseded','paused'), 'Update did not commit'
            if value['state'] != 'completed':
                time.sleep(.25)
                continue
            result = value['result']
            assert result['effect'] == 'committed' and Path(result['installed_root']) == program
            assert result['startup_receipt'] and not result.get('cleanup_errors')
        if (current.get('state') == 'running' and current['generation'] != old_generation
                and current['observer_origins'] and not os.path.lexists(hidden)):
            assert not pending, 'Both transfer phases must show a native status'
            if desktop:
                # The initial handoff proof may precede the automatic runner restart.
                state = tree/'memory/.state'
                mode = state/'forks.mode'
                if not (mode.exists() and mode.read_bytes()==b'active\n' and not (state/'life-upgrade.json').exists()):
                    if REPORT['step']!='await-automatic-memory-retry': step('await-automatic-memory-retry')
                    time.sleep(.25)
                    continue
            if launcher is not None:
                assert launcher.wait(timeout=45) == 0
            return
        time.sleep(.25)
    raise TimeoutError('No automatic native launch after transfer')


def verify_payload(program, archive):
    # Compare against the actual candidate, not the new copy's own inventory.
    with zipfile.ZipFile(archive) as z:
        raw = z.read('Helene/python-package-files.json')
    names = json.loads(raw)['files']
    names['python-package-files.json'] = hashlib.sha256(raw).hexdigest()
    directories = {parent.as_posix() for key in names for parent in Path(key).parents}
    assert list(program.parent.iterdir()) == [program]
    base = Path('\\\\?\\' + str(program))
    seen = set()
    def fail(error): raise error
    for folder, dirs, files in os.walk(base, onerror=fail):
        for name in dirs:
            assert (Path(folder)/name).relative_to(base).as_posix() in directories
        for name in files:
            path = Path(folder)/name
            key = path.relative_to(base).as_posix()
            assert key in names and digest(path) == names[key]
            seen.add(key)
    assert seen == names.keys()


def main(case):
    step('archives')
    checked = load(Path('stand/evidence/checked.json'))
    desktop = case == 'desktop'
    version = '4.0.0' if desktop else '3.10.0'
    size, old_sha, donor = DONORS[version]
    old = Path('Helene-'+version+'.zip').resolve(strict=True)
    new = Path('stand/artifact/Helene-4.0.1.zip').resolve(strict=True)
    assert checked['commit'] == 'a2db40ba2c4e23572f8df53ca0e51b57162e325c' and checked['exact_files'] == 1143
    assert checked['asset'] == new.name and digest(new) == checked['sha256']
    assert old.stat().st_size == size and digest(old) == old_sha
    with zipfile.ZipFile(old) as z:
        assert json.loads(z.read('Helene/python-app.json'))['version'] == version
        assert json.loads(z.read('Helene/RELEASE-ORIGIN.json'))['source_commit'] == donor
        WORK.mkdir()
        z.extractall('\\\\?\\' + str(WORK))
    event('archives', old=old_sha, new=checked['sha256'], from_version=version, version='4.0.1')
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        'SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','SYSTEMDRIVE','NUMBER_OF_PROCESSORS','PATH',
        'PROCESSOR_ARCHITECTURE','PROCESSOR_IDENTIFIER','OS','USERPROFILE','USERNAME','USERDOMAIN',
        'APPDATA','LOCALAPPDATA','TEMP','TMP','PROGRAMDATA','PROGRAMFILES','PROGRAMFILES(X86)',
        'PROGRAMW6432','PUBLIC','COMPUTERNAME','HOMEDRIVE','HOMEPATH'}}
    env.update(CI, PYTHONNOUSERSITE='1', PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1',
               PIP_NO_INDEX='1', npm_config_offline='true', PYTHONUTF8='1', PRAXIS_ACTIVITY_RAM='0')
    ticket = os.urandom(16).hex()
    (WORK/'ticket').write_text(ticket, encoding='ascii')
    env['QA_DISPOSABLE_ID'] = ticket
    script = Path('extra_sql.py').resolve(strict=True)
    def invoke(program, phase):
        step(phase)
        sp.run([program/'runtime/python.exe','-I','-Bu','-X','utf8',script,phase,case,new,checked['sha256']],
               cwd=WORK, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
               check=True, timeout=600)
    def launch(program, *flags):
        return sp.Popen([program/'helene.exe', *flags], cwd=program, env=env,
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    seed = WORK/'Helene'
    invoke(seed,'preflight')
    layout = load(WORK/'layout.json')
    previous, hidden_stage, visible = (Path(layout[k]) for k in ('old','incoming','visible'))
    step('native-donor-seed')
    assert launch(seed,'--prepare-only').wait(timeout=600) == 0
    for phase in (('profile',) if desktop else ('profile','enable','append-old')):
        invoke(previous, phase)
    assert not visible_updates() and not visible.parent.exists()
    if case != 'ordinary':
        step('native-donor-window')
        assert launch(previous).wait(timeout=240) == 0
        invoke(previous,'install')
        launcher = None
    else:
        invoke(previous,'stage')
        step('ordinary-hidden-launch')
        launcher = launch(hidden_stage)
    if desktop:
        assert previous==seed and (WORK/'failure-before-update.json').is_file()
        assert visible==WORK/'Helene 4.0.1/Helene'
    event('prepared', selected=case, hidden=not desktop, external=True, donor_failed=desktop)
    step('await-automatic-relaunch')
    transferred(case, layout, launcher)
    invoke(visible,'first-window')
    folder=visible.relative_to(visible.parent.parent).as_posix()
    if desktop:
        event('started', version='4.0.1',folder=folder,sibling=True,committed=True,prior_retained=True,
              no_hidden=True,runner=True,channel=True,automatic_sql=True)
    else:
        event('started', version='4.0.1',folder=folder,downloads=True, hidden_removed=True, runner=True,
              channel=True,status=True, after_retirement=True)
    invoke(visible,'append-new')
    step('native-reopen')
    launcher = launch(visible)
    if desktop:
        labels = load(visible/'app/lang/en.json')
        captions = {labels['native.desktop.checked'],labels['native.desktop.connected']}
        assert len(captions)==2 and all(captions)
        deadline = time.monotonic()+80
        while not visible_updates(captions=captions,runtime=visible/'runtime'):
            assert launcher.poll() in (None,0) and time.monotonic()<deadline, 'Missing installation check and memory connection on visible native launch'
            time.sleep(.04)
        step('native-setup-and-memory-status-observed')
    assert launcher.wait(timeout=240) == 0
    invoke(visible,'second-window')
    invoke(visible,'read-new')
    invoke(visible,'verify')
    step('compare-program-to-archive')
    verify_payload(visible, new)
    assert not os.path.lexists(Path(layout['hidden'])) and (seed/'helene.exe').is_file()
    event('reopened', version='4.0.1', same_profile=True, same_epoch=True, same_db_file=True,
          data_unchanged=True,legacy_dm_verified=desktop,launch_captions=desktop)
    step('done')
    REPORT['code'] = 0


if __name__ == '__main__':
    if not (__debug__ and os.name == 'nt' and all(os.getenv(k) == v for k,v in CI.items())
            and sys.argv[1:] in (['clean'], ['ordinary'], ['desktop']) and Path.cwd() == Path(os.environ['GITHUB_WORKSPACE'])
            and not os.path.lexists(WORK)):
        raise SystemExit('Only for a fresh GitHub-hosted Windows runner')
    try:
        main(sys.argv[1])
    finally:
        error = WORK/'failure.json'
        if error.exists(): REPORT['failure'] = load(error)
        Path('report.json').write_text(json.dumps(REPORT, indent=2), encoding='utf8')
        print(json.dumps(REPORT))
