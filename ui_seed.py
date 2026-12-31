"""Disposable CI only. No user state or running code may depend on the first ZIP."""
from pathlib import Path
import hashlib, json, os, subprocess as sp, sys, time

D=Path(__file__).resolve().parent
first=D/'Helene 4.0.1'
second=D/'replacement'
evidence=D/'evidence'/'seed.json'
target=sys.argv[1]
py='runtime/python.exe' if os.name=='nt' else 'runtime/bin/python3'
entry={'windows':'helene.exe','mac-arm':'Helene.app/Contents/MacOS/Helene',
       'mac-intel':'Helene.app/Contents/MacOS/Helene','debian':'helene','fedora':'helene'}[target]
if not __debug__ or os.environ.get('HELENE_NATIVE_QA')!='disposable':
    raise SystemExit('Requires a disposable CI runner')
profile=Path.home().resolve()/'Helene'
legacy=profile.parent/'.praxis-desktop'


def inventory(folder):
    def fail(error):raise error
    result={}
    for here,dirs,files in os.walk(folder,onerror=fail):
        for name in dirs+files:
            path=Path(here)/name
            assert not path.is_symlink() and not getattr(path,'is_junction',lambda:False)()
            relative=path.relative_to(folder).as_posix()
            if name in dirs:
                result[relative]=None
            else:
                h=hashlib.sha256()
                with path.open('rb') as stream:
                    for block in iter(lambda:stream.read(1<<20),b''):h.update(block)
                result[relative]=h.hexdigest()
    return result


def phase(step):
    evidence.write_text(json.dumps({'step':step}),encoding='utf8')


qt_dir='runtime/lib/python3.14/site-packages/PySide6/Qt/resources/locales'
def unchanged(folder, *, qt=False):
    assert not os.path.lexists(legacy)
    assert not any(os.path.lexists(folder/n) for n in ('helene.json','agents','.helene','portable-program.json','data'))
    expected = before.copy()
    if qt:
        assert qt_dir not in before and (folder/qt_dir).is_dir() and not list((folder/qt_dir).iterdir())
        expected[qt_dir]=None
    current=inventory(folder)
    if current!=expected:
        changes=sorted(p for p in set(expected)|set(current) if p not in current or p not in expected or current[p]!=expected[p])
        evidence.write_text(json.dumps({'count':len(changes),'changed':[p[:150] for p in changes[:80]]}),encoding='utf8')
    assert current==expected


phase('clean-profile')
assert not profile.is_relative_to(D) and not D.is_relative_to(profile)
assert not os.path.lexists(profile) and not os.path.lexists(legacy)
assert not os.path.lexists(second) and not os.path.lexists(D/'retired')
assert json.loads((first/'python-app.json').read_bytes())['version']=='4.0.1'
before=inventory(first)
assert entry in before and py in before and 'helene.json' not in before
phase('native-entry')
sp.run([first/entry,'--prepare-only'],cwd=first,timeout=570,check=True)
assert (profile/'desktop').is_dir() and not (profile/'desktop/helene.json').exists()
unchanged(first)
phase('native-session')
sp.run([first/py,'-Bu',D/'ui_stand.py',target],cwd=D,check=True)
phase('first-unchanged')
unchanged(first,qt=True)
phase('retire')
for attempt in range(60):
    try:
        first.rename(D/'retired')
        break
    except PermissionError:
        if os.name!='nt' or attempt==59: raise
        time.sleep(.5)
phase('replace')
sp.run([sys.executable,'-B',D/'ui_prepare.py',target,'replacement'],cwd=D,check=True)
assert inventory(second)==before and not first.exists()
phase('read-only')
assert os.geteuid()!=0
for p in [*second.rglob('*'),second]:
    p.chmod(p.stat().st_mode & ~0o222)
    assert not os.access(p,os.W_OK)
phase('reopen')
# The new observer runs from the new runtime and starts the clickable entry.
# Neither it nor this driver rebases the old profile or starts a controller.
sp.run([second/py,'-Bu',D/'ui_stand.py',target,'replacement',entry],cwd=D,check=True,timeout=720)
phase('replacement-unchanged')
assert not first.exists()
unchanged(second)
evidence.write_text(json.dumps(dict(version='4.0.1',extracted=first.name,zip_sha256=json.loads((D/'evidence/archive.json').read_bytes())['sha256'],selected=True,files_unchanged=True,read_only_reopen=True,added_empty_directory=qt_dir,external_state=True,
                                    replaced=True,reopened=True,launcher=True)),encoding='utf8')
