"""Disposable Windows CI only. No local profile overrides: shell known folders win.

desktop: require active SQL in the published 4.0.3 desktop and prove the
same database and epoch in 4.0.4 before reopening via a custom desktop link.
clean: use 3.10's live desktop install RPC, its own watcher, the incoming
helper and the actual GUI acknowledgment. ordinary: launch the staged 4.0
binary normally, without an updater. Neither path manually starts 4.0 in
Downloads until the automatic relaunch, real reader and Exit have been proved.
"""
from pathlib import Path
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import time
import zipfile

DONORS = {
    '3.10.0': (616647489, 'a1745a3fa08d7369aeecb27f2acdefe8234375e00fd385bc924aae72a8949d9b',
               '5964493619e10b2328a64227acff48a35f5f744a'),
    '4.0.3': (617208762, '3732545bbcf31f3e9774ed930b9a1a8a2bf5a54cc4d0bc069876bb4fb10e952e',
              '23fbafd1ae6bfc873acbe61d5cf2f241a578d69d'),
}
CI = dict(GITHUB_ACTIONS='true', RUNNER_OS='Windows', RUNNER_ENVIRONMENT='github-hosted',
          HELENE_NATIVE_QA='disposable')
WORK = Path('D:/h404')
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


def visible_updates():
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
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    shown = []
    @callback
    def inspect(hwnd, unused):
        if user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            rect = wintypes.RECT()
            if (title.value in ('Hélène — Update','Hélène') and user.GetWindowRect(hwnd,ctypes.byref(rect))
                    and 430 <= rect.right-rect.left <= 580 and 290 <= rect.bottom-rect.top <= 460):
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
                    runtimes.add(Path(path.value))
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
        if pending and os.path.lexists(hidden):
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
            if launcher is not None:
                assert launcher.wait(timeout=45) == 0
            return
        time.sleep(.25)
    raise TimeoutError('No automatic native launch after transfer')


def verify_payload(program, archive, *, wrapped=True):
    # Compare against the pinned archive, not the extracted copy's own inventory.
    with zipfile.ZipFile(archive) as z:
        raw = z.read('Helene/python-package-files.json')
    names = json.loads(raw)['files']
    names['python-package-files.json'] = hashlib.sha256(raw).hexdigest()
    directories = {parent.as_posix() for key in names for parent in Path(key).parents}
    if wrapped:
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


@contextmanager
def launch_shortcut(env):
    """Shell-open only the existing .lnk; pass its actual process to the frame collector."""
    import _winapi
    from ctypes import wintypes as w
    class Execute(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('mask', w.DWORD), ('hwnd', w.HWND), ('verb', w.LPCWSTR),
                    ('file', w.LPCWSTR), ('parameters', w.LPCWSTR), ('directory', w.LPCWSTR),
                    ('show', ctypes.c_int), ('instance', w.HANDLE), ('id_list', w.LPVOID),
                    ('class_name', w.LPCWSTR), ('key', w.HANDLE), ('hotkey', w.DWORD),
                    ('icon', w.HANDLE), ('process', w.HANDLE)]
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ole = ctypes.WinDLL('ole32')
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Execute)]
    kernel.GetProcessId.argtypes = [w.HANDLE]
    kernel.GetProcessId.restype = w.DWORD
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    entry = Path(load(WORK/'shortcut.json')['path'])
    assert entry.is_file() and entry.name == 'Мой рабочий агент.lnk'
    # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI
    info = Execute(size=ctypes.sizeof(Execute), mask=0x40 | 0x100 | 0x400, verb='open', file=str(entry), show=1)
    class Launcher:
        def wait(self, timeout):
            if _winapi.WaitForSingleObject(info.process, int(timeout*1000)) != _winapi.WAIT_OBJECT_0:
                raise TimeoutError('Shortcut launcher still running')
            return _winapi.GetExitCodeProcess(info.process)
        def poll(self):
            return None if _winapi.WaitForSingleObject(info.process, 0) == _winapi.WAIT_TIMEOUT else self.wait(0)
    assert ole.CoInitializeEx(None, 2) in (0, 1)
    try:
        # ShellExecuteExW has no environment parameter. This single-threaded
        # observer gives the child the same restricted environment as Popen.
        original = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(env)
            if not shell.ShellExecuteExW(ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            os.environ.clear()
            os.environ.update(original)
        assert info.process
        launcher = Launcher()
        launcher.pid = kernel.GetProcessId(info.process)
        size = w.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        assert launcher.pid and kernel.QueryFullProcessImageNameW(info.process, 0, image, ctypes.byref(size))
        launcher.args = [image.value]  # measured image; the shortcut must have no arguments
        yield launcher
    finally:
        if info.process:
            _winapi.CloseHandle(info.process)
        ole.CoUninitialize()


def main(case):
    step('archives')
    checked = load(Path('stand/evidence/checked.json'))
    desktop = case == 'desktop'
    version = '4.0.3' if desktop else '3.10.0'
    size, old_sha, donor = DONORS[version]
    old = Path('Helene-'+version+'.zip').resolve(strict=True)
    new = Path('stand/artifact/Helene-4.0.4.zip').resolve(strict=True)
    assert checked['commit'] == 'd660c470cc5dcca505f65ef36ec1c64e2f901acb' and checked['exact_files'] == 1147
    assert checked['asset'] == new.name and digest(new) == checked['sha256']
    assert old.stat().st_size == size and digest(old) == old_sha
    with zipfile.ZipFile(old) as z:
        assert json.loads(z.read('Helene/python-app.json'))['version'] == version
        assert json.loads(z.read('Helene/RELEASE-ORIGIN.json'))['source_commit'] == donor
        WORK.mkdir()
        z.extractall('\\\\?\\' + str(WORK))
    event('archives', old=old_sha, new=checked['sha256'], from_version=version, version='4.0.4')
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
        if desktop:
            # Keep the RPC observer's image, native modules and cwd outside
            # the program that will be retired. Never edit the donor tree.
            shutil.copytree('\\\\?\\' + str(previous/'runtime'), '\\\\?\\' + str(WORK/'probe/runtime'))
        step('native-donor-window')
        assert launch(previous).wait(timeout=240) == 0
        if desktop:
            step('verify-unmodified-donor')
            verify_payload(previous, old, wrapped=False)
        invoke(WORK/'probe' if desktop else previous,'install')
        launcher = None
    else:
        invoke(previous,'stage')
        step('ordinary-hidden-launch')
        launcher = launch(hidden_stage)
    if desktop:
        assert previous==seed and (WORK/'baseline.json').is_file() and (WORK/'legacy-dm.json').is_file()
        assert visible==WORK/'Helene 4.0.4/Helene'
    event('prepared', selected=case, hidden=not desktop, external=True, donor_sql=True)
    step('await-automatic-relaunch')
    transferred(case, layout, launcher)
    invoke(visible,'first-window')
    REPORT['memory_storage'] = {'first':load(WORK/'first-window-storage.json')}
    folder=visible.relative_to(visible.parent.parent).as_posix()
    if desktop:
        assert not os.path.lexists(previous)
        event('started', version='4.0.4',folder=folder,sibling=True,committed=True,prior_removed=True,
              no_hidden=True,runner=True,channel=True,active_sql=True)
    else:
        event('started', version='4.0.4',folder=folder,downloads=True, hidden_removed=True, runner=True,
              channel=True,status=True, after_retirement=True)
    invoke(visible,'append-new')
    step('native-reopen')
    if desktop:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from launcher_capture import capture
        step('native-open-custom-shortcut')
        with launch_shortcut(env) as launcher:
            capture(visible, launcher, Path('stand/evidence'))
            step('native-launcher-captured-for-review')
            assert launcher.wait(timeout=240) == 0
    else:
        assert launch(visible).wait(timeout=240) == 0
    invoke(visible,'second-window')
    REPORT['memory_storage']['reopened'] = load(WORK/'second-window-storage.json')
    invoke(visible,'read-new')
    invoke(visible,'verify')
    step('compare-program-to-archive')
    verify_payload(visible, new)
    assert not os.path.lexists(Path(layout['hidden']))
    assert not os.path.lexists(seed) if desktop else (seed/'helene.exe').is_file()
    event('reopened', version='4.0.4', same_profile=True, same_epoch=True, same_db_file=True,
          data_unchanged=True,legacy_dm_verified=desktop,launch_frames=desktop,
          **({'shortcut_reopened':True} if desktop else {}))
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
