"""Observe an unmodified helene.exe reopening the synthetic desktop profile.

WebView2 can give PrintWindow a black bitmap. Sample the composed client rectangle
instead, only while uncovered, without launching a console or moving any windows.
The two PNGs are for visual review; pixel changes do NOT identify the captions.
"""
from collections import Counter
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import struct
import time
import zlib


CI = dict(GITHUB_ACTIONS='true', RUNNER_OS='Windows', RUNNER_ENVIRONMENT='github-hosted',
          HELENE_NATIVE_QA='disposable')
VERSION = '4.0.4'


def _chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


def _header(width, height):
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))


def _png(rgb, width, height):
    stride = width * 3
    rows = b''.join(b'\0' + rgb[i:i+stride] for i in range(0, len(rgb), stride))
    return _header(width, height) + _chunk(b'IDAT', zlib.compress(rows)) + _chunk(b'IEND', b'')


def _pixels(blob, width, height):
    # Only the simple RGB / filter 0 encoding above. Recheck even in the downloaded ZIP.
    assert blob.startswith(_header(width, height))
    body = blob[41:-16]
    assert blob[33:] == _chunk(b'IDAT', body) + _chunk(b'IEND', b'')
    stride = width * 3 + 1
    stream = zlib.decompressobj()
    rows = stream.decompress(body, stride * height + 1)
    assert stream.eof and not stream.unused_data and len(rows) == stride * height
    assert not any(rows[::stride])
    return b''.join(rows[i+1:i+stride] for i in range(0, len(rows), stride))


def _painted(rgb):
    # Reject the empty WebView, unstyled system dialogs and transitional fades.
    colors = Counter(zip(rgb[0::3], rgb[1::3], rgb[2::3]))
    return (max(colors[248, 238, 224], colors[29, 25, 20]) > len(rgb) // 6
            and colors[224, 145, 90] >= 80 and len(colors) >= 32)


def _size(width, height):
    return 470 <= width <= 1500 and 320 <= height <= 1200 and 1.25 <= width / height <= 1.52


def _changed(first, last, width, height):
    # Ignore tiny changes and the animated four-pixel progress line. This remains
    # a cue for the reviewer, not OCR; a very fast launch may have a single paint.
    a, b = first[1::3], last[1::3]
    changed = 0
    for y in range(height // 3, height):
        start = y * width
        if sum(abs(x - z) >= 55 for x, z in zip(a[start:start+width], b[start:start+width])) >= 4:
            changed += 1
    return changed > height / 50


def validate(folder):
    """Accept a Path or zipfile.Path at stand/evidence. No desktop API is used."""
    if not __debug__:
        raise RuntimeError('Assertions required')
    report = json.loads((folder/'launcher.json').read_bytes())
    assert report['version'] == VERSION and report['method'] == 'win32-screen'
    assert report['pid'] > 0 and report['hwnd'] > 0 and report['manual_review'] is True
    width, height = report['width'], report['height']
    assert _size(width, height)
    assert report['samples'] >= 1 and (report['samples'] > 1) == (report['early'] is not None)
    def read(label):
        data = (folder/f'launcher-{label}.png').read_bytes()
        assert hashlib.sha256(data).hexdigest() == report[label]['sha256']
        pixels = _pixels(data, width, height)
        assert _painted(pixels)
        return pixels
    late = read('late')
    changed = False
    if report['early'] is not None:
        assert 0 <= report['early']['ms'] < report['late']['ms']
        changed = _changed(read('early'), late, width, height)
    assert report['phase_change'] is changed
    return report


class _Process(c.Structure):
    _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD), ('heap', c.c_size_t),
                ('module', w.DWORD), ('threads', w.DWORD), ('parent', w.DWORD), ('base', w.LONG),
                ('flags', w.DWORD), ('exe', w.WCHAR * 260)]


class _Screen:
    def __init__(self):
        self.user = u = c.WinDLL('user32', use_last_error=True)
        self.kernel = k = c.WinDLL('kernel32', use_last_error=True)
        self.gdi = g = c.WinDLL('gdi32', use_last_error=True)
        self.dwm = c.WinDLL('dwmapi')
        self.callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumWindows.argtypes = [self.callback, w.LPARAM]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        u.GetWindow.argtypes = [w.HWND, w.UINT]
        u.GetWindow.restype = w.HWND
        u.IsWindowVisible.argtypes = u.IsIconic.argtypes = u.GetDC.argtypes = [w.HWND]
        u.GetDC.restype = w.HDC
        u.ReleaseDC.argtypes = [w.HWND, w.HDC]
        u.SetThreadDpiAwarenessContext.argtypes = [w.HANDLE]
        u.SetThreadDpiAwarenessContext.restype = w.HANDLE
        self.dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, w.LPVOID, w.DWORD]
        k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
        k.CreateToolhelp32Snapshot.restype = w.HANDLE
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, c.POINTER(_Process)]
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
        k.CloseHandle.argtypes = [w.HANDLE]
        g.CreateCompatibleDC.argtypes = g.DeleteDC.argtypes = [w.HDC]
        g.CreateCompatibleDC.restype = w.HDC
        g.CreateDIBSection.argtypes = [w.HDC, w.LPVOID, w.UINT, c.POINTER(w.LPVOID), w.HANDLE, w.DWORD]
        g.CreateDIBSection.restype = w.HBITMAP
        g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
        g.SelectObject.restype = w.HGDIOBJ
        g.DeleteObject.argtypes = [w.HGDIOBJ]
        g.BitBlt.argtypes = [w.HDC, c.c_int, c.c_int, c.c_int, c.c_int, w.HDC, c.c_int, c.c_int, w.DWORD]

    def _image(self, pid, runtime):
        k = self.kernel
        handle = k.OpenProcess(0x1000, False, pid)  # query image only
        if not handle:
            return False
        try:
            size = w.DWORD(32768)
            path = c.create_unicode_buffer(size.value)
            if k.QueryFullProcessImageNameW(handle, 0, path, c.byref(size)):
                return Path(path.value) in (runtime/'python.exe', runtime/'pythonw.exe')
        finally:
            k.CloseHandle(handle)
        return False

    def _ours(self, pid, runtime, launcher_pid):
        if not self._image(pid, runtime):
            return False
        k = self.kernel
        handle = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if handle == w.HANDLE(-1).value:
            raise c.WinError(c.get_last_error())
        try:
            entry = _Process(size=c.sizeof(_Process))
            parents = {}
            more = k.Process32FirstW(handle, c.byref(entry))
            while more:
                parents[entry.pid] = entry.parent
                more = k.Process32NextW(handle, c.byref(entry))
            parent = parents.get(pid)
            return parents.get(parent) == launcher_pid and self._image(parent, runtime)
        finally:
            k.CloseHandle(handle)

    def cloak(self, hwnd):
        value = w.DWORD()
        if self.dwm.DwmGetWindowAttribute(hwnd, 14, c.byref(value), c.sizeof(value)) == 0:
            return bool(value.value)
        return None  # indeterminate: do not rely on this window in either direction

    def visible(self, hwnd, pid):
        u = self.user
        owner = w.DWORD()
        rect = w.RECT()
        if not (u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd) and u.GetWindowRect(hwnd, c.byref(rect))
                and u.GetWindowThreadProcessId(hwnd, c.byref(owner)) and owner.value == pid
                and self.cloak(hwnd) is False):
            return None
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def find(self, runtime, launcher_pid):
        possible = []
        @self.callback
        def visit(hwnd, unused):
            if self.user.IsWindowVisible(hwnd):
                title = c.create_unicode_buffer(128)
                self.user.GetWindowTextW(hwnd, title, len(title))
                if title.value == 'Hélène':
                    pid = w.DWORD()
                    if self.user.GetWindowThreadProcessId(hwnd, c.byref(pid)):
                        possible.append((hwnd, pid.value))
            return True
        if not self.user.EnumWindows(visit, 0):
            raise c.WinError(c.get_last_error())
        for hwnd, pid in possible:
            area = self.visible(hwnd, pid)
            if area and _size(*area[2:]) and self._ours(pid, runtime, launcher_pid):
                return hwnd, pid

    def uncovered(self, hwnd, x, y, width, height):
        # Inspect the entire Z order above this frameless window, including any
        # console host, not just its centre. Discard frames on an unstable order.
        u = self.user
        if x < 0 or y < 0 or x + width > u.GetSystemMetrics(0) or y + height > u.GetSystemMetrics(1):
            return False
        seen = set()
        while hwnd := u.GetWindow(hwnd, 3):  # GW_HWNDPREV
            if hwnd in seen:
                return False
            seen.add(hwnd)
            rect = w.RECT()
            if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd) or not u.GetWindowRect(hwnd, c.byref(rect)):
                continue
            if min(rect.right, x + width) <= max(rect.left, x) or min(rect.bottom, y + height) <= max(rect.top, y):
                continue
            if self.cloak(hwnd) is not True:
                return False
        return True

    def pixels(self, x, y, width, height):
        g = self.gdi
        dc = self.user.GetDC(None)
        if not dc:
            raise c.WinError(c.get_last_error())
        memory = bitmap = old = None
        try:
            memory = g.CreateCompatibleDC(dc)
            bits = w.LPVOID()
            header = c.create_string_buffer(struct.pack('<IiiHH24x', 40, width, -height, 1, 32))
            bitmap = g.CreateDIBSection(dc, header, 0, c.byref(bits), None, 0)
            if not (memory and bitmap and bits.value):
                raise c.WinError(c.get_last_error())
            old = g.SelectObject(memory, bitmap)
            if not old or not g.BitBlt(memory, 0, 0, width, height, dc, x, y, 0x40CC0020) or not g.GdiFlush():
                raise c.WinError(c.get_last_error())
            bgra = c.string_at(bits.value, width * height * 4)
        finally:
            if old: g.SelectObject(memory, old)
            if bitmap: g.DeleteObject(bitmap)
            if memory: g.DeleteDC(memory)
            self.user.ReleaseDC(None, dc)
        rgb = bytearray(width * height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
        return bytes(rgb)


def _observe(screen, root, launcher, folder):
    started = time.monotonic()
    target = first = last = None
    samples = 0
    while time.monotonic() - started < 120:
        code = launcher.poll()
        assert code in (None, 0), 'Native launcher failed'
        if not target:
            target = screen.find(root/'runtime', launcher.pid)
        if target:
            hwnd, pid = target
            area = screen.visible(hwnd, pid)
            if not area or not _size(*area[2:]):
                if last:
                    break
                target = None
            elif screen.uncovered(hwnd, *area):
                width, height = area[2:]
                rgb = screen.pixels(*area)
                if (screen.visible(hwnd, pid) == area and screen.uncovered(hwnd, *area) and _painted(rgb)):
                    last = (round(1000 * (time.monotonic() - started)), rgb, width, height)
                    if not first or first[2:] != last[2:]:
                        samples = 0
                        first = last
                    samples += 1
        if code == 0 and last:
            break
        time.sleep(.025)
    assert last, 'No uncovered, painted launcher window from the selected runtime'
    width, height = last[2:]
    def save(label, frame):
        blob = _png(frame[1], width, height)
        (folder/f'launcher-{label}.png').write_bytes(blob)
        return dict(ms=frame[0], sha256=hashlib.sha256(blob).hexdigest())
    report = dict(version=VERSION, method='win32-screen', pid=pid, hwnd=hwnd, width=width, height=height,
                  samples=samples, early=save('early', first) if samples > 1 else None, late=save('late', last),
                  phase_change=_changed(first[1], last[1], width, height), manual_review=True)
    (folder/'launcher.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    return validate(folder)


def capture(root, launcher, folder):
    if not (__debug__ and os.name == 'nt' and all(os.getenv(k) == v for k, v in CI.items())):
        raise RuntimeError('Only for disposable GitHub-hosted Windows CI')
    assert folder.resolve(strict=True) == Path(os.environ['GITHUB_WORKSPACE']).resolve()/'stand/evidence'
    assert len(launcher.args) == 1 and Path(launcher.args[0]).resolve(strict=True) == root/'helene.exe'
    assert json.loads((root/'python-app.json').read_bytes())['version'] == VERSION
    screen = _Screen()
    previous = screen.user.SetThreadDpiAwarenessContext(-4)  # physical pixels in the observer only
    if not previous:
        raise c.WinError(c.get_last_error())
    try:
        return _observe(screen, root, launcher, folder)
    finally:
        screen.user.SetThreadDpiAwarenessContext(previous)
